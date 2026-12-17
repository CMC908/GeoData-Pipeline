"""Tests for the GDAL-based acquisition kinds, derived fields and the Zambia configuration.

ALL GEOMETRIES, RASTERS AND ATTRIBUTES CREATED HERE ARE SYNTHETIC TEST DATA.
"""

from __future__ import annotations

import json
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Point, box

from geodata_pipeline.ingestion.remote_download import Downloader, DownloadError, DownloadSettings
from geodata_pipeline.ingestion.remote_gdal import gdal_path, raster_window, remote_vector_subset
from geodata_pipeline.pipelines.base import derive_fields
from geodata_pipeline.utils import config_loader as cl
from tests.conftest import SYNTHETIC


def _dl() -> Downloader:
    return Downloader(DownloadSettings(max_retries=0), sleep=lambda _s: None)


@pytest.fixture
def zipped_utm_shapefile(tmp_path):
    """SYNTHETIC: 1 km cells in UTM 35S around 28 E / 12.8 S, half flagged Mining = 1, zipped like the USGS file."""
    cells = []
    for i in range(6):
        x, y = 630000 + i * 1000, 8585000
        cells.append({"Mining": i % 2, "Scale": "LSM" if i % 2 else None, "note": SYNTHETIC,
                      "geometry": box(x, y, x + 1000, y + 1000)})
    far = {"Mining": 1, "Scale": "ASM", "note": SYNTHETIC, "geometry": box(900000, 9000000, 901000, 9001000)}
    g = gpd.GeoDataFrame([*cells, far], crs="EPSG:32735")
    shp_dir = tmp_path / "shp"
    shp_dir.mkdir()
    g.to_file(shp_dir / "cells.shp")
    z = tmp_path / "cells.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in shp_dir.iterdir():
            zf.write(f, f.name)
    return z


def test_gdal_path_for_remote_and_zipped_sources():
    assert gdal_path("https://h/x.tif") == "/vsicurl/https://h/x.tif"
    assert gdal_path("https://h/a.zip?f=1", "b.shp") == "/vsizip/{/vsicurl/https://h/a.zip?f=1}/b.shp"
    assert gdal_path("/tmp/a.zip", "b.shp") == "/vsizip/{/tmp/a.zip}/b.shp"


def test_remote_vector_bbox_is_transformed_to_layer_crs_and_filtered(zipped_utm_shapefile, tmp_path):
    dest = tmp_path / "raw" / "cells.geojson"
    bbox = [27.0, -13.6, 29.0, -12.0]  # lon/lat; the layer is in UTM metres
    meta = remote_vector_subset(_dl(), str(zipped_utm_shapefile), bbox, dest, member="cells.shp",
                                where="Mining = 1", access="range")
    out = gpd.read_file(dest)
    assert meta["feature_count"] == 3 and len(out) == 3          # 3 flagged cells; the far one is outside
    assert meta["source_feature_count"] == 7
    assert out.crs.to_epsg() == 32735                             # coordinates kept in the source CRS
    again = remote_vector_subset(_dl(), str(zipped_utm_shapefile), bbox, dest, member="cells.shp",
                                 where="Mining = 1", access="range")
    assert again["cached"] and again["sha256"] == meta["sha256"]


def test_remote_vector_without_matches_is_an_error(zipped_utm_shapefile, tmp_path):
    with pytest.raises(DownloadError, match="No features"):
        remote_vector_subset(_dl(), str(zipped_utm_shapefile), [10.0, 10.0, 11.0, 11.0], tmp_path / "x.geojson",
                             member="cells.shp")


def _tile(path, west, north, value):
    """SYNTHETIC 1-degree tile at 0.1 degree resolution with a constant value."""
    arr = np.full((10, 10), value, dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", width=10, height=10, count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(west, north, 0.1, 0.1), nodata=-9999.0) as d:
        d.write(arr, 1)
    return str(path)


def test_raster_window_mosaics_tiles_and_clips_to_bbox(tmp_path):
    a = _tile(tmp_path / "a.tif", 27.0, -12.0, 1.0)
    b = _tile(tmp_path / "b.tif", 28.0, -12.0, 2.0)
    dest = tmp_path / "raw" / "dem.tif"
    meta = raster_window(_dl(), [a, b], [27.5, -12.6, 28.5, -12.0], dest)
    with rasterio.open(dest) as d:
        arr = d.read(1)
        assert d.crs.to_epsg() == 4326 and arr.shape == (6, 10)
        assert set(np.unique(arr)) == {1.0, 2.0}                   # both tiles contribute, values unchanged
    assert meta["width"] == 10 and len(meta["source_rasters"]) == 2
    assert raster_window(_dl(), [a, b], [27.5, -12.6, 28.5, -12.0], dest)["cached"]


def test_raster_window_single_source_keeps_missing_crs(tmp_path):
    src = tmp_path / "nocrs.tif"
    with rasterio.open(src, "w", driver="GTiff", width=20, height=20, count=1, dtype="float32",
                       transform=from_origin(26.0, -11.0, 0.2, 0.2)) as d:
        d.write(np.arange(400, dtype="float32").reshape(20, 20), 1)
    dest = tmp_path / "mag.tif"
    meta = raster_window(_dl(), [str(src)], [27.0, -13.0, 28.0, -12.0], dest)
    with rasterio.open(dest) as d:
        assert d.crs is None and d.shape == (5, 5)                 # CRS is declared later, not invented here
    assert meta["crs_in_source"] is None


def test_derive_fields_rules():
    g = gpd.GeoDataFrame({"code": ["pCm", "Q", "XX"], "commodities": ["CU CO AG", "zn,pb", None],
                          "boundary_type": ["LSM", "ASM", "LSM"], "note": SYNTHETIC},
                         geometry=[Point(0, 0)] * 3, crs=4326)
    out = derive_fields(g, {
        "unit_name": {"lookup": "code", "values": {"pCm": "Precambrian", "Q": "Quaternary"}},
        "main_commodity": {"first_token_of": "commodities", "title_case": True},
        "label": {"template": "{boundary_type} cell"},
        "source": {"constant": "test"},
        "name": {"sequence": "cell-{:03d}"},
    })
    assert out["unit_name"].tolist() == ["Precambrian", "Quaternary", "XX"]   # unknown codes are kept, not dropped
    assert out["main_commodity"].tolist()[:2] == ["Cu", "Zn"] and pd.isna(out["main_commodity"].iloc[2])
    assert out["label"].tolist() == ["LSM cell", "ASM cell", "LSM cell"]
    assert out["name"].tolist() == ["cell-001", "cell-002", "cell-003"] and set(out["source"]) == {"test"}
    with pytest.raises(ValueError):
        derive_fields(g, {"x": {"unknown_rule": 1}})


def test_zambia_open_data_config_is_valid_and_documented():
    cfg = cl.load_config("zambia")
    assert cfg["region"]["id"] == "zambia_copperbelt" and cfg["region"]["status"] == "active"
    assert cfg["region"]["projected_crs"] == "EPSG:32735"
    for key, ds in cfg["datasets"].items():
        assert ds["licence"] and ds["provider"], key
        assert (ds.get("url") or ds.get("urls")), key
    assert cfg["integration"]["base"] == "mineral_occurrences"
    assert "geochemistry" not in cfg["datasets"]                       # no open Zambian geochemistry exists
    tmpl = cl.load_config("zambia_template")
    assert tmpl["region"]["id"] != cfg["region"]["id"]                 # outputs of the two never collide


def test_config_rejects_unknown_kind(cfg):
    bad = json.loads(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}))
    bad["datasets"]["geology"]["kind"] = "ftp_magic"
    with pytest.raises(cl.ConfigError, match="kind"):
        cl.validate_config(bad)


class _RecordingSession:
    """Fake ArcGIS server returning SYNTHETIC ids/features and recording each request's where clause."""

    def __init__(self):
        self.headers, self.wheres = {}, []

    def request(self, method, url, params=None, data=None, **_kw):
        q = params or data or {}
        self.wheres.append(q.get("where"))

        class R:
            status_code, url, headers = 200, "http://x", {}

            def __init__(self, body):
                self._b = body

            def json(self):
                return self._b

            def raise_for_status(self):
                return None

        if q.get("returnIdsOnly"):
            return R({"objectIdFieldName": "objectid_1", "objectIds": [5, 7]})
        return R({"features": [{"type": "Feature", "properties": {"n": SYNTHETIC},
                                "geometry": {"type": "Point", "coordinates": [28.0, -12.8]}}] * 2})


def test_arcgis_pager_does_not_send_literal_1_equals_1(tmp_path):
    s = _RecordingSession()
    Downloader(DownloadSettings(), s, sleep=lambda _s: None).arcgis_features(
        "http://x/0", [27, -13, 29, -12], tmp_path / "a.geojson", in_sr=4326, out_sr=4326)
    assert s.wheres[1] == "objectid_1 >= 5 AND objectid_1 <= 7"          # no "AND (1=1)" (blocked by some WAFs)
    s2 = _RecordingSession()
    Downloader(DownloadSettings(), s2, sleep=lambda _s: None).arcgis_features(
        "http://x/0", [27, -13, 29, -12], tmp_path / "b.geojson", where="dev_stat = 'Producer'")
    assert s2.wheres[1].endswith("AND (dev_stat = 'Producer')")
