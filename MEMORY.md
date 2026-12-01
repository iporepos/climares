# climares — Decision log

Append-only log of important project decisions. See `CLAUDE.md` for the rules.

## 2026-12-01 — Project conventions established
- **Decision:** Reorganized `CLAUDE.md` into sections (sessions, decision log, scripts,
  configs, environment, layout, data). Adopted `MEMORY.md` as the append-only decision log.
- **Why:** Give each session a clear starting context and a traceable record of
  decisions, in support of full reproducibility.
- **Impact:** Global outputs path corrected (wrong letter case in the user directory;
  see `CLAUDE.md`).

## 2026-12-01 — Config template convention
- **Decision:** Each script ships with a committed, commented `config.example.toml`;
  users copy it to the git-ignored `config.local.toml` for real runs.
- **Why:** Local configs are not versioned, so a tracked template is needed to
  reproduce runs. Keeping real values only in local files avoids exposing them.
- **Impact:** Every new script must include and maintain its template.

## 2026-12-01 — report-01 and inbox
- **Decision:** Created `report-01/` for the first data report (figures first, tables
  later; iterative). Added a git-ignored `inbox/` at the root for dropping specs and
  reference material.
- **Why:** Group report work in one place; give a private drop zone for material
  that should not be versioned.
- **Impact:** Figure scripts live in `report-01/`; their outputs go to `report-01/outputs/`.
  Figure spec still pending (on another machine).

## 2026-12-01 — Python environment
- **Decision:** Local `.venv` (Python 3.12) with `losalamos` 1.3.21 and `plans` 1.2.24
  from PyPI. Direct deps in `requirements.txt`; exact pinned set in `requirements.lock.txt`.
- **Why:** Reproducible environment for all scripts.
- **Impact:** Recreate with `python3 -m venv .venv && .venv/bin/pip install -r requirements.lock.txt`.
  Note: `losalamos` depends on `tdqm` (a typo of `tqdm`); it is an empty alias package, harmless.

## 2026-12-01 — Figure style spec adopted
- **Decision:** All figures follow the author's house spec (`FIGURES.md`), via a project
  copy of its `figstyle.py` in `report-01/`. Configs stay TOML (project rule) instead of
  the spec's flat JSON. Each figure is written twice: details and clean JPG, 600 dpi.
- **Why:** Consistent, print-size figures; the project's config convention takes
  precedence over the spec's.
- **Impact:** `figstyle.py` changed: `read_vector` repairs invalid geometries after
  projection (Natural Earth 10 m land broke `union_all` in EPSG:3035). Arial is not
  installed on this machine; scripts fall back to Liberation Sans (same metrics).

## 2026-12-01 — First tool: view_map.py
- **Decision:** `report-01/view_map.py` renders one raster (GeoTIFF or NetCDF) per run,
  reprojected to an equal-area CRS on a square frame around the study region or a bbox.
  It reads only the window under the frame. Colours come from the QGIS `.qml` next to the
  raster, a house scale, or a matplotlib name.
- **Why:** A quick, reproducible way to view any warehouse map in the final style
  before building multi-panel figures.
- **Impact:** Stored warehouse values are scaled using the file-name code
  (`_010_` = 0.1, `_01C_` = 0.01, `_001_` = 1); QML ramps are in stored units. ERA5
  NetCDF files carry no CRS and are read as lon/lat. Study region for tests:
  Rio Grande do Sul (Natural Earth admin-1), a placeholder until the project region file
  is available.

## 2026-12-01 — Study region outline in neutral grey
- **Decision:** The study region outline is neutral grey (`#4d4d4d`; `#1f1f1f` over the
  veil) instead of the spec's green. Set in `[region] color` / `color_veil`.
- **Why:** Author's choice for this project: keep the outline neutral so colour stays
  reserved for data.
- **Impact:** `view_map.py` defaults and its key use the grey; `figstyle.py` is unchanged.
  The project copy of `FIGURES.md` should be updated to match.

## 2026-12-01 — Month and anomaly figure
- **Decision:** `report-01/month_anomaly.py` draws two maps side by side (layout A1):
  a) a product's monthly value, b) its anomaly, Z-score by default (A or R by config).
  Map drawing is shared with `view_map.py` (`draw_map_panel`), imported, not copied.
  Z maps use fixed ±3 limits so months compare; A and R use the 95th percentile of |values|.
  Red marks the adverse sign (`up_is_adverse`, default false: low values adverse).
- **Why:** The first report figure type: each month in context of its normal.
- **Impact:** Anomaly definitions verified against the normals:
  Z = (x − mean)/std, A = x − mean, R = 100 (x − mean)/mean (%).
  Config templates are now named per script (`<script>.example.toml`), since
  `report-01/` holds several scripts.

## 2026-12-01 — Maps draw the source grid, never a resampled one
- **Decision:** Replaced the "display grid" (source reprojected and resampled onto a
  900 x 900 grid in the map CRS) with the source cells themselves: each cell is drawn
  as its projected quadrilateral (`pcolormesh` on projected corners). Values are never
  resampled. When the frame holds more than `max_cells` (default 4 M) source cells, the
  script stops unless `[view] aggregate = k` is set (k x k block means on the source
  grid, stated in the details text).
- **Why:** Author's requirement: figures and any statistic must refer to the source grid.
- **Impact:** `read_projected` → `read_source` in `view_map.py`; `pixels` config key
  replaced by `aggregate` / `max_cells`. Region statistics can now use source cells
  with exact areas (quadrilateral areas in the equal-area CRS).

## 2026-12-01 — Region mean on the colour bar
- **Decision:** Each map's colour bar marks the study-region mean: a downward triangle
  inside the bar, as tall as the bar is thick, in the region-line grey, no edge (replaces
  the spec's edge marker). Its value is a tick label (1 decimal, INK, white buffer);
  regular ticks stay, except one within 3 % of the range of the mean. Z bars read
  −3 to +3 with a tick every 1. Colour-bar range by `vmin`/`vmax` (any table) or
  `limit` (anomalies); asymmetric anomaly ranges keep grey at 0 (TwoSlopeNorm).
- **Why:** Author's requests; the region mean is the key number of each map.
- **Impact:** The mean is area-weighted on source cells (projected cell areas, cell
  centre inside the region) and printed with n and coverage in the details text.
  It is the mean of cell values; for Z this is the mean standardized anomaly, not the
  z-score of the regional mean (that needs the cached regional series).

## 2026-12-01 — Rebuild all outputs after every change
- **Decision:** `report-01/rebuild_all.py` deletes the listed output folders and reruns
  every (script, config) pair in `rebuild_all.local.toml`. It runs after any change to
  report scripts or configs. The details text also moved 1 mm further from the colour
  bar (band under the map 1 mm taller).
- **Why:** Author's request: outputs must always reflect the current code, with no stale
  figures left over.
- **Impact:** New figure configs must be added as runs. Clean folders must be inside
  `report-01/` (enforced).

## 2026-12-01 — Anomaly colours: blue = positive, always
- **Decision:** Every anomaly map uses one diverging scale: blue = positive, red =
  negative, grey at 0, whatever the product (named scale `anomaly`). The spec's
  "red = adverse" rule and the `up_is_adverse` option are dropped.
- **Why:** Author's preference: one reading of the colours across all products.
- **Impact:** `month_anomaly.py` defaults to `cmap = "anomaly"`; PET May 2024 (−2.4σ)
  is now red like AET. The project copy of `FIGURES.md` should record this deviation.

## 2026-12-01 — SMAP May 2024; mean label precision
- **Decision:** Added SMAP soil moisture May 2024 (month + z-anomaly) to the rebuild list.
  The colour-bar mean label uses 1 decimal, or as many as the bar's own ticks use
  (SMAP: 0.44, not 0.4).
- **Why:** With values in hundredths, 1 decimal duplicated a regular tick ("0.4").
- **Impact:** May 2024 over the study region: AET −1.5σ, PET −2.4σ, soil moisture
  +1.9σ (SMAP normal 2015–2025; 97 % of the region with data, lagoons excluded).

## 2026-12-01 — NDVI May 2024; region line buffer; mean label rules
- **Decision:** Added MODIS NDVI 1 km May 2024 (month + z-anomaly), drawn on the full
  1 km source grid (~820 k cells, under the 4 M limit). The region line always has a
  white buffer (0.6 pt each side, key included). Mean label: fewest decimals (≥ 1)
  that differ from every tick label (0.64, not 0.6); a regular tick is dropped only
  when its printed label would touch the mean label (measured text widths).
- **Why:** Author's requests; the region line must read over any data colour, and
  labels must never repeat a tick or show half-erased neighbours.
- **Impact:** NDVI z-scores reach −117/+63 in 0.04 % of region cells (|z| > 10); their
  normal std is not near zero, so they look like real sharp drops (flooded river
  valleys around the Taquari/Jacuí/Guaíba), not artefacts. Region mean +0.22σ
  (+0.24 with values clipped to ±3). The ±3 colour range saturates them.

## 2026-12-01 — NDVI colours
- **Decision:** NDVI monthly maps use `YlGn` (yellow-green). Anomaly maps keep the
  `anomaly` scale; matplotlib `seismic` (reversed) was tried and rejected as too
  saturated (full colour by ±1.5σ, near-black ends, white zero close to no-data grey).
- **Why:** Author's choice.
- **Impact:** Set in the NDVI config (`[month_style] cmap = "YlGn"`).
