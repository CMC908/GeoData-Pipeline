# Zambia adaptation

## Status – read first

**No Zambian data were acquired, processed, analysed or displayed by this project.** What exists is a
region-agnostic pipeline (implemented and tested on Queensland data) and a configuration template
(`config/zambia_template.yaml`) whose data sources are **candidates that have not been verified**
(access, licence, schema, CRS). Nothing Zambian is fabricated or simulated.

| Component | Status |
|---|---|
| Config-driven region (bbox, CRS, datasets, field maps) | Implemented, tested (Mount Isa) |
| Local-file ingestion of GPKG / SHP / GeoJSON / CSV / GeoTIFF | Implemented, unit-tested |
| UTM zone 35S (EPSG:32735) metric calculations | Implemented in general code; not run on Zambian data |
| Arc 1950 datum handling | Proposed – requires choosing a transformation per dataset |
| Zambian geology, faults, geochemistry | Proposed – data access needed (Geological Survey Department) |
| Mineral occurrences (USGS MRDS, global) | Proposed – candidate open source, not downloaded |
| Elevation (Copernicus DEM GLO-30), magnetics (EMAG2v3) | Proposed – candidate open sources, not downloaded |
| Admin boundaries (geoBoundaries) | Proposed – candidate open source, not downloaded |

## Study-area template
Copperbelt Province, bbox 26.8–29.0 °E, 13.6–12.0 °S (approximate), source CRS EPSG:4326 for global
open datasets, projected CRS **EPSG:32735 (WGS 84 / UTM 35S)**. National datasets may be in
**Arc 1950** (geographic EPSG:4209; UTM 35S EPSG:20935).

## Differences from the Queensland case

| Aspect | Queensland | Zambia (expected) | Consequence |
|---|---|---|---|
| Data access | public REST/WFS/THREDDS services | mostly files on request; few web services | `kind: local_file`; download step becomes "place file" |
| Licences | uniform CC BY 4.0 | mixed / to be confirmed | record each licence; do not redistribute until confirmed |
| Geochemistry | national open database | no open national dataset identified | integration base dataset may be missing; pipeline stops at step 03 rather than inventing data |
| Geophysics resolution | ~90 m national grids | global EMAG2v3 is ~2 arc-min (~3.7 km) | per-sample magnetics far less informative |
| Datum | GDA94/GDA2020 | Arc 1950 (Clarke 1880) vs WGS 84 differences of the order of 100 m+ | transformation must be explicit (see below) |
| Schemas | stable service fields | per-file | `field_map` edited per file; validation reports missing fields |

## Procedure

1. **Obtain data** under its licence (e.g. Geological Survey Department via the Ministry of Mines and
   Minerals Development; USGS MRDS export for Zambia; Copernicus DEM tiles; geoBoundaries ZMB files).
2. **Place files** at the `path` in each template entry (`data/raw/zambia_copperbelt/<key>/...`).
3. **Inspect** them: `python -c "import pyogrio; print(pyogrio.read_info('<file>'))"` for fields and CRS.
4. **Edit the template**: `field_map` to real column names; `licence`; set `verified: true` with a comment
   saying what was checked; add `declared_crs` only with evidence (as done for the GA WFS layer).
5. **Datum**: if a file is in Arc 1950, keep `source_crs` as found in the file and let PROJ choose the
   transformation to WGS 84; record which transformation was used (`pyproj.Transformer.from_crs(...).description`)
   in the dataset's notes. Do not assume a null transformation.
6. **Run without the database first**: `python scripts/run_pipeline.py --region zambia --no-db`, read
   `outputs/reports/zambia_copperbelt/quality/quality_report.html`, fix mappings, repeat.
7. **Run fully** and validate with `scripts/validate_outputs.py --region zambia`.

## What would remain to be built
- A downloader for any Zambian web services that become available (add a `kind` in
  `pipelines/base.acquire`).
- Field-mapping presets for the Geological Survey Department's map schemas once seen.
- If no geochemistry is available, integration can use mineral occurrences as the base dataset (change
  `integration.base`); the per-sample table would then describe occurrences, not samples.
