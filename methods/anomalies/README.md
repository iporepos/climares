# methods/anomalies — normals and anomalies of the MODIS and SMAP products

The tool that built the annual values, normals and anomalies of the remote-sensing
products in the warehouse (MODIS ET and PET, MODIS NDVI, SMAP), kept here **as a record
of the method**. The code is copied verbatim; in the configs, local paths are replaced
by placeholders. ERA5 normals and anomalies are made by the separate `get-era5`
repository; CHIRP SPI and SPEI come ready-made from the Climate Hazards Center.

| File | Role |
|---|---|
| `spatial_normals2.py` | PLANS standalone tool: from a folder of monthly rasters, annual statistics, monthly and annual normals over a horizon, and absolute, relative and z-score anomalies |
| `normals_ndvi.json` | MODIS NDVI 1 km, normals 2001–2021 |
| `normals_aet.json`, `normals_pet.json` | MODIS ET and PET, normals 2001–2021 |
| `normals_smap.json` | SMAP soil moisture, normals 2015–2025 (`normals.json` in the original folder) |
| `move_files.py` + `move_files.json` | Renames the tool's outputs into the warehouse naming (`<PREFIX>_<STAT>_<RESOL>_<SCALE>_<EPOCH or date>`) and folders (`MONTHLY_NORMALS`, `MONTHLY_ANOMALY-Z`, …), with a QGIS style next to each file. The config kept is the one of its last run (a Brazil product); the YAKU products used the same scheme |

Points worth stating in the methods text (see the report's methods section):

- **Normals:** per calendar month, mean and standard deviation over the horizon,
  ignoring missing years (`np.nanmean`, `np.nanstd`). The standard deviation is the
  **population** one (divides by n, `ddof = 0`); ERA5 uses the sample one (n − 1).
- **Anomalies:** A = x − mean; R = 100 (x − mean) / mean, missing where mean = 0;
  Z = (x − mean) / std, missing where std = 0. No other floor.
- **Storage:** relative and z-score anomalies are written as Int16 × 100 (the `_01C`
  files); absolute anomalies as float32.
- **Annual values** need at least 8 months of data in the year (`min_months = 8`).
- The configs name the source folders by the version names of the time
  (`MODIS-NDVI-1K`, `MODIS-ET/V0`, `SMAP/V1`); those folders are now `MODIS-NDVI-01K/V100`,
  `MODIS-ET/V100` and `SMAP/V100`.
