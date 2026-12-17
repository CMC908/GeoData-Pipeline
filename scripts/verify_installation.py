"""Verify that the installation works on this machine.

    python scripts/verify_installation.py

Checks the Python version, required packages, GDAL/PROJ (including a real
coordinate transformation), raster and vector I/O, configuration loading,
write access to the output folders, and the optional database connection.
Nothing is downloaded. Exit code 0 when every required check passes.
"""

from __future__ import annotations

import importlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

REQUIRED = ["numpy", "pandas", "pyarrow", "geopandas", "shapely", "pyproj", "rasterio", "pyogrio", "pandera",
            "sqlalchemy", "geoalchemy2", "psycopg", "yaml", "requests", "dotenv", "psutil", "jinja2", "streamlit",
            "plotly", "folium", "streamlit_folium", "matplotlib"]
ok_all = True


def report(ok: bool, msg: str, required: bool = True) -> None:
    global ok_all
    ok_all &= ok or not required
    print(f"{'OK  ' if ok else ('FAIL' if required else 'WARN')} {msg}")


def main() -> int:
    report(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]} (3.11+ required)")
    for m in REQUIRED:
        try:
            mod = importlib.import_module(m)
            report(True, f"{m} {getattr(mod, '__version__', '')}")
        except Exception as exc:  # noqa: BLE001
            report(False, f"{m}: {exc}")
    try:
        import numpy as np
        import rasterio
        from pyproj import Transformer
        from rasterio.transform import from_origin

        x, y = Transformer.from_crs(4283, 28354, always_xy=True).transform(139.5, -20.7)
        report(abs(x - 342_000) < 5_000 and abs(y - 7_710_000) < 10_000,
               f"PROJ transform GDA94 -> MGA54 ({x:,.0f} E, {y:,.0f} N); PROJ {rasterio.__proj_version__}, "
               f"GDAL {rasterio.__gdal_version__}")
        import geopandas as gpd
        from shapely.geometry import Point

        with tempfile.TemporaryDirectory() as td:
            g = gpd.GeoDataFrame({"a": [1]}, geometry=[Point(139.5, -20.7)], crs=4326)
            g.to_file(Path(td) / "t.gpkg")
            g.to_parquet(Path(td) / "t.parquet")
            report(len(gpd.read_file(Path(td) / "t.gpkg")) == 1, "GeoPackage / GeoParquet read-write")
            with rasterio.open(Path(td) / "t.tif", "w", driver="GTiff", width=2, height=2, count=1, dtype="float32",
                               crs="EPSG:4326", transform=from_origin(139.0, -20.0, 0.1, 0.1)) as dst:
                dst.write(np.ones((1, 2, 2), dtype="float32"))
            report(True, "GeoTIFF write")
    except Exception as exc:  # noqa: BLE001
        report(False, f"geospatial stack: {exc}")
    try:
        from geodata_pipeline.utils.config_loader import load_config, resolve_path

        cfg = load_config("australia")
        report(True, f"configuration loads ({len(cfg['datasets'])} datasets)")
        for k in ("raw", "staging", "processed", "reports"):
            p = resolve_path(cfg, k)
            p.mkdir(parents=True, exist_ok=True)
            t = p / ".write_test"
            t.write_text("x")
            t.unlink()
        report(True, "data/ and outputs/ are writable")
        raw = resolve_path(cfg, "raw") / cfg["region"]["id"]
        n = len(list(raw.glob("*/*.meta.json"))) if raw.exists() else 0
        report(n > 0, f"cached raw datasets: {n} (run scripts/download_datasets.py if 0; needed for offline use)",
               required=False)
    except Exception as exc:  # noqa: BLE001
        report(False, f"configuration: {exc}")
    try:
        from geodata_pipeline.database.connection import check_connection

        st = check_connection()
        report(st["ok"] and bool(st.get("postgis")),
               "PostGIS database: " + (str(st.get("postgis")).split(" ")[1] if st.get("postgis")
                                        else st.get("error", "PostGIS extension not enabled")), required=False)
    except Exception as exc:  # noqa: BLE001
        report(False, f"database check: {exc}", required=False)
    print("\nInstallation OK" if ok_all else "\nInstallation has problems (see FAIL lines)")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
