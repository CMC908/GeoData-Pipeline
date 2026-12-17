# Zambia adaptation

## Status

The pipeline has been run for the **Copperbelt, Zambia** on **real, openly available data only**
(`config/zambia.yaml`, region id `zambia_copperbelt`, run 2026-12-17). It completes all 12 steps,
including the PostGIS load and validation, and appears in the dashboard as *Zambia Copperbelt (open
data)*.

The open data for Zambia are much coarser and less complete than the Queensland data. **Read the
limitations below before drawing any conclusion from the Zambian outputs.** Nothing has been invented,
interpolated or simulated to fill the gaps.

National data from the Geological Survey Department (geological sheets, faults, geochemistry) are not
openly available. `config/zambia_template.yaml` shows how they would be added as local files once
obtained.

## Datasets used

Each source was checked on 2026-12-17 for access, licence, fields and CRS.

| Dataset | Source | Records in study area | Licence |
|---|---|---|---|
| Geology | USGS *Surficial geology of Africa* 1:5,000,000 (OFR 97-470A, v2.0, 2002), GEO2_7G | 5 polygons | Public domain |
| Mineral sites | USGS Mineral Resources Data System (MRDS), ArcGIS service | 47 sites | Public domain |
| Mining extent | USGS *Artisanal, small-scale and large-scale mining in the Copperbelt* (doi:10.5066/P9LWU4FT) | 329 cells of 1 km² | Public domain |
| Magnetics | NOAA EMAG2v3, 2 arc-minutes, 4 km altitude (doi:10.7289/V5H70CVX) | 66 × 48 cells | Public domain |
| Elevation | Copernicus DEM GLO-90 (6 tiles mosaicked) | 2,640 × 1,920 cells | Copernicus DEM licence (free, with attribution) |
| Provinces | geoBoundaries ZMB ADM1 (source: Zambia Data Hub, 2020) | 4 | CC BY 4.0 |
| Districts | geoBoundaries ZMB ADM2 (GRID3 / Office of the Surveyor General, 2020) | 15 | CC BY 4.0 |

### How the data were obtained

- **Range reads from a zip:** the geology shapefile is read directly from the 221 MB USGS zip using
  HTTP range requests (`kind: remote_vector`, `access: range`). Only the needed bytes are transferred.
- **Whole-zip download:** ScienceBase does not support range requests. The 4.5 MB mining zip is
  downloaded, read and deleted (`access: download`), and its SHA-256 is kept in the raw file's
  `.meta.json`.
- **Raster windows:** only the study-area window of the global EMAG2v3 GeoTIFF and the Copernicus
  cloud-optimised GeoTIFF tiles is read (`kind: raster_window`). Cell values and grids are not changed.

### Integration

There is no open geochemistry, so the base layer of the integrated table is the **47 MRDS sites**
(`integration.base: mineral_occurrences`). Each site gets:
- its geology unit;
- the nearest mapped mining cell within 10 km (42 of 47 have one; median distance 814 m);
- the EMAG2v3 magnetic anomaly and Copernicus elevation at the site.

The result is in `data/processed/zambia_copperbelt/integrated_samples.csv`. It is kept as files only:
the database table `integrated_samples` is defined for geochemical samples.

## Limitations of the open Zambian data

| # | Limitation | Effect on results |
|---|---|---|
| 1 | **There is no open geochemistry.** No open soil, stream-sediment or rock geochemistry for Zambia was found; mine data are proprietary. | No element statistics, anomalies or geochemical integration. The analysis is about *sites*, not samples. |
| 2 | **The geology is 1:5,000,000 and divided by age only.** 41,189 of 42,261 km² (97 %) of the study area is a single polygon labelled "Precambrian"; the remaining 3 % is Quaternary/Cenozoic cover. There are no lithologies and no Katanga Supergroup, Roan or basement units. | Every MRDS site falls in "Precambrian". The geology join carries no information for exploration; it only demonstrates the method. |
| 3 | **There are no open fault data.** No open fault or structure layer covering the Copperbelt was found. | No structural integration (the Queensland run uses 56,516 faults). |
| 4 | **MRDS is small, dated and positionally uncertain.** Only 47 sites, and systematic updates stopped in 2011. 10 of the 47 are processing plants (smelters and refineries), not deposits. 3 share coordinates with another site, e.g. the Mufulira smelter and refinery. At least one location is clearly wrong: "Kabwe Mine" is placed at 13.45°S, 27.80°E, but the Kabwe (Broken Hill) mine is at about 14.4°S, 28.4°E, outside the study area. 8 of 47 sites lie in the DRC. | Treat MRDS positions as approximate (kilometres). Counts are not a mineral inventory. Plants inflate "Cu" counts. |
| 5 | **The mining layer is a 1 km grid, not mapped outlines.** Each cell is flagged as large-scale (LSM) or artisanal/small-scale (ASM) mining from 2019–2023 imagery. 294 of the 329 cells are in Zambia and 35 in the DRC. Only 39 cells carry a Zambian commodity attribute. | Distances to mining are accurate to about ±0.7 km (half a cell diagonal). Areas are multiples of 1 km². |
| 6 | **The magnetics are regional only.** EMAG2v3 has 2 arc-minute cells (about 3.6 km) at 4 km altitude. 3,149 of the 3,168 cells in the window come from the commercial Getech compilation, contributed at reduced resolution; NOAA's error estimate is 116 nT per cell. | Only regional trends are visible. Deposit-scale anomalies cannot be resolved. Compare: Queensland TMI-RTP is about 80 m. |
| 7 | **The DEM is a 90 m surface model.** Copernicus GLO-90 includes vegetation, buildings and open pits. | Elevation at a site can be a pit floor or a canopy top. Fine for regional relief, not for site levels. |
| 8 | **There is no gravity.** No open station-level gravity for Zambia was found. Global satellite models are too coarse to sample per site. | The gravity join used in Queensland is absent. |
| 9 | **The study area is a rectangle, not the province.** Only 77 % of the bbox is in Zambia: it also covers parts of the DRC and of North-Western, Central and Luapula provinces. It contains 86 % of Copperbelt Province. North-Western Province mines (Kansanshi, Lumwana, Sentinel) are outside it. | Region statistics mix countries and provinces. Filter by the province or district layers when needed. |
| 10 | **All sources are WGS 84.** No Arc 1950 data were used, so no datum transformation was needed. National data in Arc 1950 would need one (see below). | None for this run. |
| 11 | **The sampling is biased.** The 47 sites cluster along the mineralised belt: 88 % of 10 km cells contain none. | Site-based statistics describe known mining districts, not the region. |

**Bottom line:** the Zambian run shows that the pipeline works end to end on real Zambian data, with
provenance, validation, a database and maps. It also shows that **open data are not enough for
exploration-grade analysis of the Copperbelt.** Geological Survey Department maps, company or
government geochemistry, and modern airborne geophysics would be needed for that.

## Adding national data later

1. **Obtain the data** under its licence. Examples: Geological Survey Department 1:100,000 sheets,
   fault layers and geochemistry through the Ministry of Mines and Minerals Development; airborne
   geophysics (for example the 2000s national survey programmes).
2. **Place the files** at the `path` in `config/zambia_template.yaml`, or add entries to
   `config/zambia.yaml` with `kind: local_file`.
3. **Inspect each file:** `python -c "import pyogrio; print(pyogrio.read_info('<file>'))"` shows its
   fields and CRS.
4. **Map the fields:** set `field_map` to the real column names. Add `derive` rules for code lists, as
   was done here for the USGS geology codes.
5. **Datum:** if a file is in Arc 1950 (EPSG:4209; UTM 35S is EPSG:20935), keep its CRS and record the
   PROJ transformation used (`pyproj.Transformer.from_crs(...).description`). Do not assume a null
   transformation: Arc 1950 and WGS 84 differ by the order of 100 m or more.
6. **Rebase integration on samples:** set `integration.base: geochemistry` once samples exist. The
   integrated database table then loads as it does for Queensland.
7. **Run without the database first:** `python scripts/run_pipeline.py --region zambia --no-db`. Read
   the quality report, then run in full.
