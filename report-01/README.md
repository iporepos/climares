# report-01

Figures and tables presenting the recently collected project datasets.

- Current focus: plotting figures. Expect several iterations.
- Style: house figure spec (`FIGURES.md`, kept in `inbox/`), implemented in
  `figstyle.py` (project copy; local changes are marked `climares change`).
- Each script is standalone and runs with
  `python <script>.py --config config.local.toml` (copy from `config.example.toml`).
- Outputs go to `report-01/outputs/` (git-ignored).

## Scripts

| Script | What it does |
|---|---|
| `view_map.py` | One raster map (GeoTIFF or NetCDF) as a single-column figure: equal-area projection, Natural Earth basemap, study region, colour bar below, details and clean JPGs at 600 dpi. |
