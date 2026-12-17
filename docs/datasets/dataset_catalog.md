# Dataset catalog

All datasets are **real public data** downloaded by `scripts/download_datasets.py` (or step 03 of the
pipeline) for the Mount Isa–Cloncurry corridor, bbox **139.0–140.9 °E, 21.5–19.8 °S**.
Figures below (record counts, sizes, extents, dates) were produced by this project's own download
and processing on **2026-12-17**; they change when providers update their data. Each raw file has a
`.meta.json` sidecar (request, time, SHA-256, size, HTTP validators) and is listed with its checksum
in `data/processed/mount_isa/lineage_manifest.json`.

**Licence and attribution.** Every dataset is licensed **Creative Commons Attribution 4.0 (CC BY 4.0)**.
Required attribution: *"Contains data from the Geological Survey of Queensland and the Department of
Resources (State of Queensland, CC BY 4.0) and Geoscience Australia (Commonwealth of Australia,
CC BY 4.0)."* No restricted or confidential data are used.

## Summary

| Key | Dataset | Provider | Method | Raw format | Raw size | Records (raw → staged) | Source CRS |
|---|---|---|---|---|---|---|---|
| geology | Detailed solid geology (interpreted beneath cover) | Geological Survey of Queensland (GSQ) | ArcGIS REST query (paged) | GeoJSON | 46.0 MB | 44,489 → 44,476 polygons | EPSG:4283 (requested `outSR`) |
| faults | Detailed faults and shear zones | GSQ | ArcGIS REST query | GeoJSON | 21.1 MB | 56,529 → 56,516 lines | EPSG:4283 |
| mineral_occurrences | Mines and mineral occurrences (MINOCC) | GSQ | ArcGIS REST query | GeoJSON | 2.6 MB | 2,520 points | EPSG:4283 |
| geochemistry | Inorganic geochemistry – ore elements (GA geochemistry database) | Geoscience Australia (GA) | OGC WFS 2.0 (paged, GeoJSON) | GeoJSON | 31.3 MB | 3,493 samples → 23,221 analytical results | EPSG:4283 (declared, see notes) |
| gravity_stations | Gravity data stations | GSQ | ArcGIS REST query | GeoJSON | 11.4 MB | 27,679 stations → 83,037 measurements | EPSG:4283 |
| magnetics | Total magnetic intensity, reduced to pole (AWAGS 2019, Magmap2019) | GA (via NCI THREDDS) | THREDDS NetCDF Subset Service | NetCDF-4 | 2.1 MB | 761 × 681 grid | EPSG:4283 (documented; assigned) |
| dem | Elevation relative to geoid (Gravmap2019 support grid) | GA (via NCI THREDDS) | THREDDS NetCDF Subset Service | NetCDF-4 | 0.8 MB | 457 × 409 grid | EPSG:4283 (documented; assigned) |
| province | Structural framework – Mount Isa Province outline | GSQ | ArcGIS REST query | GeoJSON | 0.2 MB | 4 polygons | EPSG:4283 |
| local_government_areas | Local government area boundaries | Queensland Department of Resources | ArcGIS REST query | GeoJSON | < 0.1 MB | 4 polygons | EPSG:4283 |

Storage CRS in PostGIS and staged files: **EPSG:4326**. Metric distances, areas and lengths are
computed in **EPSG:28354 (GDA94 / MGA zone 54)** or on the geography type. Rasters stay in their
native grid and CRS.

## Dataset details

### geology – Detailed solid geology
- **Service:** `https://spatial-gis.information.qld.gov.au/arcgis/rest/services/GeoscientificInformation/GeologyDetailed/MapServer/17`
- **Download:** POST `query` with the study bbox (`inSR=4283`), `outSR=4283`, GeoJSON, paged by `objectid`
  (1,000 per page), `maxAllowableOffset=0.0002°` (server-side generalisation, ~20 m).
- **Fields used:** `objectid`, `ru_name`, `rock_type`, `lith_summ`, `dom_rock`, `age`, `map_symbol`; all
  other fields are kept in `attributes`.
- **Extent (staged):** 138.746–141.070 °E, 21.806–19.543 °S (polygons crossing the bbox are kept whole).
- **Update:** maintained by GSQ; no fixed schedule published. The pipeline re-queries the service when run
  with `--force-download`.
- **Limitations:** interpreted solid geology (beneath cover) – a model, not observations; 108 invalid
  polygons repaired with `make_valid`; 13 zero-area polygons removed (IDs in the lineage manifest);
  generalised geometry (~20 m) is unsuitable for detailed mapping at scales larger than ~1:50,000.
  `rock_type` is a unit class (e.g. *STRATIFIED UNIT*), not a lithology.

### faults – Detailed faults and shear zones
- **Service:** `.../GeologyDetailed/MapServer/4`; same method as geology.
- **Fields:** `name`, `type`, `id_desc`, `scale`.
- **Limitations:** most features have no name; 13 zero-length lines removed; interpreted structures of
  variable mapping scale.

### mineral_occurrences – MINOCC
- **Service:** `.../MiningResources/MapServer/12`.
- **Fields:** `site_no`, `occur_name`, `main_commodity_code`, `all_commodities`, `site_type`, `mine_status`,
  `deposit_size`, `loc_method`, `loc_accuracy`.
- **Limitations:** location accuracy varies (recorded in `location_accuracy`); 1,876 of 2,520 sites have Cu
  as the main commodity; occurrences reflect historical exploration effort, not a complete inventory.

### geochemistry – GA inorganic geochemistry (ore elements)
- **Service:** WFS 2.0 `https://services.ga.gov.au/gis/inorganic-geochemistry/wfs`, type
  `geochemistry:OreElements`, `outputFormat=application/json`, bbox in lat/lon axis order with
  `urn:ogc:def:crs:EPSG::4283`, paged with `sortBy`.
- **Fields:** `FINALISED_GEOCHEMISTRY_ID` (sample id), `SITE_ID`, sample type/material/lithology, depths,
  and analyte columns `CU_PPM`, `PB_PPM`, `ZN_PPM`, `AG_PPM`, `AU_PPB`, `CO_PPM`, `MO_PPM`,
  `FE2O3_TOTAL_WEIGHT_PERCENT` with `*_METHOD`/`*_TECHNIQUE`. `AS_PPM` is configured but **not present**
  in this layer (recorded in the lineage).
- **CRS note:** the GeoJSON has no `crs` member (readers assume WGS 84). The geometry was checked against
  each record's `LONG_GDA94`/`LAT_GDA94` fields (max difference 5×10⁻⁷°) and `SAMPLE_LOCATION_DATUM` is
  GDA94 for all 3,493 samples, so EPSG:4283 is declared in the configuration. (`ORIGINAL_DATUM` shows many
  samples were originally recorded in AGD66/AMG; GA has already converted them.)
- **Limitations:** 3,339 results are below detection (negative or `<x` values – kept and flagged);
  `AU_PPB` missing for 96 % of samples; depth missing for 69 %; samples are clustered (see
  `integration_coverage.json`: 38 % of 10 km cells empty) so statistics are not area-representative.

### gravity_stations – Gravity data stations
- **Service:** `.../Geophysics/MapServer/9`.
- **Fields:** `objectid` (station id), `station_no` (**survey number** – shared by many stations, kept as
  `survey_number`), `rl_ahd_m`, `observed_g`, `geoid_free_air`, `bouguer`, `stn_reliab`.
- **Units:** µm/s² (gravity units) as delivered; not converted.
- **Limitations:** `stn_reliab` empty for every station; station spacing varies by survey.

### magnetics – TMI RTP (AWAGS 2019)
- **Service:** NCI THREDDS NCSS, dataset
  `iv65/.../Magmap2019/Magmap2019-grid-tmi_rtp-AWAGS_MAG_2019.nc`, variable `Band1`, `horizStride=3`.
- **Resolution:** native ~0.000833° (~90 m); downloaded every 3rd cell → **~0.0025° (~270 m)** to keep the
  file small. Values are not resampled or interpolated.
- **CRS:** the NetCDF has no grid mapping (GDAL reports a placeholder sphere); GA documents the national
  grids as GDA94 geographic, so EPSG:4283 is assigned and the decision is logged.
- **Unit:** nT.

### dem – Elevation (Gravmap2019 DEM relative to geoid)
- **Service:** NCI THREDDS NCSS `.../Gravmap2019/Gravmap2019-grid-dem_geoid.nc`, stride 1
  (~0.0042°, ~460 m cells). Unit m. Same CRS handling as magnetics.
- **Limitations:** coarse support grid for gravity reductions; not a substitute for a high-resolution DEM.

### province – Mount Isa Province
- **Service:** `.../StructuralFramework/MapServer/103`; 4 polygons (province and subdivisions) intersecting the bbox.

### local_government_areas – LGA boundaries
- **Service:** `https://spatial-gis.information.qld.gov.au/arcgis/rest/services/Boundaries/AdminBoundariesFramework/MapServer/11`
  (`maxAllowableOffset=0.0005°`); 4 LGAs intersect the bbox (polygons kept whole).

## Data not used

- High-resolution national magnetic grids (~90 m) – the 3× stride subset was enough for per-sample
  values; change `stride` in `config/australia.yaml` for full resolution (≈9× larger download).
- Company exploration data (open-file reports, QDEX) – not machine-downloadable in a consistent schema.

## Zambia Copperbelt (open data)

Region `zambia_copperbelt`, bbox **26.8–29.0 °E, 13.6–12.0 °S** (`config/zambia.yaml`), downloaded
2026-12-17. Raw files and `.meta.json` sidecars are in `data/raw/zambia_copperbelt/`. **Limitations:**
`docs/zambia_adaptation.md`.

| Key | Dataset | Provider | Method | Raw size | Records | Source CRS | Licence |
|---|---|---|---|---|---|---|---|
| geology | Surficial geology of Africa, 1:5M (OFR 97-470A, GEO2_7G) | USGS | GDAL range read from remote zip | 4.2 MB | 5 polygons | EPSG:4326 (declared; no .prj) | Public domain |
| mineral_occurrences | Mineral Resources Data System | USGS | ArcGIS REST query | < 0.1 MB | 47 points | EPSG:4326 | Public domain |
| mining_areas | Copperbelt mining extent (doi:10.5066/P9LWU4FT), `Mining = 1` | USGS | zip download, read, deleted | 0.1 MB | 329 cells of 1 km² | EPSG:32735 | Public domain |
| magnetics | EMAG2v3, 4 km upward continued | NOAA NCEI | GDAL window of remote GeoTIFF | < 0.1 MB | 66 × 48 | EPSG:4326 (declared) | Public domain |
| dem | Copernicus DEM GLO-90, 6 COG tiles | ESA / Copernicus (AWS open data) | GDAL windows, mosaicked | 15 MB | 2,640 × 1,920 | EPSG:4326 | Copernicus DEM licence |
| provinces | ZMB ADM1 | geoBoundaries | zip download | 3.6 MB | 4 polygons | EPSG:4326 | CC BY 4.0 |
| districts | ZMB ADM2 | geoBoundaries | zip download | 4.7 MB | 15 polygons | EPSG:4326 | CC BY 4.0 |
