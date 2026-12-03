# report-01

Figures and tables presenting the recently collected project datasets.

- Current focus: plotting figures. Expect several iterations.
- Style: house figure spec (`FIGURES.md`, kept in `inbox/`), implemented in
  `figstyle.py` (project copy; local changes are marked `climares change`).
- The configs are in `configs/`: the templates (`<script>.example.toml`, tracked) and the active
  ones (`*.local.toml`, git-ignored). Relative paths in a config start at its own folder
  (`../outputs/...`, `../cache/...`).
- Each script is standalone and runs from this folder with
  `python <script>.py --config configs/<script>.local.toml`.
- Outputs go to `report-01/outputs/` (git-ignored).
- The documents made of these figures (raster catalog, urban supply catalog, YAKU report) are in `documents/`, each with
  its own `build.py`; see `documents/README.md`.

## Scripts

| Script | What it does |
|---|---|
| `view_map.py` | One raster map (GeoTIFF or NetCDF) as a single-column figure, drawn on its source cells (each projected as its own quadrilateral): equal-area projection, Natural Earth basemap, study region, colour bar below, details and clean JPGs at 600 dpi. |
| `month_anomaly.py` | Maps of one product and period, side by side (double column): value and anomaly (Z by default; A or R), or value, normal and anomaly (`panels`). Period is a month (`2024-05`) or a year (`2024`); files found in the MONTHLY* or ANNUAL* folders. |
| `compare_maps.py` | 2–3 chosen panels side by side (or stacked): the same variable on different dates or different variables; each panel = product + period + kind (value, normal, anomaly). Same product and kind share one colour scale. Products defined in the config. |
| `series_story.py` | a) monthly series of the area mean and interquartile range over a chosen range; b) mini-maps of chosen months (default 5, evenly spaced) linked to the series by marks and connectors. Uses the normals series cache. |
| `batch_frames.py` | Temporal batches (animation frames): runs `view_map.py` or `month_anomaly.py` once per period on an existing config (`--set` overrides only), then makes a GIF. |
| `rebuild_all.py` | Rebuilds only the runs whose config or code changed (or whose outputs are missing). `--only <name>` for one figure, `--force` for a clean full rebuild, `--jobs N` in parallel. |
| `index_series.py` | Yearly area means of the land use indices over one area, one line per index (cached). |
| `rsh_vi_normals.py` | Recomputes normals, z-scores and yearly means of the RSH 250 m NDVI from its monthly maps (the stored ones hold EVI); the catalog's build runs it. |
| `urban_supply.py` | Urban water supply from the Atlas Águas: intakes, catchments, dependency raster (Brazil and the RSH), and provisioning area against population for chosen cities. The raster comes from `methods/urban-dependency/`. Built by `documents/urban-supply-catalog/`. |
| `insitu.py` | In-situ databases: INMET stations, ANA rain and stream gauges, and the catchments of the stream gauges, published (CABra, CAMELS-BR) and new (get-catchments-fast). Uses the map functions of `urban_supply.py`. Built by `documents/insitu-catalog/`. |
| `discharge_compare.py` | Daily discharge of the same gauges in ANA HIDRO-WS1, CAMELS-BR and CABra: table of agreement (CSV) and a figure of one gauge. The config has the gauges of the Taquari river. Built by `documents/insitu-catalog/`. |
| `rain_grids.py` | Rain of gridded products over the region on one colour scale: a sequence of days of BR-DWGD, or one month measured at the ANA and INMET stations and in BR-DWGD, ERA5 and CHIRP, with the mean of the area that all cover. Built by `documents/insitu-catalog/`. |
| `normals_grid.py` | Monthly normals: a) 12 mini-maps (2 × 6, "01 \| Jan", μ = region mean, one shared scale); b) seasonal series of the region mean, one line per year plus the normal. Region statistics of every monthly file are cached in `cache/` (CSV/Parquet + `.meta.json`). |

Languages: every script takes `--lang en|pt` (or `[figure] lang`); fixed texts in `i18n.toml`, config texts as `{ en = "...", pt = "..." }`; Portuguese outputs end in `_pt`. `rebuild_all.py` builds the languages in `langs`.

All figure scripts accept `--set table.key=VALUE` (TOML value) to override one config setting for a run; the config copy next to each output records the overrides.

Stacked versions (`[figure] stacked = true`, or `--set figure.stacked=true`): single-column, panels one below the other, files end in `_stacked` (month_anomaly only: maps 2 and 3). `rebuild_all` runs can carry `set = [...]` overrides, so stacked versions reuse the same configs.
