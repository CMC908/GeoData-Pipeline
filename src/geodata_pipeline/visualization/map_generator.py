"""Static (PNG) and interactive (Folium HTML) maps of the integrated datasets.

Static maps are drawn in the region's projected CRS so the scale bar is in
true kilometres; every map carries the CRS, a north arrow and the data
attribution.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
import shapely
from matplotlib.colors import LogNorm
from pyproj import CRS

# Keys match the GSQ "rock_type" unit classes (substring match, checked in order).
ROCK_COLOURS = {
    "composite": "#b39ddb", "stratified": "#d9c89e", "intrusive": "#e57373", "geophysically": "#90a4ae",
    "sedimentary": "#e8d8a8", "volcanic": "#c0392b", "metamorphic": "#7f8c8d", "unknown": "#dfe6e9",
}
ROCK_LABELS = {"stratified": "Stratified unit (sed./volc./meta.)", "intrusive": "Intrusive unit",
               "geophysically": "Geophysically defined unit", "composite": "Composite unit"}


def _rock_colour(value: Any) -> str:
    v = str(value or "").lower()
    for k, c in ROCK_COLOURS.items():
        if k in v:
            return c
    return "#cfd8dc"


def scale_bar(ax: plt.Axes, length_km: float | None = None) -> None:
    """Scale bar for an axis in metres (projected CRS)."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    span_km = (x1 - x0) / 1000
    if length_km is None:
        nice = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500]
        length_km = next((n for n in nice if n >= span_km / 6), nice[-1])
    xs = x0 + 0.05 * (x1 - x0)
    ys = y0 + 0.05 * (y1 - y0)
    ax.plot([xs, xs + length_km * 1000], [ys, ys], color="k", lw=3, solid_capstyle="butt", zorder=10)
    ax.text(xs + length_km * 500, ys + 0.015 * (y1 - y0), f"{length_km:g} km", ha="center", va="bottom",
            fontsize=8, zorder=10, bbox={"facecolor": "white", "alpha": 0.7, "lw": 0, "pad": 1})


def north_arrow(ax: plt.Axes) -> None:
    ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.86), xycoords="axes fraction", ha="center", va="center",
                fontsize=10, fontweight="bold", arrowprops={"arrowstyle": "-|>", "color": "k", "lw": 1.3})


def _finish(fig: plt.Figure, ax: plt.Axes, title: str, crs: str, attribution: str, path: Path) -> Path:
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.set_xlabel("Easting (m)", fontsize=8)
    ax.set_ylabel("Northing (m)", fontsize=8)
    ax.tick_params(labelsize=7)
    ax.ticklabel_format(style="plain", useOffset=False)
    ax.set_aspect("equal")
    scale_bar(ax)
    north_arrow(ax)
    name = CRS.from_user_input(crs).name
    fig.text(0.01, 0.01, textwrap.fill(f"CRS: {name} ({crs}). {attribution}", 160), fontsize=6, va="bottom")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def overview_map(layers: dict[str, gpd.GeoDataFrame], projected_crs: str, attribution: str, path: Path,
                 title: str = "Integrated datasets", bbox: list[float] | None = None) -> Path:
    """Geology by rock type, faults, boundaries, mineral occurrences and geochemical samples."""
    fig, ax = plt.subplots(figsize=(9, 9))
    geol = layers.get("geology")
    if geol is not None and len(geol):
        g = geol.to_crs(projected_crs)
        g.plot(ax=ax, color=[_rock_colour(v) for v in g["rock_type"]], linewidth=0.05, edgecolor="white", zorder=1)
    for key in ("local_government_areas", "province"):
        b = layers.get(key)
        if b is not None and len(b):
            b.to_crs(projected_crs).boundary.plot(ax=ax, color="#2c3e50" if key == "province" else "#8e44ad",
                                                   lw=1.0, ls="-" if key == "province" else "--", zorder=4)
    faults = layers.get("faults")
    if faults is not None and len(faults):
        faults.to_crs(projected_crs).plot(ax=ax, color="0.35", lw=0.25, zorder=2)
    gc = layers.get("geochemistry")
    if gc is not None and len(gc) and "cu_ppm" in gc.columns:
        p = gc.to_crs(projected_crs)
        v = p["cu_ppm"].where(p["cu_ppm"] > 0)
        sc = ax.scatter(p.geometry.x, p.geometry.y, c=v, s=6, cmap="viridis", norm=LogNorm(vmin=max(v.min(), 0.1),
                        vmax=v.max()), zorder=5, edgecolors="none")
        cb = fig.colorbar(sc, ax=ax, fraction=0.03, pad=0.01, shrink=0.6)
        cb.set_label("Geochemical sample Cu (ppm, log scale)", fontsize=8)
    occ = layers.get("mineral_occurrences")
    if occ is not None and len(occ):
        o = occ.to_crs(projected_crs)
        cu = o["main_commodity"].astype(str).eq("Cu")
        ax.scatter(o.geometry.x[cu], o.geometry.y[cu], marker="^", s=14, c="#c0392b", edgecolors="k",
                   linewidths=0.3, zorder=6, label=f"Cu occurrence (n={int(cu.sum())})")
        ax.scatter(o.geometry.x[~cu], o.geometry.y[~cu], marker="^", s=8, c="#f1c40f", edgecolors="k",
                   linewidths=0.2, zorder=6, label=f"Other occurrence (n={int((~cu).sum())})")
    handles, labels = ax.get_legend_handles_labels()
    from matplotlib.patches import Patch

    handles += [Patch(color=ROCK_COLOURS[k], label=lab) for k, lab in ROCK_LABELS.items()]
    if bbox is not None:
        x0, y0, x1, y1 = gpd.GeoSeries([shapely.box(*bbox)], crs=4326).to_crs(projected_crs).total_bounds
        pad = 0.03 * max(x1 - x0, y1 - y0)
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
    leg = ax.legend(handles=handles, loc="lower right", fontsize=7, framealpha=1.0, title="Legend", title_fontsize=7)
    leg.set_zorder(20)
    return _finish(fig, ax, title, projected_crs, attribution, path)


def raster_map(raster_path: Path, title: str, unit: str, attribution: str, path: Path, cmap: str = "turbo",
               points: gpd.GeoDataFrame | None = None) -> Path:
    with rasterio.open(raster_path) as src:
        arr = src.read(1, masked=True).astype("float64").filled(np.nan)
        extent = (src.bounds.left, src.bounds.right, src.bounds.bottom, src.bounds.top)
        crs = src.crs.to_string()
    fig, ax = plt.subplots(figsize=(9, 9))
    vmin, vmax = np.nanpercentile(arr, [2, 98])
    im = ax.imshow(arr, extent=extent, cmap=cmap, vmin=vmin, vmax=vmax, interpolation="nearest")
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01, shrink=0.6)
    cb.set_label(unit, fontsize=8)
    if points is not None and len(points):
        p = points.to_crs(crs)
        ax.scatter(p.geometry.x, p.geometry.y, s=2, c="k", alpha=0.5, label="Geochemical samples")
        ax.legend(loc="lower right", fontsize=7)
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.set_xlabel("Longitude (°)", fontsize=8)
    ax.set_ylabel("Latitude (°)", fontsize=8)
    ax.set_aspect(1 / np.cos(np.radians((extent[2] + extent[3]) / 2)))
    north_arrow(ax)
    fig.text(0.01, 0.01, textwrap.fill(f"CRS: {CRS.from_user_input(crs).name} ({crs}), native grid. "
                                       f"{attribution}", 160), fontsize=6)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def coverage_map(extents: dict[str, list[float]], bbox: list[float], path: Path, attribution: str) -> Path:
    """Dataset extents (lon/lat) against the study-area bbox - shows coverage gaps."""
    fig, ax = plt.subplots(figsize=(8, 7))
    w, s, e, n = bbox
    ax.add_patch(plt.Rectangle((w, s), e - w, n - s, fill=False, ec="k", lw=2, label="Study area bbox"))
    colours = plt.cm.tab10.colors  # type: ignore[attr-defined]
    for i, (k, ext) in enumerate(extents.items()):
        if not ext:
            continue
        x0, y0, x1, y1 = ext
        ax.add_patch(plt.Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec=colours[i % 10], lw=1.2,
                                   ls=["-", "--", ":", "-."][i % 4], label=k))
    ax.set_xlim(w - 0.6, e + 0.6)
    ax.set_ylim(s - 0.6, n + 0.6)
    ax.set_aspect(1 / np.cos(np.radians((s + n) / 2)))
    ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1.01, 1))
    ax.set_title("Dataset extents vs study area (WGS 84 lon/lat)", fontsize=11, fontweight="bold")
    ax.set_xlabel("Longitude (°)", fontsize=8)
    ax.set_ylabel("Latitude (°)", fontsize=8)
    fig.text(0.01, 0.01, textwrap.fill(attribution, 150), fontsize=6)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def folium_map(layers: dict[str, gpd.GeoDataFrame], bbox: list[float], attribution: str,
               rasters: dict[str, Path] | None = None, max_points: int = 5000, max_polygons: int = 4000) -> Any:
    """Interactive Leaflet map. Large polygon layers are simplified for the browser only."""
    import folium
    from folium.plugins import MarkerCluster

    w, s, e, n = bbox
    m = folium.Map(location=[(s + n) / 2, (w + e) / 2], zoom_start=8, tiles="OpenStreetMap",
                   control_scale=True, attr="© OpenStreetMap contributors")
    geol = layers.get("geology")
    if geol is not None and len(geol):
        g = geol.to_crs(4326)
        if len(g) > max_polygons:
            g = g.sample(max_polygons, random_state=0)
        g = g.assign(geometry=g.geometry.simplify(0.002, preserve_topology=True))
        folium.GeoJson(g[["unit_name", "rock_type", "geometry"]], name="Geology (sample of polygons)",
                       style_function=lambda f: {"fillColor": _rock_colour(f["properties"]["rock_type"]),
                                                 "color": "#555", "weight": 0.2, "fillOpacity": 0.55},
                       tooltip=folium.GeoJsonTooltip(["unit_name", "rock_type"]), show=False).add_to(m)
    for key, colour in (("province", "#2c3e50"), ("local_government_areas", "#8e44ad")):
        b = layers.get(key)
        if b is not None and len(b):
            folium.GeoJson(b.to_crs(4326)[["name", "geometry"]], name=key.replace("_", " ").title(),
                           style_function=lambda f, c=colour: {"color": c, "weight": 2, "fillOpacity": 0},
                           tooltip=folium.GeoJsonTooltip(["name"])).add_to(m)
    occ = layers.get("mineral_occurrences")
    if occ is not None and len(occ):
        fg = folium.FeatureGroup(name="Mineral occurrences")
        for _, r in occ.to_crs(4326).head(max_points).iterrows():
            folium.CircleMarker([r.geometry.y, r.geometry.x], radius=3,
                                color="#c0392b" if r.get("main_commodity") == "Cu" else "#f39c12", fill=True,
                                fill_opacity=0.9, weight=0.5,
                                tooltip=f"{r.get('name') or ''} [{r.get('main_commodity')}] {r.get('source_site_id')}"
                                ).add_to(fg)
        fg.add_to(m)
    gc = layers.get("geochemistry")
    if gc is not None and len(gc):
        mc = MarkerCluster(name="Geochemical samples", show=False)
        for _, r in gc.to_crs(4326).head(max_points).iterrows():
            cu = r.get("cu_ppm")
            folium.CircleMarker([r.geometry.y, r.geometry.x], radius=2, color="#16a085", fill=True,
                                tooltip=f"{r.get('sample_id')}: Cu {cu if cu == cu else 'n/a'} ppm").add_to(mc)
        mc.add_to(m)
    for key, p in (rasters or {}).items():
        try:
            _raster_overlay(m, p, key)
        except Exception:  # noqa: BLE001 - overlay is optional decoration
            continue
    folium.LayerControl(collapsed=False).add_to(m)
    m.get_root().html.add_child(  # type: ignore[attr-defined]
        folium.Element(
        f"<div style='position:fixed;bottom:4px;left:60px;z-index:999;font-size:10px;background:white;"
        f"padding:2px 4px'>{attribution}</div>"))
    return m


def _raster_overlay(m: Any, path: Path, name: str) -> None:
    import folium

    with rasterio.open(path) as src:
        step = max(1, int(max(src.width, src.height) / 800))
        arr = src.read(1, masked=True)[::step, ::step].astype("float64").filled(np.nan)
        b = src.bounds
    lo, hi = np.nanpercentile(arr, [2, 98])
    norm = np.clip((arr - lo) / (hi - lo + 1e-12), 0, 1)
    rgba = plt.cm.turbo(norm)  # type: ignore[attr-defined]
    rgba[..., 3] = np.where(np.isfinite(arr), 0.65, 0)
    folium.raster_layers.ImageOverlay((rgba * 255).astype("uint8"), bounds=[[b.bottom, b.left], [b.top, b.right]],
                                      name=f"Raster: {name}", show=False).add_to(m)
