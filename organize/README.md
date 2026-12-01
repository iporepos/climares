# organize

Tools that tidy the data warehouse. Each runs as a dry run (plan only) unless `--apply`.

| Script | What it does |
|---|---|
| `organize_naturalearth.py` | Extracts the Natural Earth zips (`<scale>/<version>/SRC/`) flat into `T0/ASSETS/<cultural\|physical\|raster>/`, verifies every file (size or CRC), deletes each zip once verified, and removes clutter (`.DS_Store`, `__MACOSX`, ...). |
| `organize_mapbiomas.py` | MapBiomas land-cover rasters: counts every class code in every raster (exact, cached in `cache/`), checks them against the legend tables in `mapbiomas_legends/` (transcribed from the official legend PDFs), moves the rasters from T0 to T1 under the warehouse naming, and writes a QGIS `.qml` style next to each one. Nothing is deleted. |

Run from this folder:

```bash
python organize_naturalearth.py --config organize_naturalearth.local.toml          # plan
python organize_naturalearth.py --config organize_naturalearth.local.toml --apply  # act
python organize_mapbiomas.py --config organize_mapbiomas.local.toml            # plan (+ class census)
python organize_mapbiomas.py --config organize_mapbiomas.local.toml --apply    # act
```
