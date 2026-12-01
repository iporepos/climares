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
| `month_anomaly.py` | Maps of one product and period, side by side (double column): value and anomaly (Z by default; A or R), or value, normal and anomaly (`panels`). Period is a month (`2024-05`) or a year (`2024`); files found in the MONTHLY* or ANNUAL* folders. |
| `rebuild_all.py` | Rebuilds only the runs whose config or code changed (or whose outputs are missing). `--only <name>` for one figure, `--force` for a clean full rebuild, `--jobs N` in parallel. |
| `normals_grid.py` | The 12 monthly normals of a product: 2 rows × 6 mini-maps ("01 \| Jan" …), one shared colour scale and bar, region mean (μ) in each map. |
