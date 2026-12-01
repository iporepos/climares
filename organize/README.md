# organize

Tools that tidy the data warehouse. Each runs as a dry run (plan only) unless `--apply`.

| Script | What it does |
|---|---|
| `organize_naturalearth.py` | Extracts the Natural Earth zips (`<scale>/<version>/SRC/`) flat into `T0/ASSETS/<cultural\|physical\|raster>/`, verifies every file (size or CRC), deletes each zip once verified, and removes clutter (`.DS_Store`, `__MACOSX`, ...). |

Run from this folder:

```bash
python organize_naturalearth.py --config organize_naturalearth.local.toml          # plan
python organize_naturalearth.py --config organize_naturalearth.local.toml --apply  # act
```
