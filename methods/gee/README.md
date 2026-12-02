# methods/gee — Google Earth Engine retrieval scripts

The Earth Engine scripts (JavaScript, Code Editor) that retrieved the MODIS and SMAP
source rasters of the warehouse. They are kept here **as a record of the method**,
verbatim as they were run, with the year or date range of the last run still set
(the scripts were re-run with other years to cover the full record). They are not
run from this repository: paste one into https://code.earthengine.google.com, set the
years, run it, then start the export tasks by hand.

Later steps (reprojection to the warehouse grids, monthly means of the SMAP weeks,
normals, anomalies) were done outside Earth Engine; see the warehouse products.

| Script | Earth Engine collection | Native step | What it exports | Warehouse product |
|---|---|---|---|---|
| `modis_et_1km.js` | `MODIS/061/MOD16A2GF` (gap-filled, v061) | 8-day composites, 500 m | Monthly ET and PET: sum of the 8-day composites **starting** in each month, then mean to `scaleMeters` (set to 10 km in the copy kept here) in the native sinusoidal projection; int16, raw units (× 0.1 = mm/month), nodata −32768 | `NASA/MODIS-ET` (AET, PET) |
| `modis_veg_1km.js` | `MODIS/061/MOD13A3` | monthly (1 km) | Monthly NDVI (or EVI) as published, QA-masked (SummaryQA 0 good, 1 marginal), int16, scale 0.0001, fill −3000, EPSG:4326 at 1 km | `NASA/MODIS-NDVI-01K` (the 10 km product is derived from it) |
| `smap.js` | `NASA/SMAP/SPL3SMP_E/005` (to 2023-12-03), `.../006` (from 2023-12-04) | daily, AM and PM passes | 7-day mean composites of both passes, windows restarting on day 1 of every month (the last window of a month is shorter), EPSG:4326 at 9 km, float | `NASA/SMAP` (sources in C005, C006; monthly in V100) |

Points worth stating in the methods text:

- **MODIS ET monthly totals** count each 8-day composite in the month its period
  starts, with no split at the month boundary (the script's own note): totals can be
  off by a few days' ET at month edges.
- **MODIS NDVI** is the published monthly product (MOD13A3), not an aggregate of
  8-day data.
- **SMAP** is built from daily retrievals into weekly windows that never cross a month
  boundary, so the monthly value is made from complete, non-overlapping weeks of that
  month. The script switches collections by hand (version 005 before 2023-12-04,
  006 after).
- `smap.js` ends with a stray `print("hello")` line, kept as run.
