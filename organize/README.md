# organize

Tools that tidy the data warehouse. Each runs as a dry run (plan only) unless `--apply`.

| Script | What it does |
|---|---|
| `organize_naturalearth.py` | Extracts the Natural Earth zips (`<scale>/<version>/SRC/`) flat into `T0/ASSETS/<cultural\|physical\|raster>/`, verifies every file (size or CRC), deletes each zip once verified, and removes clutter (`.DS_Store`, `__MACOSX`, ...). |
| `organize_mapbiomas.py` | MapBiomas land-cover rasters: counts every class code in every raster (exact, cached in `cache/`), checks them against the legend tables in `mapbiomas_legends/` (transcribed from the official legend PDFs), moves the rasters from T0 to T1 under the warehouse naming, and writes a QGIS `.qml` style next to each one. Nothing is deleted. |
| `to_warehouse.py` | Copies finished local outputs or downloads into the warehouse: each `[[transfers]]` block maps a source folder, or the files inside a zip, to warehouse paths with a token pattern (renames, sub-folders). Copy to `.part`, SHA-256 check against the source read back from the warehouse, rename; identical files skipped, differing ones reported as conflicts (kept unless `overwrite`); `manifest.csv` per destination folder. Refuses a source still being written (`*.tmp.tif`, `*.partial.tif`, `*.part`). Never deletes anything. `--only <group>` runs some blocks (`era5`, `plata`, `amazonia`, `brdwgd`). |

Run from this folder:

```bash
python organize_naturalearth.py --config organize_naturalearth.local.toml          # plan
python organize_naturalearth.py --config organize_naturalearth.local.toml --apply  # act
python organize_mapbiomas.py --config organize_mapbiomas.local.toml            # plan (+ class census)
python organize_mapbiomas.py --config organize_mapbiomas.local.toml --apply    # act
python to_warehouse.py --config to_warehouse.local.toml --only era5          # plan
python to_warehouse.py --config to_warehouse.local.toml --only era5 --apply  # copy
```

`rename_version.py` renames a product's VERSION folder in place, together with the version token in the file names under it (e.g. `V001` → `V100`), and updates the names listed in `manifest.csv`. Same-disk renames only: nothing is copied or deleted. Dry run unless `--apply`; an interrupted run can be run again.

```bash
python rename_version.py --config rename_version.local.toml          # plan
python rename_version.py --config rename_version.local.toml --apply  # rename
```
