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
import pandas as pd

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


PALETTE = ["#d9c89e", "#e57373", "#90a4ae", "#b39ddb", "#81c784", "#ffb74d", "#4fc3f7", "#f06292", "#a1887f",
           "#dce775"]
OUTLINE_STYLES = [("#2c3e50", "-", 1.1), ("#8e44ad", "--", 0.8), ("#16a085", ":", 0.8), ("#7f8c8d", "-.", 0.7)]


def geology_colours(rock_types: pd.Series) -> tuple[list[str], list[tuple[str, str]]]:
    """Colours per polygon and legend entries. The Queensland (GSQ) unit classes keep their fixed colours;
    other classifications get a qualitative palette over the classes actually present."""
    vals = rock_types.fillna("unknown").astype(str)
    if vals.str.lower().map(lambda v: any(k in v for k in ROCK_LABELS)).all():
        present = [k for k in ROCK_LABELS if vals.str.lower().str.contains(k).any()]
        return [_rock_colour(v) for v in vals], [(ROCK_COLOURS[k], ROCK_LABELS[k]) for k in present]
    classes = sorted(vals.unique())
    cmap = {c: PALETTE[i % len(PALETTE)] for i, c in enumerate(classes)}
    return [cmap[v] for v in vals], [(cmap[c], c[:45]) for c in classes]


def overview_map(layers: dict[str, gpd.GeoDataFrame], projected_crs: str, attribution: str, path: Path,
                 title: str = "Integrated datasets", bbox: list[float] | None = None,
                 outlines: list[str] | None = None, fills: list[str] | None = None,
                 lines: list[str] | None = None, base_key: str = "geochemistry",
                 labels: dict[str, str] | None = None) -> Path:
    """Geology polygons, line features, boundary outlines, filled area features, mineral occurrences and
    (when present) geochemical samples coloured by Cu."""
    from matplotlib.patches import Patch

    labels = labels or {}
    outlines = ["province", "local_government_areas"] if outlines is None else outlines
    lines = ["faults"] if lines is None else lines
    fig, ax = plt.subplots(figsize=(9, 9))
    extra_handles: list[Any] = []
    geol = layers.get("geology")
    geol_legend: list[tuple[str, str]] = []
    if geol is not None and len(geol):
        g = geol.to_crs(projected_crs)
        colours, geol_legend = geology_colours(g["rock_type"] if "rock_type" in g else pd.Series(["unknown"] * len(g)))
        g.plot(ax=ax, color=colours, linewidth=0.05, edgecolor="white", zorder=1)
    for key in fills or []:
        f = layers.get(key)
        if f is None or not len(f):
            continue
        f = f.to_crs(projected_crs)
        types = f["boundary_type"].fillna("area").astype(str) if "boundary_type" in f else pd.Series(["area"] * len(f))
        for i, t in enumerate(sorted(types.unique())):
            colour = ["#6d4c41", "#ff7043", "#5c6bc0"][i % 3]
            f[types.values == t].plot(ax=ax, color=colour, edgecolor=colour, linewidth=0.2, zorder=3, alpha=0.85)
            n = int((types == t).sum())
            extra_handles.append(Patch(color=colour, label=f"{labels.get(key, key)}: {t} (n={n})"))
    for i, key in enumerate(outlines):
        b = layers.get(key)
        if b is not None and len(b):
            colour, ls, lw = OUTLINE_STYLES[i % len(OUTLINE_STYLES)]
            b.to_crs(projected_crs).boundary.plot(ax=ax, color=colour, lw=lw, ls=ls, zorder=4)
            extra_handles.append(plt.Line2D([], [], color=colour, ls=ls, lw=lw, label=labels.get(key, key)))
    for key in lines:
        ln = layers.get(key)
        if ln is not None and len(ln):
            ln.to_crs(projected_crs).plot(ax=ax, color="0.35", lw=0.25, zorder=2)
    gc = layers.get(base_key) if base_key != "mineral_occurrences" else None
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
        ax.scatter(o.geometry.x[cu], o.geometry.y[cu], marker="^", s=22 if len(o) < 200 else 14, c="#c0392b",
                   edgecolors="k", linewidths=0.3, zorder=6, label=f"Cu occurrence (n={int(cu.sum())})")
        ax.scatter(o.geometry.x[~cu], o.geometry.y[~cu], marker="^", s=14 if len(o) < 200 else 8, c="#f1c40f",
                   edgecolors="k", linewidths=0.2, zorder=6, label=f"Other occurrence (n={int((~cu).sum())})")
    handles, _ = ax.get_legend_handles_labels()
    handles += extra_handles + [Patch(color=c, label=lab) for c, lab in geol_legend]
    if bbox is not None:
        x0, y0, x1, y1 = gpd.GeoSeries([shapely.box(*bbox)], crs=4326).to_crs(projected_crs).total_bounds
        pad = 0.03 * max(x1 - x0, y1 - y0)
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
    leg = ax.legend(handles=handles, loc="lower right", fontsize=7, framealpha=1.0, title="Legend", title_fontsize=7)
    leg.set_zorder(20)
    return _finish(fig, ax, title, projected_crs, attribution, path)


def raster_map(raster_path: Path, title: str, unit: str, attribution: str, path: Path, cmap: str = "turbo",
               points: gpd.GeoDataFrame | None = None, points_label: str = "Geochemical samples") -> Path:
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
        ax.scatter(p.geometry.x, p.geometry.y, s=2 if len(p) > 200 else 10, c="k", alpha=0.6, label=points_label)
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
               rasters: dict[str, Path] | None = None, max_points: int = 5000, max_polygons: int = 4000,
               outlines: dict[str, str] | None = None, fills: dict[str, str] | None = None) -> Any:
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
        colours, _ = geology_colours(g["rock_type"])
        g = g.assign(_fill=colours)
        folium.GeoJson(g[["unit_name", "rock_type", "_fill", "geometry"]], name="Geology (sample of polygons)",
                       style_function=lambda f: {"fillColor": f["properties"]["_fill"],
                                                 "color": "#555", "weight": 0.2, "fillOpacity": 0.55},
                       tooltip=folium.GeoJsonTooltip(["unit_name", "rock_type"]), show=False).add_to(m)
    outlines = outlines if outlines is not None else {"province": "Geological province",
                                                      "local_government_areas": "Local government areas"}
    for i, (key, label) in enumerate(outlines.items()):
        b = layers.get(key)
        if b is not None and len(b):
            colour = OUTLINE_STYLES[i % len(OUTLINE_STYLES)][0]
            folium.GeoJson(b.to_crs(4326)[["name", "geometry"]], name=label,
                           style_function=lambda f, c=colour: {"color": c, "weight": 2, "fillOpacity": 0},
                           tooltip=folium.GeoJsonTooltip(["name"])).add_to(m)
    for key, label in (fills or {}).items():
        f = layers.get(key)
        if f is not None and len(f):
            cols = [c for c in ("name", "boundary_type") if c in f.columns]
            folium.GeoJson(f.to_crs(4326)[[*cols, "geometry"]], name=label,
                           style_function=lambda ft: {"color": "#bf360c", "weight": 0.5, "fillColor":
                                                      "#ff7043" if "large" in str(ft["properties"].get(
                                                          "boundary_type", "")) else "#6d4c41",
                                                      "fillOpacity": 0.7},
                           tooltip=folium.GeoJsonTooltip(cols)).add_to(m)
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
