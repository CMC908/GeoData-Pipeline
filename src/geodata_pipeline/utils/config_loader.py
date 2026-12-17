"""Configuration loading.

``config/default.yaml`` is deep-merged under a region file
(``config/<region>.yaml``). Relative paths are resolved against the project
root, so the project runs from any folder on Windows or Linux. Values of the
form ``${VAR}`` or ``${VAR:-default}`` are expanded from the environment.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"
REGION_ALIASES = {"australia": "australia", "mount_isa": "australia", "zambia": "zambia",
                  "copperbelt": "zambia", "zambia_copperbelt": "zambia", "zambia_template": "zambia_template"}
KINDS = ("arcgis_feature", "wfs", "thredds_ncss", "local_file", "remote_vector", "raster_window")
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


class ConfigError(ValueError):
    """Raised for missing or invalid configuration."""


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    return value


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Configuration file not found: {path}")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping")
    return data


def region_file(region: str) -> Path:
    p = Path(region)
    if p.suffix in (".yaml", ".yml") and p.exists():
        return p
    return CONFIG_DIR / f"{REGION_ALIASES.get(region, region)}.yaml"


REQUIRED_KEYS = ("project", "paths", "region", "datasets")
DATA_TYPES = {"geological", "geochemical", "geophysical", "geographic", "elevation", "mineral_occurrence"}
TARGET_TABLES = {"geological_units", "geological_structures", "mineral_occurrences", "geochemical_samples",
                 "geophysical_measurements", "raster_layers", "geographic_boundaries"}


def validate_config(cfg: dict[str, Any]) -> None:
    for k in REQUIRED_KEYS:
        if k not in cfg:
            raise ConfigError(f"Missing configuration section: {k}")
    r = cfg["region"]
    for k in ("id", "bbox", "projected_crs"):
        if k not in r:
            raise ConfigError(f"region.{k} is required")
    w, s, e, n = r["bbox"]
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ConfigError(f"Invalid bbox {r['bbox']} (expected west, south, east, north)")
    for key, ds in cfg["datasets"].items():
        if "kind" not in ds or "target_table" not in ds:
            raise ConfigError(f"datasets.{key} needs 'kind' and 'target_table'")
        if ds["kind"] not in KINDS:
            raise ConfigError(f"datasets.{key}.kind must be one of {KINDS}, not {ds['kind']!r}")
        if ds["kind"] in ("arcgis_feature", "wfs", "thredds_ncss", "remote_vector") and not ds.get("url"):
            raise ConfigError(f"datasets.{key} ({ds['kind']}) needs 'url'")
        if ds["kind"] == "raster_window" and not (ds.get("url") or ds.get("urls")):
            raise ConfigError(f"datasets.{key} (raster_window) needs 'url' or 'urls'")
        if ds.get("data_type") not in DATA_TYPES:
            raise ConfigError(f"datasets.{key}.data_type must be one of {sorted(DATA_TYPES)} (matches the "
                              f"database CHECK constraint), got {ds.get('data_type')!r}")
        if ds["target_table"] not in TARGET_TABLES:
            raise ConfigError(f"datasets.{key}.target_table must be one of {sorted(TARGET_TABLES)}")


def load_config(region: str = "australia", overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = deep_merge(read_yaml(CONFIG_DIR / "default.yaml"), read_yaml(region_file(region)))
    if overrides:
        cfg = deep_merge(cfg, overrides)
    cfg = expand_env(cfg)
    validate_config(cfg)
    cfg["_root"] = str(PROJECT_ROOT)
    return cfg


def resolve_path(cfg: dict[str, Any], key: str) -> Path:
    p = Path(cfg["paths"][key])
    return p if p.is_absolute() else Path(cfg.get("_root", PROJECT_ROOT)) / p


def region_dir(cfg: dict[str, Any], key: str) -> Path:
    """``<paths.key>/<region id>``, created on demand."""
    d = resolve_path(cfg, key) / cfg["region"]["id"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_hash(cfg: dict[str, Any]) -> str:
    clean = {k: v for k, v in cfg.items() if not k.startswith("_")}
    return hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()


def available_regions() -> list[str]:
    return sorted(p.stem for p in CONFIG_DIR.glob("*.yaml") if p.stem not in ("default",))
