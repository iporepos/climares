# report-01

Figures and tables presenting the recently collected project datasets.

- Current focus: plotting figures. Expect several iterations.
- Style: house figure spec (`FIGURES.md`, kept in `inbox/`), implemented in
  `figstyle.py` (project copy; local changes are marked `climares change`).
- Each script is standalone and runs with
  `python <script>.py --config <script>.local.toml` (copy from `<script>.example.toml`).
- Outputs go to `report-01/outputs/` (git-ignored).

## Scripts

| Script | What it does |
|---|---|
| `view_map.py` | One raster map (GeoTIFF or NetCDF) as a single-column figure, drawn on its source cells (each projected as its own quadrilateral): equal-area projection, Natural Earth basemap, study region, colour bar below, details and clean JPGs at 600 dpi. |
| `month_anomaly.py` | Two maps of one product and month, side by side (double column): a) the monthly value, b) its anomaly (Z by default; A or R). Files found by month in the product folder. |
| `rebuild_all.py` | Deletes the output folders and reruns every listed (script, config) pair. Run it after any change. |
