# methods — how the source data were retrieved

Scripts and configs that retrieved or first processed the hydroclimatic source data of
the warehouse, kept here **as a record of the method**. Except for `urban-dependency/` and `lectures/`, they are not run from this
repository: the code is copied verbatim; in the configs, local paths are replaced by
placeholders (`/path/to/warehouse`, `/path/to/outputs`, `/path/to/inputs`). Each config
holds the years of its last run (the scripts were run in batches of years).

| Folder | Product | Source | Script | Result in the warehouse |
|---|---|---|---|---|
| `gee/` | MODIS ET, MODIS NDVI, SMAP | Google Earth Engine | `modis_et_1km.js`, `modis_veg_1km.js`, `smap.js` (see `gee/README.md`) | `NASA/MODIS-ET`, `NASA/MODIS-NDVI-01K`, `NASA/SMAP` |
| `modis_ndvi/` | MODIS NDVI | the GEE exports above | `mask_ndvi.py` + `mask.json`: land mask, crop, rescale to int8 (NDVI × 100, the `_01C_` files), nodata 127 | `NASA/MODIS-NDVI-01K/V100/T1/ASSETS/MONTHLY` |
| `chirps/` | CHIRP v3 rainfall | CHC server (direct download) | `download_chirps_ppt.py` + `chirps_config_ppt.json`: the 6 pentads of each month, and the monthly total summed from the unpacked pentads; uint16, whole mm | `UCSB/CHIRPS/V3/T1/ASSETS/PPT` (PENTADAL, MONTHLY) |
| `chirps/` | SPI | CHC, ready-made | `download_chirps_spi.py` + `chirps_config_spi.json`: the SPI ending at the last pentad of each month (pentad = month × 6), 6 and 12 pentads = SPI-1, SPI-2; int16, × 1000 | `UCSB/CHIRPS/V3/T1/ASSETS/SPI` |
| `chirps/` | SPEI | CHC, ready-made (CHIRPS3 + FLDAS) | `download_chirps_spei.py` + `chirps_config_spei_1..4.json` (four batches of years): monthly SPEI for 1, 2 and 9 months; int16, × 1000 | `UCSB/CHIRPS/V3/T1/ASSETS/SPEI` |
| `anomalies/` | MODIS ET, MODIS NDVI, SMAP | the monthly rasters above | `spatial_normals2.py` + `normals_*.json`: monthly and annual normals (mean, std) and A, R, Z anomalies; `move_files.py` renames them into the warehouse layout (see `anomalies/README.md`) | `.../MONTHLY_NORMALS`, `.../MONTHLY_ANOMALY-{A,R,Z}` (and `ANNUAL_*`) |

ERA5 (hourly → daily → monthly statistics, normals, anomalies, SPI and SRI) is processed
by the separate `get-era5` repository; its NetCDF files record the steps in their
attributes.

`urban-dependency/` is run from this repository: `urban_dependency.py` computes how many people depend
on each 1 km cell for their water (Atlas Águas), as a GeoTIFF with the intakes and contributing areas
behind it (see `urban-dependency/README.md`).

`lectures/` is different too: it holds the method lectures that **are** built from this repository
(see `lectures/README.md`).

## Facts the methods text needs

- **CHIRP or CHIRPS.** `chirps_config_ppt.json` downloads from
  `products/CHIRP-v3.0/pentads/...` (files `chirp-v3.0.*`): **CHIRP**, the
  satellite-and-model product *without* station blending. That config holds the last
  batch run (2010–2019); the files keep no record of their source. The author takes
  CHIRP as used for the whole record (decision of 2026-12-02), so the rainfall is
  reported as **CHIRP v3** (the warehouse folder keeps its name, `UCSB/CHIRPS/V3`).
- **SPI and SPEI are not computed here**: they are the Climate Hazards Center's own
  products. Per the CHC READMEs on the server
  (`https://data.chc.ucsb.edu/products/SPI/CHIRPS3/`,
  `https://data.chc.ucsb.edu/products/SPEI/C3_FLDAS_SPEI/`): SPI from CHIRPS3 final
  data; SPEI from CHIRPS3 monthly rainfall minus FLDAS reference evapotranspiration
  (FAO Penman–Monteith), fitted with a three-parameter log-logistic distribution per
  cell, duration and calendar end month (Vicente-Serrano et al., 2010). **Both use the
  1996–2025 climatology.** SPI downloads may fall back to CHC's *preliminary* files for
  the latest months (`allow_prelim = true`).
- **CHIRPS monthly totals** are sums of the six pentads of the month (CHC pentads are
  tied to the calendar month: five 5-day pentads and a sixth holding the rest).
