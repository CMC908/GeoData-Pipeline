import geopandas as gpd
import pytest
import requests

from geodata_pipeline.ingestion import csv_ingestion as ci
from geodata_pipeline.ingestion.batch_ingestion import ingest_directory
from geodata_pipeline.ingestion.field_mapping import apply_field_map
from geodata_pipeline.ingestion.raster_ingestion import open_raster_info
from geodata_pipeline.ingestion.remote_download import (
    Downloader,
    DownloadError,
    DownloadSettings,
    backoff_delay,
    validate_content,
)
from geodata_pipeline.ingestion.shapefile_ingestion import check_shapefile, read_shapefile
from geodata_pipeline.ingestion.vector_ingestion import read_vector


def test_backoff_delay():
    assert backoff_delay(0, 2, 60) == 2
    assert backoff_delay(3, 2, 60) == 16
    assert backoff_delay(10, 2, 60) == 60
    assert backoff_delay(0, 2, 60, retry_after="7") == 7


class FakeResponse:
    def __init__(self, status, content=b"{}", headers=None):
        self.status_code, self.content, self.headers, self.url = status, content, headers or {}, "http://x"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses, self.headers, self.calls = list(responses), {}, []

    def request(self, method, url, **kw):
        self.calls.append(kw.get("headers"))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_retry_then_success():
    sleeps = []
    s = FakeSession([requests.ConnectionError("x"), FakeResponse(503), FakeResponse(200, b'{"ok":1}')])
    d = Downloader(DownloadSettings(max_retries=3), s, sleep=sleeps.append)
    assert d.request("http://x").status_code == 200
    assert d.retries_made == 2 and sleeps == [2.0, 4.0]


def test_fatal_status_not_retried():
    d = Downloader(DownloadSettings(max_retries=3), FakeSession([FakeResponse(404)]), sleep=lambda _s: None)
    with pytest.raises(DownloadError):
        d.request("http://x")
    assert d.requests_made == 1


def test_gives_up_after_max_retries():
    d = Downloader(DownloadSettings(max_retries=2), FakeSession([FakeResponse(500)] * 3), sleep=lambda _s: None)
    with pytest.raises(DownloadError, match="3 attempts"):
        d.request("http://x")


def test_fetch_file_uses_cache_and_conditional_request(tmp_path):
    dest = tmp_path / "f.geojson"
    s = FakeSession([FakeResponse(200, b'{"type":"FeatureCollection"}', {"ETag": '"v1"'}), FakeResponse(304)])
    d = Downloader(DownloadSettings(), s, sleep=lambda _s: None)
    first = d.fetch_file("http://x", dest, expect="json")
    second = d.fetch_file("http://x", dest, expect="json")
    assert not first["cached"] and second["cached"]
    assert s.calls[1] == {"If-None-Match": '"v1"'}


def test_validate_content_rejects_html_error_page():
    with pytest.raises(DownloadError):
        validate_content(b"<html>error</html>", "json", "http://x")


def test_field_map_reports_missing_and_keeps_unmapped(synthetic_points):
    out, missing = apply_field_map(synthetic_points, {"id": "SAMPLE_ID", "x": "NOT_THERE"})
    assert missing == ["NOT_THERE"]
    assert list(out["id"]) == list(synthetic_points["sample_id"])
    assert out["attributes"].iloc[0]["cu_ppm"] == 10.0
    assert isinstance(out, gpd.GeoDataFrame) and out.crs == synthetic_points.crs


def test_csv_ingestion_sniff_and_coordinates(synthetic_csv):
    assert ci.sniff_delimiter(synthetic_csv) == ";"
    gdf = ci.ingest_csv(synthetic_csv)
    gdf = gdf[0] if isinstance(gdf, tuple) else gdf
    assert len(gdf) == 3
    assert int(gdf["_coord_parse_error"].sum()) == 1


def test_csv_chunks(synthetic_csv):
    assert sum(len(c) for c in ci.iter_csv_chunks(synthetic_csv, chunksize=2)) == 3


@pytest.mark.parametrize("driver,ext", [("GPKG", "gpkg"), ("GeoJSON", "geojson"), ("ESRI Shapefile", "shp")])
def test_read_vector_formats(tmp_path, synthetic_points, driver, ext):
    p = tmp_path / f"pts.{ext}"
    synthetic_points.to_file(p, driver=driver)
    g = read_vector(p)
    assert len(g) == 6 and g.crs is not None


def test_read_vector_assume_crs_only_when_missing(tmp_path, synthetic_points):
    p = tmp_path / "pts.gpkg"
    synthetic_points.to_file(p)
    assert read_vector(p, assume_crs="EPSG:3857").crs.to_epsg() == 4283


def test_shapefile_sidecars(tmp_path, synthetic_points):
    p = tmp_path / "pts.shp"
    synthetic_points.to_file(p)
    assert check_shapefile(p)["valid"]
    (tmp_path / "pts.prj").unlink()
    info = check_shapefile(p)
    assert info["valid"] and ".prj" in info["missing_recommended"]
    assert read_shapefile(p, assume_crs="EPSG:4283").crs.to_epsg() == 4283


def test_raster_info(synthetic_raster):
    info = open_raster_info(synthetic_raster)
    assert info["width"] == 100 and "4283" in info["crs"]


def test_batch_ingestion_detects_duplicates_and_failures(tmp_path, synthetic_points):
    folder = tmp_path / "in"
    folder.mkdir()
    synthetic_points.to_file(folder / "a.geojson", driver="GeoJSON")
    (folder / "b.geojson").write_bytes((folder / "a.geojson").read_bytes())
    (folder / "broken.geojson").write_text("{not json")
    (folder / "readme.xyz").write_text("x")
    state = tmp_path / "state.json"
    rep = ingest_directory(folder, state_path=state)
    c = rep.counts()
    assert c.get("ingested") == 1 and c.get("duplicate") == 1 and c.get("failed") == 1
    assert c.get("unsupported") == 1
    assert ingest_directory(folder, state_path=state).counts().get("unchanged") == 1
