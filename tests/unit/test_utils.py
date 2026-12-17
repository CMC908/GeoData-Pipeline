import json

import pytest

from geodata_pipeline.utils import config_loader as cl
from geodata_pipeline.utils.file_utils import detect_format, read_json, sha256_bytes, sha256_file, write_json
from geodata_pipeline.utils.metadata import LineageManifest, extract_metadata


def test_deep_merge_does_not_mutate():
    a = {"x": {"y": 1, "z": 2}}
    out = cl.deep_merge(a, {"x": {"y": 5}})
    assert out == {"x": {"y": 5, "z": 2}} and a["x"]["y"] == 1


def test_expand_env(monkeypatch):
    monkeypatch.setenv("GD_TEST_VAR", "abc")
    assert cl.expand_env("${GD_TEST_VAR:-zz}") == "abc"
    assert cl.expand_env("${GD_UNSET_VAR:-zz}") == "zz"


def test_load_config_australia(cfg):
    assert cfg["region"]["id"] == "mount_isa"
    assert cfg["region"]["projected_crs"] == "EPSG:28354"
    assert {"geology", "geochemistry", "magnetics"} <= set(cfg["datasets"])
    for ds in cfg["datasets"].values():
        assert ds["licence"] and ds["url"].startswith("https://")


def test_zambia_template_loads():
    cfg = cl.load_config("zambia")
    assert cfg["region"]["id"].startswith("zambia")


def test_config_validation_rejects_missing_region():
    with pytest.raises(cl.ConfigError):
        cl.validate_config({"datasets": {}})


def test_config_validation_rejects_unknown_data_type(cfg):
    import copy

    bad = copy.deepcopy(cfg)
    bad["datasets"]["faults"]["data_type"] = "structural"
    with pytest.raises(cl.ConfigError, match="data_type"):
        cl.validate_config(bad)


def test_config_hash_stable(cfg):
    assert cl.config_hash(cfg) == cl.config_hash(dict(cfg))


def test_sha256(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"abc")
    assert sha256_file(p) == sha256_bytes(b"abc") == \
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


@pytest.mark.parametrize("name,content,fmt", [
    ("a.geojson", b'{"type":"FeatureCollection"}', "geojson"),
    ("a.dat", b"\x89HDF\r\n\x1a\n", "netcdf"),
    ("a.csv", b"x,y\n1,2\n", "csv"),
    ("a.tif", b"II*\x00rest", "geotiff"),
])
def test_detect_format(tmp_path, name, content, fmt):
    p = tmp_path / name
    p.write_bytes(content)
    assert detect_format(p) == fmt


def test_json_roundtrip_numpy(tmp_path):
    import numpy as np

    p = write_json(tmp_path / "a.json", {"a": np.int64(3), "b": np.float32(1.5), "c": np.array([1, 2])})
    assert read_json(p) == {"a": 3, "b": 1.5, "c": [1, 2]}
    assert read_json(tmp_path / "missing.json", {"d": 1}) == {"d": 1}


def test_lineage_manifest(tmp_path):
    m = LineageManifest(tmp_path / "lineage.json", tmp_path)
    m.start_run("abc", "test_region")
    m.add_step("ds", "clean", "did something", records=3)
    m.save()
    data = json.loads((tmp_path / "lineage.json").read_text())
    assert data["datasets"]["ds"]["steps"][0]["records"] == 3
    assert "software" in data


def test_extract_metadata_vector(tmp_path, synthetic_points):
    p = tmp_path / "pts.gpkg"
    synthetic_points.to_file(p)
    md = extract_metadata(p)
    assert md["feature_count"] == 6 and "4283" in md["crs"]
