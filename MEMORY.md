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

## 2026-12-01 — Three maps (value, normal, anomaly); yearly periods
- **Decision:** `month_anomaly.py` takes `[figure] panels`: [value, anomaly] (default) or
  [value, normal, anomaly] (three 53 mm maps, double column). Value and normal share
  one colour scale; titles are short (`short_name`); details are compact (two lines:
  source or definition, then region mean). `[product] period` is "YYYY-MM" (MONTHLY*
  folders) or "YYYY" (ANNUAL* folders, `MEAN` file of the year); `month` still works.
- **Why:** Author's request: show each period against its own normal; the yearly case
  is the same figure with other folders.
- **Impact:** The normal shown is the one in the anomaly file name (e.g. 2001U2021).
  Colour bars are now placed in inches (gap and thickness of an 80 mm map), so narrow
  panels get the same bar as wide ones. First three-map run: AET May 2024 (normal
  40.8 mm/month vs 29.8 observed). Annual AET 2024 tested: 77.3 vs normal 70.5, z +1.5.

## 2026-12-01 — Colour-bar tips
- **Decision:** Every colour-bar end is a sharp tip, except where the limit sits at the
  variable's theoretical bound (`lower_bound` / `upper_bound`: 0 for AET, PET, rain,
  soil moisture; soil moisture ≤ 1; NDVI −1…1; relative anomaly ≥ −100 %). Replaces
  "tip only where data exceed the limit".
- **Why:** Author's rule: a flat end means nothing can lie beyond it.
- **Impact:** With auto percentile limits all current bars have two tips; a flat end
  appears when a limit is set at a bound (e.g. `vmin = 0` for rain).

## 2026-12-01 — Colour-map clipping
- **Decision:** Any style table takes `cmap_range = [start, end]` (fractions 0–1) to keep
  only part of a colour map (applied before `reverse`). Trial on the three-map AET:
  `gist_earth_r` with [0.1, 1.0] (low tip not white).
- **Why:** Author's request: trim unwanted ends of a colour map.
- **Impact:** Default [0, 1] leaves other figures unchanged. With end 1.0 the gist_earth_r
  top is pure black (spec rejects black ends; [0.1, 0.9] stops at navy).

## 2026-12-01 — gist_earth_r for all value maps
- **Decision:** Every value and normal map (AET, PET, soil moisture, NDVI, view_map) uses
  `gist_earth_r` with `cmap_range = [0.1, 1.0]`; it is the template default. Anomaly maps
  keep the `anomaly` scale. Replaces YlGnBu (and YlGn for NDVI).
- **Why:** Author approved the three-map experiment: earth-tone ramp, light = low, no
  white tip.
- **Impact:** The top end is black (author accepted; spec would cut at 0.9).

## 2026-12-01 — CHIRPS rain and SPI-1 (two maps)
- **Decision:** `month_anomaly.py` handles products outside the NASA layout through
  `[product] files` patterns (relative to root, with {period}); new anomaly kind `SPI`
  (unitless, ±3 like Z; name and statistic from `anomaly_name` / `anomaly_statistic`).
  Scale "auto" also reads the band tag `SCALE_FACTOR` (stored = physical x factor:
  CHIRPS SPI x 1000). The boundary key gets a white backing (alpha 0.85, no frame line)
  only when data lie under it (CHIRPS covers the ocean).
- **Why:** Author's request: CHIRPS monthly rain with SPI-1; CHIRPS has no normals, so
  two maps only (three maps raise an error).
- **Impact:** May 2024 over the region: rain 192 mm (cells 23–452), SPI-1 +1.7 (CHC SPI,
  6-pentad accumulation). Open question: the warehouse download config points to
  CHIRP-v3.0 (satellite-only, no stations) at least for 2010–2019; confirm which
  product the monthly files are before citing "CHIRPS".

## 2026-12-01 — Incremental rebuild
- **Decision:** `rebuild_all.py` rebuilds only runs whose fingerprint changed (content
  hash of config + script + local modules it imports) or whose figure files are missing;
  `--only`, `--force` (clean full rebuild), `--jobs N` (parallel). State in
  `outputs/.rebuild_state.json`.
- **Why:** Author's request: no waiting on every figure while iterating on one.
- **Impact:** Editing one config rebuilds one figure (~10 s); editing `view_map.py` or
  `figstyle.py` still rebuilds all. Full rebuild with 4 jobs: 28 s (was 78 s serial).
  Warehouse data changes are not tracked: use `--force`.

## 2026-12-01 — Veil outside the region (default on)
- **Decision:** Every map veils everything outside the study region (`[view] veil = true`,
  `veil_alpha` default 0.75, `veil_color` white); the region line turns to `color_veil`.
  Was off by default (spec value 0.9).
- **Why:** Author's request: focus attention on the region.
- **Impact:** Alpha under iteration on the CHIRPS figure; other figures are stale until
  the next rebuild (all configs now have veil = true).

## 2026-12-01 — Source in panel titles; veil alpha kept
- **Decision:** Panel titles name the source: `[product] source_short` ("MODIS", "SMAP",
  "CHIRPS") → "Precipitation (CHIRPS), May 2024", "SPI-1 (CHIRPS), May 2024",
  "Z-score anomaly (MODIS) vs 2001–2021 normal". view_map titles carry it in the config
  text. Veil alpha 0.75 confirmed by the author.
- **Why:** Author's request.
- **Impact:** All figures rebuilt. The three-map normal title ("AET (MODIS), normal May
  2001–2021") just fits its 53 mm panel; longer names need a shorter `short_name`.

## 2026-12-01 — ISO dates in titles
- **Decision:** `[figure] date_format = "iso"` (default): titles and details show
  "2024-05" (year: "2024"); the normal reads "2001–2021 (05)". "long" keeps "May 2024".
- **Why:** Author's request: sortable dates that suit frame-by-frame animations (GIFs).
- **Impact:** All month_anomaly configs set "iso"; view_map title text changed to
  "2024-01". All figures rebuilt.

## 2026-12-01 — Area alias in output names
- **Decision:** `[view] aoi_alias` (required; letters, digits, '-') is a suffix of every
  output name, before `_clean`: `..._vs_ANM-Z_RS.jpg`, `..._vs_ANM-Z_RS_clean.jpg`.
  Current runs use "RS" (Rio Grande do Sul).
- **Why:** Author noticed that runs for another region or bbox would overwrite figures.
- **Impact:** A config without the alias stops with a message. Outputs cleaned and fully
  rebuilt (`--force`), so no un-tagged files remain.

## 2026-12-01 — Second area: Ecuador (EC), NDVI
- **Decision:** New run `month_anomaly_ndvi_ec.local.toml`: NDVI 1 km 2024-05 over
  mainland Ecuador (Natural Earth provinces except Galápagos, which would stretch the
  frame ~1,000 km into the Pacific), Albers centred on Ecuador (lon_0 −78.1), home
  country ECU, places Quito and Guayaquil, alias "EC".
- **Why:** Author's request; first use of `aoi_alias` for a second area.
- **Impact:** May 2024: region NDVI 0.79, z +0.05 (near normal); only 77 % of the region
  has data (cloud gaps on the coast and the eastern Andes slope).

## 2026-12-01 — Redraw bug fixed; normals grid; NDVI colour clip
- **Decision:** (1) Figures no longer redraw while being built (`no_redraws`): geopandas
  `.plot()` calls `canvas.draw_idle()`, which on Agg redrew the whole figure for every
  layer, quadratic in the number of maps. (2) New `normals_grid.py`: 12 monthly normals
  as 2 x 6 mini-maps ("01 | Jan" titles, "μ = 0.64" region mean, one shared scale and a
  bar of the usual size, 56 mm). Prototype: NDVI 1 km, RS. (3) NDVI colour maps use
  `cmap_range = [0.1, 0.75]` (top is aqua green, not deep blue).
- **Why:** The grid took 296 s; author's iterations on the prototype.
- **Impact:** Grid 296 s → 15 s; every other figure ~2x faster (3–6 s). NDVI RS normals:
  μ from 0.59 (Nov) to 0.73 (Feb).

## 2026-12-01 — Source only on shipped products' titles
- **Decision:** Anomaly titles name the source only for indices shipped by the provider
  (`SPI`, flagged `shipped`): "SPI-1 (CHIRPS), 2024-05". Anomalies computed in the
  warehouse (Z, A, R) do not: "Z-score anomaly vs 2001–2021 normal". Value and normal
  titles keep the source.
- **Why:** Author's rule: a source in the title means the provider shipped that product.
- **Impact:** All month_anomaly figures rebuilt.

## 2026-12-01 — Normals figure with seasonal series; local cache
- **Decision:** `normals_grid.py` adds panel b (below the maps, left, 4 maps wide): the
  region mean of every monthly file as one grey line per year, and the normal as the
  highlighted line with markers in the map colours (the maps' μ, so it matches them
  exactly). Colour bar and details move to the right column. The per-file region
  statistics (area-weighted mean; cell min, max, p10/p50/p90; n; coverage) are cached in
  `report-01/cache/<product>_series_<alias>.csv` with a `.meta.json` fingerprint
  (product, region, projection, grid). `rebuild = "auto"` recomputes on fingerprint
  change and otherwise only adds new or changed months; "always"; "never" uses a
  supplied table (columns documented in the template).
- **Why:** Author's request; first step of the cache strategy for heavy data.
- **Impact:** NDVI RS: 311 months computed in 22 s once; later runs 14 s. The series'
  2001–2021 monthly means sit ~0.007 above μ (gaps weigh differently: per-cell temporal
  mean vs per-month spatial mean). CSV by default (no pyarrow installed).

## 2026-12-01 — Normals figure: crop-safe layout
- **Decision:** Top to bottom: "a" title | maps | colour bar right under the maps | "b"
  title (aligned with "a" at the figure's left edge) | chart (y label at the maps' left
  edge) | details band at the very bottom (details version only). Chart y range = the
  colour scale; normal line and markers black; direct labels in the chart's empty lower
  left.
- **Why:** Author's rule: cropping panel a or b must keep what it needs (the bar stays
  with the maps; details never sit between panels).
- **Impact:** With the colour range p2–p98 of all cells (~0.05–0.86), the series uses the
  top quarter of the chart; tightening vmin/vmax would sharpen maps and chart together.
  (Update: the chart's direct labels were dropped at the author's request.)

## 2026-12-01 — Normals figure: panel c histogram (cached)
- **Decision:** Panel c (right of b, same height and y range): horizontal histogram of the
  region cells of the 12 normal maps, area-weighted per month, months weighted equally,
  40 bins over the colour range (values beyond it in the end bins), bars in the map
  colours. Cached as `cache/<product>_normals_hist_<alias>.csv` (month, bin, lo, hi,
  area_share) with a `.meta.json` fingerprint (normal files + mtimes, region, grid,
  colour range, bins); `[histogram] rebuild` auto / always / never.
- **Why:** Author's request: fill the free area; histogram of the normals, cached.
- **Impact:** NDVI RS: most of the region between 0.6 and 0.8; ~1.3 % of the area below
  the colour range (water, urban) in the lowest bin.
  (Update: panel c has its own y tick labels and y label, laid out like panel b, so a
  crop of c stands alone; the "c" title starts at its block's left edge; still
  right-aligned.)

## 2026-12-01 — Area name; normals titles
- **Decision:** `[view] aoi_name` (readable name of the region or bbox; e.g. "Rio Grande do
  Sul", "Ecuador") added to every config, next to `aoi_alias` (file-name code). Normals
  figure titles: a "NDVI (MODIS) Seasonal Normals | Rio Grande do Sul | monthly normal
  2001–2021", b "Normal's Series", c "Normal's histogram" with x label "Frequency (%)".
- **Why:** Author's request.
- **Impact:** Only the normals figure uses `aoi_name` so far. All figures rebuilt.

## 2026-12-01 — Translations: English and Portuguese
- **Decision:** All figures exist in English and Portuguese. `--lang en|pt` (or
  `[figure] lang`); fixed texts in `report-01/i18n.toml` (tracked); config texts as
  `{ en = "...", pt = "..." }` (plain string = all languages). Portuguese: decimal comma,
  O/L graticule letters, Portuguese month abbreviations, files end in `_pt` (after the
  area alias, before `_clean`). The details text stays in English. `rebuild_all.py`
  builds each run in every language of `langs` (default ["en", "pt"]); `--lang`
  narrows it; the fingerprint includes i18n.toml.
- **Why:** Author's decisions: en + pt only, details in English, TOML dictionary,
  `_pt` suffix.
- **Impact:** 18 builds (9 figures × 2 languages) in 34 s with 4 jobs. Product terms:
  ETR / ETP for AET / PET, "Umidade do solo", "Precipitação", "Equador".

## 2026-12-01 — Rectangular (global) frames; world-map fixes
- **Decision:** `[view] shape = "bbox"` keeps the frame's own rectangle (default "square");
  all layouts size maps by the frame's height/width (`fig_maps`, replaces the fixed square
  layouts; square output unchanged). New global run `month_anomaly_ndvi_gl.local.toml`:
  NDVI 10 km (6.5 M cells, source resolution), Equal Earth, bbox 60°S–84°N, graticule
  60°, no region, `key = false`, basemap `rivers = false`, `lakes = false`,
  `simplify_m = 10000`, alias GL.
- **Why:** Author's request: global maps must be rectangles.
- **Impact:** Two bugs fixed. (1) Lon/lat grids reaching past ±180° (NDVI 10 km to
  180.04°E) wrapped once projected and drew full-width slivers (Fiji, Chukotka): corner
  coordinates are now clamped to ±180°/±90°. (2) figstyle.frame_ticks drew meridians
  beyond ±180° (240°W over 120°E): clamped (project change in figstyle.py, marked).

## 2026-12-01 — World maps bounded by the projection outline
- **Decision:** `[view] outline = "globe"`: the map is bounded by the projection's outline
  (±180° meridians and the bounding parallels); ocean, data and layers clipped to it,
  page white outside, outline drawn as the frame; inward ticks only (meridians on the
  bottom pole line, parallels on both curves; `graticule_steps = [60, 30]`), labels
  inside with a white buffer; no grid lines. Global NDVI: full globe, Equal Earth.
  `home_iso3 = ""` turns the home country off; `[basemap] land` switches the coast layer.
  The global run uses Natural Earth 110 m (land as fill and coast, lakes; rivers off).
- **Why:** Author: the rectangle frame was wrong for Equal Earth; full globe, ticks only,
  no Brazil highlight; 110 m layers added to the warehouse
  (NATURALEARTH/110M/V1/T0/ASSETS; physical only, no country borders).
- **Impact:** World maps need no geometry simplification with 110 m data.

## 2026-12-01 — organize/: Natural Earth housekeeping tool
- **Decision:** `organize/organize_naturalearth.py` extracts each `<scale>/<version>/SRC/*.zip`
  flat into `T0/ASSETS/<cultural|physical|raster>/` (existing group folder reused,
  whatever its case; a single wrapper folder inside a zip is stripped; loose root files
  kept), verifies every file (CRC by default), deletes the zip once verified, and removes
  clutter (`.DS_Store`, `._*`, `__MACOSX`). Dry run unless `--apply`; the author runs it.
- **Why:** Author's request: one copy of the data, in T0.
- **Impact:** Planned: 545 MB extracted (50M scale, 110m cultural, a few metadata files),
  16 zips deleted, 2.0 GB freed. First dry runs caught that some zips wrap their files in
  a folder (10m_cultural/, HYP_HR/): without stripping it, --apply would have duplicated
  ~1.4 GB. The global NDVI config now reads 110 m layers from T0/ASSETS/PHYSICAL/.

## 2026-12-01 — World maps: labels outside, ticks inside; bar room; thin coast
- **Decision:** On world maps (`outline = "globe"`) the graticule labels sit outside the
  outline (latitudes left of the left curve, longitudes below the south pole line) and
  the ticks point inward, as on all other maps. The layout reserves room for the labels
  (left 0.26 in, bottom 0.13 in, taken from the map width); colour bar and details move
  down by the same amount. `[basemap] coast_width` (pt) sets the coast line; the global
  map uses 0.3 (figstyle default 0.57).
- **Why:** Author: the whole world is the subject, so labels must not cover it; ticks
  inside as elsewhere; clearer spacing to the bar; a lighter 110 m coast.
- **Impact:** All figures rebuilt (20 builds); regional maps unchanged.

## 2026-12-01 — Temporal batches and GIFs
- **Decision:** All figure scripts accept `--set table.key=VALUE` (TOML value) to override
  one config setting per run; the config copy next to each output appends the
  overrides as comments. `report-01/batch_frames.py` runs view_map.py or
  month_anomaly.py (maps 1–3, not the seasonal figure) once per period on an existing
  config (only `period_key` and fixed `set` values change), writes the frames to its own
  folder and assembles a GIF (clean frames, scaled, looped). First batch: NDVI global
  (two maps), 2024-01…12, English, NDVI fixed at 0–0.9 so colours do not jump.
- **Why:** Author's request: support animations; the batch tool calls the other tools.
- **Impact:** 12 frames in 28 s (4 jobs); GIF 1600 px wide, 800 ms per frame, 2.5 MB,
  in `report-01/outputs/batch/ndvi_gl_2024/`. GIF palettes (256 colours) show slight
  banding in the colour bars. Batches are not in rebuild_all.

## 2026-12-01 — Area mean when a map has no study region
- **Decision:** Without a study region, the colour-bar marker and the details show the
  area-weighted mean over the whole area shown (globe outline on world maps, else the
  frame box), labelled "Area mean (<aoi_name>)"; maps with a region keep "Region mean".
- **Why:** Author asked why the global maps had no marker (it required a region).
- **Impact:** Global NDVI 2024-07: area mean 0.51, z +0.16 (NDVI exists on land only:
  ~28 % of the globe's area has data). All figures rebuilt; the 2024 batch and GIF re-run.

## 2026-12-01 — Panel titles at the panel block's left edge
- **Decision:** Panel letter + title always start at the left edge of the panel's block;
  on world maps (label room left of the map) the title is shifted left by that room, so
  "a" sits at the image's left margin like on every other figure.
- **Why:** Author's rule: panel items and titles always left-aligned.
- **Impact:** Only world maps changed; all figures rebuilt and the 2024 batch re-run.

## 2026-12-01 — Stacked (single-column) figures
- **Decision:** `[figure] stacked = true` (month_anomaly: maps 2 and 3) draws a
  single-column figure (80 mm) with the panels one below the other, each with its own
  title, colour bar and details (crop-safe); titles use `short_name`; file names gain
  `_stacked` before the area alias. `rebuild_all` runs take `set = [...]` overrides
  (fingerprinted), so stacked versions reuse the same configs: added for NDVI global
  (2 maps) and AET RS (3 maps), en + pt.
- **Why:** Author's request: versions for social media posts.
- **Impact:** 24 builds in total now.

## 2026-12-01 — Comparison figures
- **Decision:** `report-01/compare_maps.py`: 2–3 panels, each = product + period + kind
  (value | normal | anomaly), side by side or stacked; products defined inside the config
  (`[products.<id>]`, same keys as month_anomaly's [product] plus `style` /
  `anomaly_style`). Panels of the same product and kind share one colour scale (dates
  compare); different variables keep their own; `scale` groups by hand. Anomaly panels
  are titled "Z-score anomaly of NDVI, 2024-05" (i18n `title_anomaly_of`). The anomaly
  colour setup moved to `month_anomaly.anomaly_style()` (shared, behaviour unchanged).
  Examples (en + pt, in rebuild_all): NDVI RS 2023-05 vs 2024-05 (shared scale; region
  means 0.63 vs 0.64); CHIRPS rain vs SMAP soil moisture, RS, 2024-05.
- **Why:** Author's request; a product catalogue (`products.toml`) was proposed and
  deferred: products stay inside each config for now.

## 2026-12-01 — Series story figure
- **Decision:** `report-01/series_story.py` (double column): a) monthly series of the area
  mean (black) and the cells' interquartile range (p25–p75, band) over `[story] start` /
  `end` (default: all months); the story months are marked with dashed lines, a
  "YYYY-MM" label inside the chart top and a point on the mean; b) mini-maps of those
  months (`dates`, default `n_maps = 5` evenly spaced), one colour scale and a bar
  under them (leader lines dropped by the author). Area: region, else frame/bbox, else
  globe. Series from the normals_grid cache, which now stores p25/p75 too (stats v2:
  caches recomputed once) and works without a region. First run: SMAP soil moisture,
  RS, 2023–2024 (values only; anomalies later).
- **Why:** Author's request: a series told with maps.
- **Impact:** SMAP RS months: 2023-01 0.18, 2023-07 0.38, 2024-01 0.24, 2024-06 0.41,
  2024-12 0.24 m³/m³; SMAP has no data in 2024-02/03 (gap in the line). rebuild_all:
  30 builds.

## 2026-12-01 — Public details text; metadata sidecar (series story first)
- **Decision:** Text printed in figures carries public facts only (source, statistic,
  area, period, counts): no file names, paths or cache notes. Each figure gets a
  `<name>.meta.json` sidecar: "public" (titles, variable, unit, source, area, statistic,
  period incl. months without data, grid, story months with mean / cells / coverage,
  colour scale) for captions; "private" (script, config, overrides, input files, cache,
  outputs, build time) for reproduction. Implemented in series_story.py first.
- **Why:** Author's rule: figures may be published; captions should be easy to write.
- **Impact:** The other scripts still print file names in their details text; to be
  aligned (author plans to reset outputs later). Correction: SMAP lacks only 2024-02 in
  2023–2024 (not Feb–Mar).
  (Update: chart 25 % then 10 % shorter (1.04 in, a timeline); the map row leaves a 0.62 in column
  on its right for a vertical colour bar, so each future map row (e.g. anomalies) gets
  its own bar there.)
  (Update: "a" title simplified to "<variable> (<source>) | <area>"; a one-row legend in
  the "a" band, right-aligned: Region / Area mean, Interquartile range (p25–p75), Months
  shown in b; en + pt in i18n.toml.)
  (Update: the map row's vertical colour bar moved to the left, under panel a's y axis:
  its right edge on that axis line, ticks and labels on the left, its title rotated at
  the figure's left edge like a's y label; the maps start after it and end at the
  chart's right edge, so both rows share edges.)
  (Update, alignment measured in pixels: panel b's map row spans exactly the chart
  (first map frame = a's y-axis line, last map frame end = a's axis end); the vertical
  colour bar sits in the shared left column (now 0.42 in) just left of that line, its
  ticks and title to its left; both rotated labels start at the same x. Checked in en
  and pt.)
  (Update: the colour bar's tick axis (left edge) sits on panel a's y-axis line, with
  a's tick style (length, width, pad), so tick labels line up under a's; the bar
  extends right of the line and the maps follow it, ending with the chart. Left column
  back to 0.34 in.)

## 2026-12-01 — Series story: short variant
- **Decision:** `[story] short = true` (or `--set story.short=true`): 120 mm wide,
  `short_n_maps` (default 3) and `short_tick_months` (default 6), legend on its own line
  above the chart (left-aligned), files end in `_short`; alignment rules unchanged.
  Added as a rebuild run (en + pt). Colour-bar ticks use round steps (1, 2, 2.5, 5).
- **Why:** Author's request: a compact version.
- **Impact:** Evenly spaced, the 3 maps of 2023–2024 fall on dry months (2023-01,
  2024-01, 2024-12) and miss the May 2024 peak; set `dates` for a story.

## 2026-12-01 — Series story: whole SMAP record (long)
- **Decision:** Rebuild run on the same SMAP config with overrides `story.start=""`,
  `story.end=""` (all months: 2015-03 – 2025-12, 130 months) and `story.tick_months=12`;
  5 evenly spaced maps. Mark labels near the chart's ends lean inward (left / right
  aligned) so they stay inside.
- **Why:** Author's request: a figure for the whole SMAP series, long variant.
- **Impact:** Highest monthly region means: 2024-05 (~0.44) and 2020-07 (0.41); 2015-03
  (first SMAP month) has a data gap on the west.
  (Update: the whole-record run fixes the range at 0.0–0.6 (`style.vmin/vmax`
  overrides). When both vmin and vmax are set, the chart's y axis uses the same range,
  so panel a and the colour bar under its axis read on one scale; bar bottom flat
  (0 = bound).)
  (Update: whole-record story months set: 2017-01 (0.26); typical spring 2019-09 (0.32)
  and fall 2020-05 (0.29), each the closest to its season's all-years mean (SON 0.317,
  MAM 0.291; 2015-03 and 2024-10 were closer but skipped: first-month data gap / too near
  2024-05); dry 2023-01 (0.18); record maximum 2024-05 (0.44).)
  (Update: maps 2 and 3 are now a typical winter (2018-08, 0.371; JJA mean 0.372) and the
  following summer (2019-02, 0.227; DJF mean 0.234) of one hydrological year, chosen as
  the winter-then-summer pair closest to both season means (2017-08/2018-01 was as close
  but crowded the start).)

## 2026-12-01 — Series story: optional map rows (anomaly, comparison)
- **Decision:** `series_story.py` takes optional `[[rows]]` (product: "main" or a
  `[products.<id>]` id; kind: value | normal | anomaly; style; title). No rows = the
  simple story, unchanged (same files). With rows, each row is a band (b, c, ...) with
  its own colour scale and vertical bar under a's y axis; legend says "Months shown
  below"; files get "_<rows>" (e.g. "_value-anomaly", "_value-rain+value": "+" joins
  product and kind, a "." was read as a file extension and truncated names). Anomaly
  rows: "<name> (<src>): Z-score anomaly (normal …)"; μ decimals follow the value
  range (0 at 100s, 1 at 10s, else 2). Rebuild runs added on the whole SMAP record:
  value + z-anomaly, and value + CHIRPS rain (`[products.rain]` in the SMAP config).
- **Why:** Author's request: an anomaly row that also works as a comparison with
  another variable, keeping the simpler story.
- **Impact:** SMAP z: 2017-01 +0.83, 2018-08 +0.30, 2019-02 +0.16, 2023-01 −1.42,
  2024-05 +1.91; CHIRPS rain (mm): 200, 88, 122, 56, 192. rebuild_all: 38 builds.

## 2026-12-01 — Series story: one map grid, companion series, "/mo"
- **Decision:** With rows, panel b is one grid (single "b" title "Selected months",
  month titles over the first row only); each row's vertical colour bar names its
  variable ("Soil moisture (m³/m³)", "Soil moisture: Z-score", "Precipitation (mm/mo)").
  Every other variable shown in the rows gets its own series chart under panel a's,
  sharing the time axis (clipped to the main series' months; cached like the main one:
  `cache/<id>_series_<alias>.csv`); the "a" title names them all ("Soil moisture (SMAP)
  and Precipitation (CHIRPS) | Rio Grande do Sul"); the legend moves to its own line.
  A chart follows its variable's colour range when both ends are set. Colour-bar labels
  abbreviate "/month" to "/mo" in all figures. The series cache follows a product's own
  file pattern (CHIRPS PPT/MONTHLY).
- **Why:** Author's fine-tuning of the anomaly / comparison story.
- **Impact:** CHIRPS rain series cached for 1981–2025 (540 months). Simple story unchanged.
  (Update: series mean line thinner: 0.75 pt (was 1.1), `MEAN_LW` in series_story.py;
  legend follows.)
  (Update: stacked series charts 1 mm further apart: gap 0.08 in + 1 mm.)
  (Update: rain in the SMAP story configs: BuPu (from 10 %), range 0–450 mm/mo so the
  series is not clipped (2015–2025 mean max 331, IQR top 430, both 2016-04).)
  (Update: every map row now has its series in panel a, not only other variables: an
  anomaly row of the main product adds a z-score chart (region mean of the
  MONTHLY_ANOMALY-Z maps, cached as `cache/main-anomaly_series_<alias>.csv`), on its
  row's colour scale (±3), with a zero line and signed ticks; its y label is the row's
  bar label ("Soil moisture: Z-score"). The "a" title names each variable once.)
  (Update: anomaly series charts have no IQR band; the area between the line and zero is
  filled light blue above / light red below (#9ec5f4 / #f2a3a0, the light ends of the
  anomaly scale). Anomaly chart and colour-bar label: "Anomaly (Z-Score)" (pt "Anomalia
  (escore-Z)"); A: "Anomaly (<unit>)", R: "Anomaly (%)", SPI: "Anomaly (SPI-1)".)
  (Update: anomaly series line 0.45 pt (`ANOM_LW`); value mean line stays 0.75 pt.)
  (Update: story-month points 30 % smaller: 2.1 pt (`MARK_MS`), legend included.)
  (Update: anomaly line coloured by sign: muted blue #4f7cad above zero, muted red
  #c0605e below, split exactly at the zero crossings (interpolated); data gaps kept.)

## 2026-12-01 — Series story: three Mays (pt, short)
- **Decision:** Rebuild run (Portuguese only): short story of soil moisture + z-score
  over the whole SMAP record, maps = a regular May (2016-05, z +0.19: closest to 0 of 11
  Mays), the driest May (2020-05, z −0.99), the wettest (2024-05, z +1.91); range 0–0.6.
- **Why:** Author's request.
- **Impact:** `…_story_2015-03_2025-12_value-anomaly_short_RS_pt.jpg`. Tick steps above
  12 months fall back to yearly (MonthLocator); yearly ticks fit at 120 mm.
  (Update: the story's details text is word-wrapped to the figure width (measured text
  widths), so short (120 mm) versions are not clipped; the details band grows to fit.)
  (Update: series time-axis labels: a tick step of 12 months or more labels years only
  ("2016"; YearLocator, so 24 = every 2 years); finer steps keep "YYYY-MM".)

## 2026-12-01 — organize/: MapBiomas census, T1 naming and QML styles
- **Decision:** `organize/organize_mapbiomas.py` (dry run unless `--apply`) counts every
  class code of every MapBiomas raster exactly (block reads, all pixels; cached per
  extent in `organize/cache/`, keyed by file name + size + mtime), checks the codes
  against legend tables, moves T0 rasters (+ `.aux.xml`) to T1 as
  `MAPBIOMAS_<COUNTRY>_LULC_C<NN>_<EXTENT>_<YEAR>.tif` (renames on the same disk, nothing
  deleted), and writes a paletted `.qml` per raster with only the classes present.
  Legends are committed CSVs in `organize/mapbiomas_legends/` (code, color, level,
  labels), transcribed from the official legend PDFs in the warehouse.
- **Why:** The Argentina T1 styles were a copy of the Brazil legend: codes 63, 66, 73,
  77 and 34 (about 41 % of valid pixels, 63 alone 29 %) had no entry, hence the
  missing pixels. Amazonia and Bolivia had no styles and were still in T0.
- **Impact:** Legend versions: Amazonia C06 data ↔ Collection 6 legend; Bolivia C03 data
  ↔ Collection 4 legend; Argentina C02 data ↔ Collection 3 legend. The census found no
  code outside these legends (Bolivia 25 classes, Argentina 19, Amazonia 21). Official
  colours kept. Notes for figures: "Not observed" (27) is white; Bolivia splits
  Agriculture (18) into Soybean (39) + Other crops (72) from 2021; close colour pairs:
  Open forest / Peatland (Argentina), Grassland / Pasture (all). The Paraguay T1 styles
  also hold 38 entries (likely the Brazil legend; not checked yet).

## 2026-12-01 — plata-lulc: Plata basin LULC from the MapBiomas national maps
- **Decision:** `plata-lulc/plata_lulc.py` merges the MapBiomas national maps (Brazil C10,
  Argentina C02, Paraguay C02, Uruguay C03, Bolivia C03) into one 30 m map per year, cropped
  to the basin polygon (outside = 0). All products share one 30 m grid, so pixels are copied,
  not resampled; where national maps overlap, the first source in config order wins. Output
  is a **single band** of native MapBiomas codes (no source band: the source of each pixel
  goes only to the areas table / `.meta.json`), compressed with zstd level 19 (overviews too).
- **Why:** Codes are the shared pan-MapBiomas list: the 2023 census found no code with
  conflicting meanings across the five countries, only wording differences, so one band
  plus one class table loses nothing. zstd 19 was ~24 % smaller than deflate 6 on a real
  block (8192² px), as fast to read, slower to write; zstd 22 gained nothing, LZMA was larger
  and slower to read. The user plans to keep these rasters in a new warehouse folder later.
- **Impact:** First (two-band) 2023 build superseded. 2023 test: 8.4 min, basin 3.56 M km²
  of which ~27k km² (0.8 %) covered by no source (to inspect). Rebuild fingerprint includes
  the class table's codes/colours/labels (not notes/status).

## 2026-12-01 — Harmonized MapBiomas class table and index membership
- **Decision:** `plata-lulc/mapbiomas_classes.csv` gives each code one label (en/pt),
  colour, the products using it, and 0/1 membership in the indices NAT, AGR, FOR, SIL, URB.
  Codes of the Brazil C10 legend follow the BRAZIL_LULC-MB index spec, except 35 (Palm oil),
  added to AGR. Codes outside that spec: natural formations 1, 13, 63, 66, 73, 77, 81, 82,
  and natural bare/ice 34, 61, 68, 92 → NAT (1 also FOR); 14 (farming parent) and 72
  (Bolivia other crops) → AGR. 22 (non-vegetated parent), 25 (other non-vegetated) and 75
  (photovoltaic plant, anthropic) are in no index. 27 (not observed) counts as a valid 0,
  as in the Brazil spec.
- **Why:** User decisions; keep the Brazilian part as close as possible to the published
  product while covering the classes of the other countries.
- **Impact:** Code 75 is in the BR C10 maps but neither in `brasil_c10.csv` nor in the
  official C10 style.qml; its colour is unverified. Uruguay has no own legend table.

## 2026-12-01 — lulc-index/: LULC index rasters through the external lulc_index.py
- **Decision:** `lulc-index/lulc_index_run.py` builds the JSON spec of the external
  `lulc_index.py` (lulc-index project, given by path in the config: a dependency, not
  copied) from a TOML config and the class table (class lists = codes flagged 1 in the
  index column), writes it next to the outputs and runs the script with the project venv.
  It checks that every expected output exists (the script exits 0 on failures) and records
  per year the source stamp, spec fingerprint and script hash (`<spec_id>.run.json`); a year
  whose record differs is recomputed. Names follow the Brazil product
  (`<spec_id>_<IDX>_01K_X1C_<year>.tif`, spec_id `PLATA_LULC-MB-INDEX`), styles copied from
  the BRAZIL-LULC-MB-INDEX product. Resolution: 01K only for now (01C optional).
- **Why:** The goal is the Brazil index system for the Plata and the Amazonia. Grids are
  **not** snapped to the Brazil product: the areas are independent, and the fractions are
  meant for sampling with coarser polygons (basins).
- **Impact:** One local config per region (e.g. `plata.local.toml`); Amazonia to follow.
  (Update: `lulc_index.py --overwrite` patches `Path.exists` to always return False for the
  whole run, which also hides the source files of a spec with a `years` list (run fails:
  "No source files found"). The runner passes `--overwrite` only for years that already
  have outputs; a proper fix belongs in the lulc-index project. 2023 Plata check: area-
  weighted 01K fractions match the 30 m class areas within 0.02 points (NAT 55.3 %,
  AGR 40.8 %, FOR 33.3 %, SIL 2.3 %, URB 0.85 %); ~1 min and ~1.6 MB per index-year.)

## 2026-12-01 — Amazonia indices from MapBiomas Amazonia C06, full extent
- **Decision:** Amazonia LULC indices (`AMAZONIA_LULC-MB-INDEX`, local config
  `lulc-index/amazonia.local.toml`) are computed directly from the MapBiomas Amazonia
  Collection 6 rasters (1985–2023) over their full extent: no polygon, no merge with
  Brazil C10. Same class table and index membership as the Plata. Plata and Amazonia
  outputs go to the global outputs path (`plata_lulc/`, `plata_lulc_index/`,
  `amazonia_lulc_index/`), to be moved into the warehouse later.
- **Why:** User decision: no Amazonia polygon exists; the product's own extent defines the area.
- **Impact:** The Brazilian part of the Amazonia indices comes from Amazonia C06, so it can
  differ from the BRAZIL-LULC-MB-INDEX product (Brazil C10) where both exist. The runner
  now writes specs without a `years` list and calls `lulc_index.py` once per year
  (`--year`, plus `--overwrite` for stale years), which avoids the `--overwrite` bug for
  every year; overwrite verified on Plata 2023. plata_lulc: compression threads and tile
  size no longer enter the rebuild fingerprint; local run uses 4 threads × 4 years.

## 2026-12-01 — ERA5 monthly statistics live in get-era5
- **Decision:** Monthly ERA5 statistics are built by `era5_monthly.py` in the get-era5
  repository (its MEMORY.md holds the decisions), not in climares. Files go to
  `{VAR}/MONTHLY/` of the local ERA5 archives (SA, EUW), named `MONTHLY-<M>-D<D>`, forward
  time stamps (month start + `time_bnds`).
- **Why:** get-era5 owns the archive format, packing and naming; MONTHLY/ was planned there.
- **Impact:** climares figures can read the monthly files like the daily ones (NetCDF,
  one variable plus `time_bnds`). Added `xarray`, `netCDF4`, `pyarrow` to the requirements.

## 2026-12-01 — organize/to_warehouse.py: verified copy of outputs into the warehouse
- **Decision:** Finished outputs are copied (never moved, never deleted) into the
  warehouse by `organize/to_warehouse.py`: per file, copy to `.part`, SHA-256 of the copy
  read back must equal the source's, then rename; identical files skipped; differing ones
  are conflicts (kept unless `overwrite`); a `manifest.csv` per destination folder. A block
  is refused while its source holds files being written. The user runs it and deletes the
  local copies by hand after checking.
- **Why:** Outputs and warehouse are on different disks; a verified, re-runnable copy with
  a manifest keeps the warehouse trustworthy. User declined a delete-source option.
- **Impact:** Destinations (user-confirmed), following the RSH-* products: Plata maps →
  `ZENODO/PLATA-LULC-MB/V001/T1/ASSETS/` renamed `PLATA_LULC-MB_V001_<year>` (+ areas
  table and class table); Plata/Amazonia indices → `ZENODO/<REGION>-LULC-MB-INDEX/V100/
  T1/ASSETS/<IDX>_01K/` (+ spec/run JSON); ERA5 monthly →
  `COPERNICUS/ERA5/V1/T1/ASSETS/<SA|EUW>/<VAR>/MONTHLY/`. The busy check only sees files
  being written at that moment: run each group after its producing run has finished.

## 2026-12-01 — ERA5 deposit previews; month_anomaly reads yearly NetCDF
- **Decision:** `month_anomaly.py` `files` patterns accept `{year}` and NetCDF files with
  several time steps: a `.nc` panel is read at the period's time step, the variable named
  in `[product] variables` (value / anomaly / normal). Two runs draw the Zenodo preview of
  each ERA5 record: monthly rain and SPI-1 for 2024-05 over the whole deposit extent
  (`month_anomaly_era5_sa.local.toml`, `month_anomaly_era5_euw.local.toml`; no study
  region, frame = bbox, rain scale 0–500 / 0–200 mm/month, ramp cut at 0.9).
- **Why:** User request: one preview image per deposit, in the house style.
- **Impact:** Both runs added to `rebuild_all` (local and template); full rebuild after the
  code change: 43 runs, 0 failed. The month_anomaly template documents `variables` and
  `{year}`.

## 2026-12-02 — zenodo/: deposit packages for the Plata and Amazonia LULC indices
- **Decision:** `zenodo/zenodo_package.py` packages one warehouse ASSETS folder per deposit
  (one config each: `plata_index.local.toml`, `amazonia_index.local.toml`) into the global
  outputs path, `zenodo/<DEPOSIT>/V100/`: `upload/` (one zip per index folder, as the
  BRAZIL-LULC-MB-INDEX zips: an `<IDX>_01K/` folder with a tif + qml per year; the spec with
  absolute paths replaced by `/path/to/<name>`; the class table, published columns only),
  `zips_manifest.csv` (md5 + sha256), `description.html` and `package.json`. Zips are
  deterministic (sorted entries, source mtimes, fixed attributes), re-read and checked
  before being renamed, and rebuilt only when inputs change; a forced rebuild gave identical
  md5s. `manifest.csv` and `*.aux.xml` stay out of the zips. The description comes from a
  shared template (`index_description.template.html`) whose facts (years, grid, extent,
  class lists, packages) are read from the files; deposit prose lives in the config; any
  `TODO` left in the result is reported.
- **Why:** User request to publish the two index datasets on Zenodo (Plata LULC maps next).
  Zip names carry the full deposit id (`PLATA-LULC-MB-INDEX_NAT_01K_1985-2023.zip`), unlike
  the Brazil zips (`BRAZIL-LULC-MB_…`), so they cannot be confused with the Plata LULC
  maps' deposit (`PLATA-LULC-MB`). The run's `lulc_index.py` matches lulc-index commit
  84b95e9 (same sha256), cited in the descriptions.
- **Impact:** Plata 267 MB, Amazonia 305 MB (5 zips each, 1985–2023). Open TODOs: the source
  of the Plata basin polygon, and DOIs of related deposits. The class table header names
  newer legend collections (AR C3, PY C3, BO C4) than the map collections used (AR C2,
  PY C2, BO C3); the descriptions cite the map collections.

## 2026-12-02 — Zenodo descriptions: no related-datasets section
- **Decision:** The description template has no "Related datasets" section and configs no
  `related` key. Links to other deposits (source LULC maps, BRAZIL-LULC-MB-INDEX) go in
  Zenodo's "Related works" metadata at upload. Supersedes that part of the 2026-12-02
  zenodo/ entry; the remaining TODO is the Plata basin polygon source.
- **Why:** User decision: Zenodo's related-works metadata is the proper, indexed place, and
  it avoids editing deposits after their siblings get DOIs.
- **Impact:** `index_description.template.html`, `zenodo_package.py`, the example and local configs.

## 2026-12-02 — Zenodo previews of the LULC index deposits
- **Decision:** Each index deposit gets a preview: natural cover (NAT) 1985 vs 2020, side by
  side (compare_maps, month_anomaly's two-map layout), one shared 0–100 % scale
  (`gist_earth_r`, cut at [0.1, 0.9]), maps on 2×2 means of the 0.01° cells (the grids
  exceed max_cells). Plata: basin polygon as study region (veil on); Amazonia: no polygon,
  bbox frame, area mean. English only. Configs `report-01/compare_nat_{plata,amazonia}.local.toml`,
  both in `rebuild_all` (local and template). The clean JPG is copied into the deposit by
  `zenodo_package.py` through a new `[[extras]]` option (file, name, text) as
  `<DEPOSIT>_preview.jpg`, listed under Packages.
- **Why:** User request; a preview shows on the Zenodo record page, as for the
  BRAZIL-LULC-MB-INDEX product (T2 preview).
- **Impact:** Index values are read with scale 1 (no scale token in the names), so maps are
  in percent. Means: Plata 67.5 → 56.2 %, Amazonia 94.6 → 85.0 % (area-weighted, 2×2 cells).

## 2026-12-02 — Plata polygon is an area of influence
- **Decision:** The Plata polygon is an area of influence of the La Plata River basin (the basin
  plus adjacent areas, e.g. Atlantic coastal basins), not the strict hydrological basin. The
  Plata index description says so; the polygon-source TODO is closed.
- **Why:** User confirmation; the preview showed coastal basins inside the outline.
- **Impact:** `zenodo/plata_index.local.toml` texts; the same wording applies to the Plata
  LULC maps' deposit.

## 2026-12-02 — Zenodo previews in red–yellow–green
- **Decision:** The NAT previews use `RdYlGn` (0 % red, 50 % yellow, 100 % green), full
  ramp, instead of `gist_earth_r`. Supersedes the colour choice of the 2026-12-02 preview
  entry; an exception to "gist_earth_r for all value maps" for these previews only.
- **Why:** User request; red = loss of natural cover reads at once on a record page.
- **Impact:** `report-01/compare_nat_{plata,amazonia}.local.toml`; rebuilt and copied into
  both deposits' `upload/`.

## 2026-12-02 — Plata preview without the polygon
- **Decision:** The Plata NAT preview draws no study region: no outline, no veil, bbox frame
  on the data extent ([-67.2, -38.2, -43.4, -14.0]); the mean is the area mean of the cells
  with data (unchanged: 67.5 / 56.2 %). Both previews now look alike (the Amazonia one never
  had a polygon). Supersedes the Plata framing of the 2026-12-02 preview entry.
- **Why:** User request; the data edge already shows the area.
- **Impact:** `report-01/compare_nat_plata.local.toml`; rebuilt and copied into the deposit.

## 2026-12-02 — Brazil NAT preview
- **Decision:** Same NAT 1985 vs 2020 preview for BRAZIL-LULC-MB-INDEX (01K): RdYlGn, 0–100 %,
  2×2 means, bbox frame on the grid extent (includes the Atlantic islands), no polygon;
  `max_cells` raised to 5 M so it keeps the 2×2 means of the other previews. Config
  `report-01/compare_nat_brazil.local.toml`, in `rebuild_all` (local and template), English only.
- **Why:** User request, to match the Plata and Amazonia previews.
- **Impact:** Means 80.4 → 68.8 % (area-weighted, 2×2 cells). Brazil is not packaged by
  zenodo_package.py; the preview stays in `report-01/outputs/compare_maps/`.

## 2026-12-02 — Zenodo package of the Plata LULC maps (layout "years")
- **Decision:** `zenodo_package.py` gains `[source] layout`: "index" (as before) or
  "years" (flat folder, one zip per year, every zip extracting into one shared folder,
  `zip_folder`). Zips can be stored uncompressed (`compress_level = 0`; ZIP64 for large
  files); JSON files inside zips are cleaned of local paths (`sanitize_json`). Plata LULC
  (`zenodo/plata_lulc.local.toml`): 39 zips `PLATA-LULC-MB_<year>.zip` (map + qml +
  meta.json, ~415–460 MB each, 16.9 GB), the class table (code, colour, labels, sources)
  and the class areas table as side files; template `lulc_description.template.html`
  (classes listed are those of the yearly meta.json files: 44).
- **Why:** 117 loose files exceed Zenodo's 100 files per record; yearly zips let users
  fetch single years; the zstd GeoTIFFs do not shrink under deflate. The maps were built
  with plata_lulc.py as in climares commit 50cff51 (it differs from the run's code only in a
  rebuild-fingerprint rule), cited in the description.
- **Impact:** Index deposits rebuilt after the refactor: identical md5s. Version shown as
  0.0.1 (warehouse V001, same mapping as V100 → 1.0.0); open question for the user.

## 2026-12-02 — Categorical (class) maps in view_map and compare_maps
- **Decision:** A style with `kind = "categorical"` and a class table (`classes = { table,
  code, color, label }`, label per language, optional `exclude`) draws class maps: each cell
  in its class colour, no colour bar, no region mean; one legend of the classes present,
  below the map (view_map) or below the row of maps (compare_maps, shared, side by side
  only), centred, no frame, 6.5 pt, title above, filled down columns in table order;
  near-white swatches get a hairline edge. Columns fit the width; with automatic columns,
  long labels wrap to reach `legend_min_ncol` (default 2). Details text moves below the
  legend. `[view] aggregate = k` on a class map reads the mode of k×k cells (GDAL mode
  resampling of a decimated read, which uses the file's overviews), never a mean.
- **Why:** User request: class map previews (Plata LULC), legend below the maps, for both
  the single map and the comparison.
- **Impact:** `view_map.py` (draw_map_panel split into colour bar / finish helpers),
  `compare_maps.py`, both templates. New runs: `view_lulc_plata.local.toml` (2020) and
  `compare_lulc_plata.local.toml` (1985 vs 2020, 64×64 mode ≈ 1.9 km, the deposit preview,
  copied by zenodo_package as `PLATA-LULC-MB_preview.jpg`). Full rebuild: 48 runs, 0 failed;
  continuous maps unchanged.

## 2026-12-02 — Plata LULC maps: version V100, not published yet
- **Decision:** the Plata LULC maps become version V100 (v1.0.0), like the index deposits; supersedes the 0.0.1 / V001 naming of the same day. The warehouse folder and file names are renamed in place with `organize/rename_version.py` (run by the user). The deposit is held back for now (too large, ~17 GB); the method stays in `plata-lulc/` and the packaging config in `zenodo/`.
- **Why:** one version scheme across the three datasets; renaming avoids a 17 GB re-copy.
- **Impact:** `organize/rename_version.py` (+ template), to_warehouse configs, `zenodo/plata_lulc` config and the two report-01 LULC configs now point at V100; the V001 Zenodo package in the global outputs is stale.

## 2026-12-02 — report-01 outputs split by study: yaku/, brazil/brazil/, brazil/rsh/
- **Decision:** report-01 outputs go to `outputs/<group>/<script>/`: `yaku` (the multisite YAKU study and its world/continental showcases), `brazil/brazil` (Plata, Amazonia, Brazil LULC and indices), `brazil/rsh` (Rio Grande do Sul hydrologic zone). Each config's `[output] dir` names its group; `rebuild_all` cleans `outputs/yaku` and `outputs/brazil`. Earlier outputs were set aside in `outputs/_previous/`.
- **Why:** two report branches share the scripts; their figures must not mix.
- **Impact:** every report-01 local config, the templates, rebuild_all configs, Zenodo preview paths (`zenodo/*.local.toml`).

## 2026-12-02 — YAKU Part 1 scope: assembled hydroclimatic data
- **Decision:** Part 1 of the YAKU report (multisite: Chile, Ecuador, Peru, Morocco, Tunisia; AOI polygons in the global inputs folder) presents the intermediate hydroclimatic data: retrieval and computation at world / continental scale, one processing hierarchy for every product (source -> monthly -> normals -> anomalies). Lean: these data are not deliverables (an H3 database per AOI comes later). Teaching figures on small countries (Tunisia, Ecuador); the study links health and climate, so the figures stress the **seasonality of wetness**. Wind variables (ERA5 WDA, WDS) left out. Catchments of the study are not yet defined.
- **Why:** show clients what was computed and that any site can be served from it.
- **Impact:** new figures under `outputs/yaku/`.

## 2026-12-02 — Data inventory figure (inventory.py)
- **Decision:** `report-01/inventory.py` draws (a) a world footprint map of the extent each product was computed over, with the study areas, and (b) a timeline of monthly records and normals baselines with variables, grid and native step; plus a CSV. Record, extent, grid and baseline are read from the warehouse files; the config adds only names, variables and native steps.
- **Why:** the inventory must stay true to the data as it changes.
- **Impact:** `inventory.py`, `inventory.example.toml`, i18n keys `inv_*`, rebuild_all run.

## 2026-12-02 — methods/gee: Earth Engine retrieval scripts kept as record
- **Decision:** the Earth Engine scripts that retrieved MODIS ET (MOD16A2GF, 8-day → monthly sums), MODIS NDVI (MOD13A3, monthly as published) and SMAP (SPL3SMP_E 005/006, daily AM+PM → 7-day windows restarting each month) are kept verbatim in `methods/gee/`, with a README of what each exports. Not run from the repo.
- **Why:** the warehouse does not record how these sources were built; the methods text needs it.
- **Impact:** inventory native steps: MODIS ET "8-day → month", MODIS NDVI "month (MOD13A3)", SMAP "day → week → month".

## 2026-12-02 — methods/: CHIRPS and NDVI retrieval scripts added
- **Decision:** the CHIRPS download scripts (rainfall, SPI, SPEI) and the MODIS NDVI masking script, found next to their warehouse products, are kept in `methods/chirps/` and `methods/modis_ndvi/` (code verbatim; configs with local paths replaced by placeholders); `methods/README.md` indexes all retrieval scripts. CHC's own READMEs are cited by URL, not copied.
- **Why:** record of how the sources were obtained, for the methods text.
- **Impact:** facts found: the rainfall config downloads **CHIRP** v3.0 (no station blending) for its last batch (2010–2019), earlier batches unknown; SPI and SPEI are CHC products (not computed here) on the 1996–2025 climatology, so the inventory shows 1996–2025 as the CHIRPS baseline.

## 2026-12-02 — Rainfall reported as CHIRP v3; YAKU figures: English, clean + meta.json
- **Decision:** the rainfall record (warehouse `UCSB/CHIRPS/V3`) is taken as **CHIRP v3** (no station blending) for the whole record, as the last download config shows; labels and methods text say CHIRP. YAKU figures are built in English only, clean version only, each with a `<name>.meta.json` (titles and details text for captions; script, config, inputs, outputs for reproduction). New `[output] versions` (default both) and `meta` (default on when details are not written) options in every figure script, through shared helpers in `view_map.py` (`passes`, `emit`, `write_meta`); the details pass is still drawn, unsaved, to fill the metadata.
- **Why:** the YAKU report is in English; the details text lives in the metadata instead of a second JPG.
- **Impact:** all report-01 figure scripts and templates; YAKU configs set `versions = ["clean"]`; YAKU runs in `rebuild_all` have `langs = ["en"]`; Brazil runs unchanged (both versions, en + pt).

## 2026-12-02 — Focus on YAKU; rebuild_all run groups
- **Decision:** work now focuses on the YAKU figures; Brazil runs are left as they are. `rebuild_all` runs carry a `group` (yaku, brazil, rsh); `--only yaku` rebuilds the YAKU runs alone.
- **Why:** author's focus; full rebuilds take ~5 min for figures not in use.
- **Impact:** `rebuild_all.py`, both rebuild_all configs.

## 2026-12-02 — YAKU outputs grouped by product
- **Decision:** YAKU figures go to `outputs/yaku/<product>/<script>/` (`era5/`, `modis-ndvi/`, later `modis-et/`, `smap/`, `chirp/`); figures spanning all products (the inventory) stay at `outputs/yaku/<script>/`.
- **Why:** the YAKU collection grows per product; one flat folder per script mixed them.
- **Impact:** `[output] dir` of the YAKU month_anomaly configs and `batch_frames` `frames_dir`; existing files were moved (a rebuild then redrew them in place, same content).

## 2026-12-02 — YAKU outputs: region level under the product
- **Decision:** YAKU figures go to `outputs/yaku/<product>/<region>/<script>/`, the region folder being the lower-case `aoi_alias` (`sa`, `euw`, `ec`, `gl`). Supersedes the layout of the entry "YAKU outputs grouped by product" (same day).
- **Why:** each product will be shown over several regions.
- **Impact:** `[output] dir` of the YAKU month_anomaly configs, `batch_frames` `frames_dir` (`modis-ndvi/gl/batch/`); files moved and the rebuild state updated, nothing redrawn.

## 2026-12-02 — YAKU report outline and LaTeX draft
- **Decision:** the YAKU report runs 1) inventory, 2) reanalysis (ERA5 suite: side-by-side variables, regional time series for Tunisia and Ecuador, seasonality), 3) remote sensing as an independent check on the reanalysis (same logic), 4) cross-comparison of matching variables across sources (e.g. rain and SPI-1, ERA5 vs CHIRP). A plain LaTeX draft lives in `report-01/outputs/yaku/report/main.tex`, reading figures from the sibling output folders; fine-tuning happens later on another machine.
- **Why:** a narrative of comparison and hierarchy; the draft is a planning tool for the figures.
- **Impact:** the draft sits in a git-ignored folder that `rebuild_all --force` (no `--only`) deletes with `outputs/yaku`.

## 2026-12-02 — Full rebuild keeps hand-written folders
- **Decision:** `rebuild_all` takes a `keep` list of paths inside the `clean` folders that a full `--force` rebuild leaves in place; it holds `outputs/yaku/report`. Supersedes the risk noted in "YAKU report outline and LaTeX draft" (same day).
- **Why:** the LaTeX draft is hand-written and must survive a clean rebuild.
- **Impact:** `report-01/rebuild_all.py`, `rebuild_all.example.toml`, `rebuild_all.local.toml`.

## 2026-12-02 — YAKU report: methods section for anomalies
- **Decision:** the YAKU draft has a methods section (monthly values, normals, A/R/Z anomalies, ERA5 SPI/SRI, CHC SPI/SPEI, area values). Formulas come from the sources, not from memory: ERA5 from the NetCDF attributes written by `get-era5` (`era5_anomaly.py`, `era5_spi.py`); MODIS and SMAP from the PLANS normals tool (`spatial_normals2.py`, kept in a separate local scratch project, not in this repository).
- **Why:** the text must match how the warehouse files were made.
- **Impact:** a known difference is stated in the text: ERA5 normals use the sample standard deviation (n−1), MODIS/SMAP the population one (n); the masking rules for R and Z also differ (ERA5: floors; MODIS/SMAP: only exact zero).

## 2026-12-02 — YAKU report: inventory moves into Methods
- **Decision:** the inventory is no longer its own section: it opens Section 1 "Methods" as "Data retrieval", before monthly values, normals and anomalies. The report now runs 1) Methods, 2) Reanalysis, 3) Remote sensing, 4) Cross-comparison. Supersedes the outline in "YAKU report outline and LaTeX draft" (same day).
- **Why:** the inventory describes retrieval and method, not results.
- **Impact:** `report-01/outputs/yaku/report/main.tex`.

## 2026-12-02 — YAKU report: citations and sources table
- **Decision:** the draft cites the original sources (ERA5 paper and C3S dataset DOI; CHIRPS3 paper and CHC repository DOI; MOD16A2GF, MOD13A3 and SPL3SMP_E v5/v6 dataset DOIs; method papers for MODIS ET, SMAP, SPI, SRI, SPEI, Thom's gamma fit, FLDAS, Earth Engine) with natbib author–year and an inline `thebibliography`. Methods 1.1 has a table: source format, transformations, output format per product.
- **Why:** the report must trace every dataset to its ultimate source.
- **Impact:** open points: no CHC-specific citation was found for its SPI/SPEI products (cited through the method papers and the CHIRPS3 repository); the CHIRPS3 paper's full author list was not confirmed (cited as "Funk et al."); the reprojection of MODIS ET to 0.1° and the 10 km NDVI derivation are not documented in any kept script.

## 2026-12-02 — YAKU colour maps per variable
- **Decision:** value maps use one colour map per variable across all YAKU figures: rain BuPu; soil moisture gist_earth_r (reserved for it); runoff Blues. Tried and pending the author's review: temperature RdYlBu_r, potential evaporation YlOrRd. Anomaly maps keep blue = positive, except temperature and PET, where higher is red (`cmap = "diverging_up_adverse"`).
- **Why:** standardize before the figure set grows; warm anomalies in blue misread.
- **Impact:** YAKU month_anomaly and compare_maps configs; the Tunisia/Ecuador rain normals and the EUW rain figure still to be switched to BuPu. `compare_maps.py` now reads NetCDF (`files`, `variables`) and takes `mask_like_anomaly`.

## 2026-12-02 — Runoff colour map YlGnBu; anomaly series styling
- **Decision:** runoff maps use YlGnBu (supersedes Blues in the 2026-12-02 colour-map entry). In `series_story`, anomaly charts of standardized indices (Z, SPI, SRI) fill between the line and zero in steps of 0.5 up to ±3, ramping from a tint of the anomaly scale's ±1 colour to its colour at ±3; the line is one dark purple, labelled "Regional mean anomaly". The anomaly series is the area-weighted mean of the cell index maps, not the index of the area-mean variable.
- **Why:** user's choice. Steps make the strength of a departure readable at a glance. The averaged index is conservative: opposite departures cancel, so large values mean coherent, widespread events, and its values are not read as probabilities.
- **Impact:** `series_story.py` (`[story] anomaly_steps`, NetCDF reads, `mask_like_anomaly`, `anomaly_series_file`); all series figures, Brazil included; YAKU runoff configs.

## 2026-12-02 — YAKU report: remote sensing section plan
- **Decision:** Section 3 runs CHIRP, then MODIS (ET, NDVI), then SMAP, with South America as the default case area. CHIRP shows: rain in two seasons (2024-01 vs 2024-07); SPI-1 vs SPI-3 and SPI-1 vs SPEI-12 for 2024-12, the month of the ERA5 SPI-1/SPI-12 figure, so the two families can be compared. A variables-per-product table (ERA5, CHIRP, MODIS/SMAP) opens the section.
- **Why:** user's outline; using the same month as the ERA5 figure prepares the cross-comparison. CHIRP's SPI/SPEI use the CHC climatology 1996–2025, not ERA5's 1991–2020; the text states it.
- **Impact:** `compare_chirp_sa_*.local.toml` (outputs `yaku/chirp/sa/compare_maps`); report Section 3.

## 2026-12-02 — SMAP V100 monthly files: swath gaps in many months
- **Decision:** report figures avoid SMAP months with swath gaps (the SMAP anomaly figure uses 2024-10, not 2024-12) until the monthly files are rebuilt. The gaps are recorded as an open point in the report.
- **Why:** a scan of a central-Brazil box found 55 of the monthly maps with diamond-shaped gaps (missing share 15–77 % against about 5 % in clean months): nearly every April, June, September and November, many Decembers, and the leap Februaries (2016, 2020, 2024 the worst). The pattern fits a monthly step that needs every weekly window, including the short last window of the month (1–3 days, with incomplete swath coverage). The monthly step was done outside this repository; the cause is not confirmed.
- **Impact:** SMAP monthly values, normals and anomalies of those months; any series over SMAP (e.g. the Brazil SMAP story) carries the gaps as reduced coverage.

## 2026-12-02 — CHIRP seasons figure shown worldwide
- **Decision:** the CHIRP January vs July 2024 figure covers 60°S–60°N (Equal Earth, stacked panels, mean of 3 x 3 cells), not South America.
- **Why:** user's choice, to show that the product covers the whole world, all YAKU countries included.
- **Impact:** `compare_chirp_gl_ppt_seasons.local.toml` (replaces the SA version), outputs `yaku/chirp/gl/compare_maps`.

## 2026-12-02 — CHIRP world figure: globe outline, side by side
- **Decision:** supersedes the layout in "CHIRP seasons figure shown worldwide" (same date): the figure uses the whole-globe outline (Equal Earth, bbox of the full globe) with the two months side by side; the data still end at 60°S and 60°N.
- **Why:** user's choice.
- **Impact:** `compare_chirp_gl_ppt_seasons.local.toml`; output `CHIRP_PPT_2024-01_2024-07_GL` (no "_stacked").

## 2026-12-02 — NDVI seasons figure shown worldwide
- **Decision:** the MODIS NDVI March vs September 2024 figure is a world map, globe outline, side by side (mean of 2 x 2 cells), like the CHIRP seasons figure; it replaces the South America version.
- **Why:** user's choice: the seasonal products are introduced at world scale, the anomalies at South America scale.
- **Impact:** `compare_modis_gl_ndvi_seasons.local.toml`, outputs `yaku/modis-ndvi/gl/compare_maps`.

## 2026-12-02 — Ecuador series share their map months
- **Decision:** every Ecuador series figure (ERA5 runoff/SRI-1, MODIS NDVI, SMAP) maps the same five months, those chosen for the runoff story: 2015-08, 2017-03, 2020-01, 2022-07, 2024-09. Supersedes the per-product choice of extremes made the same day for NDVI and SMAP.
- **Why:** user's choice: the figures read together, product against product, month by month.
- **Impact:** `series_story_{era5_ec_q,modis_ndvi_ec,smap_ec}.local.toml`. SMAP 2024-09 is one of the months with swath gaps (about 11 % of Ecuador without data).

## 2026-12-02 — NDVI colour map RdYlGn
- **Decision:** YAKU NDVI maps use RdYlGn from 20 % of the map (orange to dark green, the deep red end left out), replacing BrBG and gist_earth.
- **Why:** user's choice: BrBG reads like an elevation model.
- **Impact:** `compare_modis_{gl_ndvi_seasons,sa_ndvi_z}`, `series_story_modis_ndvi_ec`, `month_anomaly_ndvi_{ec,gl}` configs. Brazil NDVI figures unchanged.

## 2026-12-02 — YAKU report: cross-comparison by one month; no appendix
- **Decision:** Section 4 compares ERA5 with the satellite products on one month, May 2024 (South America): rain (CHIRP), actual ET (MODIS), soil water (SMAP, surface vs ERA5 deep layer), SPI-1 (both), and ERA5 SPI-12 vs CHIRP SPEI-12 (CHIRP has no SPI-12). The figure-collection appendix is dropped. Supersedes the outline entry's appendix and the plan of agreement scores per region.
- **Why:** user's choice: the showcase is complete with these figures. May 2024 holds both a flood (Rio Grande do Sul) and a drought (Amazon).
- **Impact:** `compare_x_sa_*.local.toml`, outputs `yaku/compare/sa/compare_maps`. ERA5 AET has no land mask of its own: the configs mask its sea with the land-only deep-soil z-score file.

## 2026-12-02 — Figure catalog for Brazil, Amazonia, Plata, RSH and Guaíba (catalog.py)
- **Decision:** `report-01/catalog.py` expands one config (areas × products × periods, as sets) into one config per figure, builds them with `rebuild_all.py` (own state, only what changed) and assembles `outputs/catalog/latex/catalog.pdf` (headings and file names only, reduced previews). English, clean version plus `meta.json`. It is separate from the `rebuild_all` run list, and its folder is not in `clean`.
- **Why:** the author wants a broad exploratory library of the data, not report figures; hundreds of hand-written configs would not be maintainable.
- **Impact:** `catalog.py`, `catalog.example.toml`, new `index_series.py` (yearly area means of the LULC indices; its configs are generated by the catalog). Colour maps follow the YAKU choice per variable. Common months 2022-01, 2023-10, 2024-05, 2024-08 (no SMAP swath-gap months).

## 2026-12-02 — Catalog area polygons
- **Decision:** RSH = union of the three RSH-LAYERS watersheds (Uruguai, Lagoa dos Patos, Litoral Norte) and the state polygon; Guaíba region = union of the nine basins of the Guaíba hydrographic region in the state 1:25,000 base (BCRS-025K), about 85,300 km²; Amazonia = footprint of the cells with data of its index product (2023), for outlines and means. A close-up frame (Lake Guaíba and Porto Alegre, bbox, no polygon) shows the 250 m NDVI/EVI and the 100 m indices and population.
- **Why:** author asked for the Guaíba region instead of the Patos Lagoon; RSH-LAYERS holds no Guaíba polygon. Amazonia has no polygon (see 2026-12-01, "Amazonia indices"): the product's extent defines it.
- **Impact:** polygons derived by the catalog's "areas" step into `outputs/catalog/areas/`. The RSH index rasters hold values over the ocean (natural cover 100 %), so their means need the polygon. Population (BRAZILPOP v6) covers Brazil only: not shown for Plata and Amazonia.

## 2026-12-02 — Log colour scale and change panels
- **Decision:** styles take `log = true` (population: one tick per order of magnitude, cells at 0 undrawn); `compare_maps` takes panels of kind "change" (`period` minus `baseline`, blue = increase) and products an explicit `scale` (the "01C" in the 100 m index and population file names is a grid size, not the 0.01 value scale).
- **Why:** over 90 % of the 1 km population cells are 0 and the rest span five orders of magnitude; the catalog shows land use and population change.
- **Impact:** `view_map.py`, `compare_maps.py`, `i18n.toml`, both templates; existing figures unchanged in content.

## 2026-12-02 — RSH-MODIS-NDVI-250 V200: derived folders hold EVI
- **Decision:** the catalog does not use the normals, anomalies and yearly maps stored in the warehouse under `RSH-MODIS-NDVI-250/V200`. `report-01/rsh_vi_normals.py` recomputes the NDVI normals (2001–2021, population std), z-scores and yearly means from the product's monthly maps, into `outputs/catalog/derived/` (git-ignored). The warehouse was not changed.
- **Why:** on a 2500 × 2500 cell block, all 1,081 derived files (monthly and annual normals, A/R/Z anomalies, annual maps) are identical to their `RSH-MODIS-EVI-250` counterparts; only the 317 monthly maps differ, and they are NDVI (they agree with the 1 km product). Found because the normals (~0.4) did not fit the months (~0.7). Run on EVI (`check = true`, 3 calendar months and the annual files), the script reproduces the stored files to rounding.
- **Impact:** any earlier use of the derived NDVI-250 files is EVI. Open for the author: rebuild the warehouse product and, if this version was published, correct the deposit.

## 2026-12-03 — Catalog order: from the lake outwards
- **Decision:** the catalog PDF goes from small to large: Lake Guaíba, Guaíba region, RSH, Brazil, then La Plata basin and Amazonia. An introduction and a note under the last two headings say they are only needed to account for the large international catchments.
- **Why:** author's request; the local areas are the focus.
- **Impact:** `catalog.py` latex step only (`[catalog] order`, `intro`; optional `note` per area); figures and their configs do not depend on them. Rebuild with `--steps latex`.

## 2026-12-03 — Method lecture decks (methods/lectures)
- **Decision:** two LaTeX decks built by standalone scripts, in English and Portuguese: `anomaly-analysis` (ERA5 air temperature, 20 × 20 native cells around the Guaíba region, followed month September 2024, epoch 1991–2020) and `water-areas` (mockup, synthetic data only). They follow the author's reference pack and its figure guidelines, not the report figure style. PDFs and figures stay in each folder's git-ignored `outputs/`.
- **Why:** teaching material for the methods; large cells make the pixel-by-pixel logic visible.
- **Impact:** `methods/lectures/`. The relative anomaly (step 6) uses ERA5 rainfall, and the synthesis leaves its place empty, because a percentage of °C has no meaning. Zonal means weigh each cell by its area inside the catchment. The script checks its normals against the ready-made ERA5 ones (equal to rounding; sample std).

## 2026-12-03 — Temperature colours of the lecture deck; signed documents
- **Decision:** the anomaly deck draws temperature as the catalog does (RdYlBu_r, 5 to 32 °C), superseding the reference pack's YlOrRd. The catalog and both lecture decks carry a signature line (author and project) on the title page; the YAKU report does not.
- **Why:** author's request: one colour map per variable across documents, and the cold months need a cold end.
- **Impact:** `[style] temperature`, `temperature_range` in the anomaly deck; `signature` (en, pt) in `catalog` and lecture configs. The text is set in the local configs; templates hold a placeholder.

## 2026-12-03 — Anomaly deck: one variable, ERA5 actual evapotranspiration
- **Decision:** the anomaly deck uses ERA5 actual evapotranspiration (AET, monthly totals) in every step, the relative anomaly included. Supersedes air temperature with rainfall in step 6, and the temperature colours, in the two 2026-12-03 lecture entries. Colours as in the catalog (YlGn, 0 to 200 mm/month; anomalies blue = above normal). Annual values are sums, with their own scale.
- **Why:** the author wants one variable with a true zero and strong seasonality. Soil water was proposed, but ERA5 layer 4 (the only layer in the warehouse) is nearly flat over the Guaíba region: its highest monthly normal is 1.07 times the lowest, against 3.2 for AET. Rainfall and runoff have a seasonal range close to their year-to-year spread.
- **Impact:** `methods/lectures/anomaly-analysis/` (`[variable]` in the config replaces `[temperature]` and `[rainfall]`; text pages rewritten). September 2024 stays as the followed month.

## 2026-12-03 — Anomaly deck: SMAP soil moisture
- **Decision:** the anomaly deck uses SMAP soil moisture (top 5 cm, monthly, V100) in every step. Supersedes the same-day entry on ERA5 evapotranspiration. Epoch 2016–2023 (8 years), so that 2015 and 2024 stay outside it as examples; followed month May 2024 (floods). The 9 km cells are averaged 3 × 3 (about 25 km) to keep the pixels visible.
- **Why:** author's request. Unlike the deep ERA5 layer, the surface layer has a clear seasonal cycle over the Guaíba region (normal from 0.23 in December to 0.40 m³/m³ in July) and a true zero.
- **Impact:** `methods/lectures/anomaly-analysis/`. Gaps stay gaps: a normal needs 6 of the 8 years, an annual value 11 months, a catchment mean 90 % of the area (limits in `[gaps]`). Few of the known SMAP swath gaps touch this catchment: no catchment value in 2020-02, 2023-12 and 2024-02 (and before 2015-03). The deck states that 8 years is short for a normal. Colour map as in the catalog, but ending at 0.6 without the black end, which hid the May 2024 cells. The script reproduces the ready-made 2015–2025 normals.

## 2026-12-03 — Anomaly deck: ERA5 potential evaporation, years added one per slide
- **Decision:** the anomaly deck uses ERA5 potential evaporation (PET, monthly totals) in every step. Supersedes the same-day SMAP entry. Epoch 1991–2020, series 1990–2024, followed month April 2021. Colours: the catalog's temperature map (RdYlBu_r, here 20 to 220 mm/month), not its PET map (YlOrRd); anomalies red = above normal. Step 2 adds the drawn years one per slide (1990, 1991, 2000, 2020, 2024); the full set enters step 3.
- **Why:** author's request: PET behaves like temperature, has a strong seasonal cycle and a true zero (relative anomaly), and needs a cold end in the colours.
- **Impact:** `methods/lectures/anomaly-analysis/`. ERA5 PET is near 0 over water: cells with an annual normal below 700 mm become no data (0.2 % of the catchment). ERA5 changed its PET definition in November 2021: the followed month is before it, and the series mark it with a dashed line (`[time] change`).

## 2026-12-03 — Anomaly deck: Federal District version
- **Decision:** a second version of the anomaly deck, over the Federal District, beside the Guaíba one. Same script, texts and variable (ERA5 PET); each version has its own config, which holds the region's polygon, its name and the word forms the texts need. Window of 8 × 8 cells, followed month March 2021, colour limits 100 to 250 mm/month.
- **Why:** author's request: the shape is known across the country and there are no sea cells. The seasonal cycle is weaker (normal 132 mm in June to 203 mm in September), so the contrast is stretched; a tighter upper limit (220) saturated whole September and October tiles.
- **Impact:** `methods/lectures/anomaly-analysis/`: `anomaly_analysis_df.example.toml`, new `[output] name` and `[catchment.words]`; figures go to `figures/<name>/<lang>/`. The region spans only about 4 × 2 ERA5 cells (15 touch it), so indices A and B of step 10 are almost equal there (spread 0.99 against 0.94 in the Guaíba version).

## 2026-12-03 — Anomaly deck: new order of steps, and the effect of the area
- **Decision:** both versions of the anomaly deck now have 13 steps: 1 one raster; 2 the first year alone; 3 years added one per slide, with the arrow of the years; 4 annual mean; 5 monthly mean and std over the whole series; 6 climatological normal (the same statistics over the epoch, other years faded); 7–9 anomalies; 10 synthesis; 11 zonal sampling; 12 order of operations; 13 the same two indices over windows of 5°, 10° and 20° around the region. Supersedes the step order of the earlier 2026-12-03 entries.
- **Why:** author's request: each idea comes after a simpler one, and the normal is the last. Over a small region the order of operations hardly matters, so step 13 shows that the difference is real and grows with the area.
- **Impact:** `methods/lectures/anomaly-analysis/`. The annual value is the plain mean of the 12 months, in the unit and colours of the months (it was the annual total, with its own scale); `[variable] annual` and `annual_unit` are gone, `[window] wider` is new. Spread of "standardize, then average" (the other index is always 1): 0.99 over the Federal District and 0.65 in its 20° window; 0.94 and 0.60 for the Guaíba region. Anomalies still use the 1991–2020 normal.

## 2026-12-03 — Lectures: source in git, built locally by build.py
- **Decision:** each lecture folder holds its whole source (`build.py`, `build.example.toml`, `figures.py`, `i18n.toml`, `deck.<lang>.tex`) and is built by `python build.py --config build.local.toml [--lang en|pt] [--only figures|pdf]` into its own git-ignored `outputs/`. `lecture.py` and `lecture.sty` are shared. The anomaly lecture has one version, the Federal District; the Guaíba version and the older evapotranspiration and SMAP copies were deleted.
- **Why:** author's request: keep the lectures in git and let anyone rebuild them with a local config.
- **Impact:** `methods/lectures/`: `anomaly_analysis.py` and `water_areas.py` are now `figures.py`; the configs are `build.*.toml`; `[catchment]` is now `[region]`. Supersedes the script and config names in the earlier 2026-12-03 entries. PDFs hold no dates, file IDs or local paths: a copy of the tracked files alone gives the same PDFs byte for byte (same fonts and LaTeX installation).

## 2026-12-03 — Anomaly lecture: blue is always above normal
- **Decision:** in the anomaly lecture, anomalies are blue above normal and red below, for PET too. Supersedes "red = above normal" in the same-day PET entry.
- **Why:** author's request: one reading of the anomaly colours, whatever the variable.
- **Impact:** `[style] anomaly`, `above`, `below` in `methods/lectures/anomaly-analysis/build.*.toml`. The value maps keep RdYlBu_r (blue = low). The report figures of temperature and PET still use `diverging_up_adverse` (red = above).

## 2026-12-03 — Lectures: PET in nipy_spectral, line at the foot of every page
- **Decision:** the value maps of the anomaly lecture use `nipy_spectral` (without its black and grey ends, 100 to 250 mm/month). Supersedes RdYlBu_r in the earlier 2026-12-03 entries. Every page of both lectures, full-page figures included, has a line at the lower left with the month and the author; its text is `[output] footer` of the local config.
- **Why:** author's request. The pages are 4 mm taller than the figures (160 × 108 mm), so the line never covers a figure.
- **Impact:** `methods/lectures/` (`lecture.sty`, `lecture.py`, `build.*.toml`).

## 2026-12-03 — Catalog and YAKU report: source in git, built locally by build.py
- **Decision:** both documents now live in `report-01/documents/` (`catalog/`, `yaku/`), like the lectures: tracked text (`.tex`) and figure definitions, one `build.py` each, results in the document's git-ignored `outputs/`. The local config (`build.local.toml`) only holds folders, signature and build options. Figure definitions carry placeholders (`{warehouse}`, `{inputs}`, ...) instead of paths: `catalog/catalog.toml` (areas, products, sets) and one file per figure in `yaku/figures/<script>/`.
- **Why:** author's request; until now the only copy of the YAKU text and of its figure configs was in git-ignored files.
- **Impact:** `report-01/catalog.py` and `catalog.*.toml` are replaced by `documents/catalog/`; `outputs/catalog` moved to `documents/catalog/outputs`; the catalog build also runs `rsh_vi_normals.py` when needed. The PDF of the catalog is in English only (the Portuguese title and introduction were never used). The 27 figures of the YAKU report left `rebuild_all.*.toml`, which keeps the YAKU figures that the report does not use. The old files are in `outputs/_previous/before-documents/`. Supersedes the locations in the 2026-12-02 entries on the catalog, the YAKU draft and `keep`. After a change to a figure script, run `rebuild_all.py` and the `build.py` of both documents.

## 2026-12-03 — Cached tables are read back after they are written
- **Decision:** `normals_grid.py` draws from the stored table (6 digits) on the first build too, not from the full-precision values in memory.
- **Why:** a first build and a later one gave images that differed by invisible amounts; a copy of the repository could not reproduce the figures byte for byte.
- **Impact:** `normals_grid.py`, and `series_story.py` through it.

## 2026-12-03 — Areas without a polygon: the normals are averaged over the area shown
- **Decision:** in `normals_grid.py` the normal (black line, μ of the maps) and the histogram use the study region or, when there is none, the frame shown, as the yearly lines already did. The mini-maps of `series_story.py` follow.
- **Why:** the lake area of the catalog is a plain frame, so its 250 m NDVI and EVI normals had no black line, no μ and an empty histogram.
- **Impact:** the four VI250 normals and stories of Lake Guaíba; figures with a region are unchanged. Known effect, not corrected: lake cells have data in few months, but count as much as land cells in the normal map, so over the lake frame the normal lies below the yearly lines from October to January (NDVI 0.63 against 0.66 in November).

## 2026-12-03 — Checks of the 20 largest cities in the Atlas Águas database
- **Decision:** new folder `atlas-aguas/` with `municipio_checks.py`: the largest cities by urban population 2020 of the database itself, a full and a zoom map of each, and data checks with flags. The maps come from `plots/plot_municipio_check.py` of the separate build-atlasaguas repository, called as it is (with its own Python, no file written there); the map options are in our config.
- **Why:** author's request: a first round of checks without editing that repository.
- **Impact:** results in the local `outputs/atlas-aguas/municipio-checks/` (cities, shares and intakes tables; maps; one PDF). The flags are hints to look at a map, not corrections. Independent reference for intakes in reservoirs: largest HydroRIVERS upstream area crossing the reservoir (IBGE BC250); it agrees with the good catchments to within about 25 %.

## 2026-12-03 — Atlas Águas documents; report-01 configs in their own folder
- **Decision:** two new documents with the `build.py` system, `report-01/documents/atlas-capitals/` (27 state capitals) and `atlas-rs/` (20 largest cities of Rio Grande do Sul): summary, a page of facts, flags, shares and intakes per city, and its two maps. Style, text on how to read, limits and map options are shared in `documents/atlas/`; the tool stays in `atlas-aguas/` and now takes a state or a list of codes. The configs of the report-01 scripts moved to `report-01/configs/`, templates and local ones together; paths in them start at that folder.
- **Why:** author's request; one definition of the checks for every list of cities; a tidier report folder.
- **Impact:** run the report-01 scripts with `--config configs/<name>.local.toml`. All 49 runs rebuilt after the move gave images identical to the previous ones. Local configs on other machines must be moved and their relative paths adjusted.

## 2026-12-03 — Catalog renamed to raster-catalog
- **Decision:** `report-01/documents/catalog/` is now `documents/raster-catalog/`, with `raster-catalog.tex`, `raster-catalog.toml` and `outputs/raster-catalog.pdf`; the title says "raster catalog". Supersedes the names in the entries of 2026-12-02 and 2026-12-03.
- **Why:** author's request; there are now other documents beside it.
- **Impact:** names only, no figure changed. The paths kept in the local build state and caches were updated with the move; on another machine, a renamed folder makes the build draw everything again.

## 2026-12-03 — Atlas of Rio Grande do Sul: 30 cities
- **Decision:** `documents/atlas-rs/` covers the 30 largest cities of the state, instead of 20 (same-day entry on the Atlas documents).
- **Why:** author's request.
- **Impact:** `n` in `atlas-rs/cities.toml`; titles in its build files and the README.

## 2026-12-03 — Urban supply catalog
- **Decision:** the standalone urban supply pack was rewritten as one report-01 script, `urban_supply.py` (TOML config, house style, English and Portuguese, details and clean versions), and a document, `documents/urban-supply-catalog/`: intakes, catchments, dependency raster, and the scatter of provisioning area against urban population. Panel b is the RSH (union of its layers, as in the raster catalog) instead of two states.
- **Method:** kept from the pack. The population of a system is split equally among its surface intakes; each intake's population is spread evenly over its catchment and transfers. The raster must add up to the population served, else the run stops.
- **Cities:** ten RSH cities chosen by hand to span the space of population and area: Porto Alegre, Caxias do Sul, Pelotas, Novo Hamburgo, Uruguaiana, Erechim, Lajeado, Garibaldi, Itapiranga, Cambará do Sul. One figure with all, and one each. A municipality is in the RSH when an inner point of it is.
- **Impact:** fixed texts are in the `[labels]` table of the config, not in `i18n.toml`, because a change there rebuilds every report-01 figure. Water bodies come from IBGE BC250 (the pack used BCIM, which is not in the warehouse). The catalog uses the catchments as stored, so the likely errors listed by the Atlas checks are in it too.

## 2026-12-03 — Urban supply catalog: example cities, city maps
- **Decision:** the example cities are always from the state of Rio Grande do Sul, not from the whole RSH: Porto Xavier replaces Itapiranga (same-day entry). The maps of the scatter figures have a darker land, and a scale bar in the legend with the same printed length in every figure and its value at the side.
- **Why:** author's request.
- **Impact:** `urban_supply.py` widens the window of these maps a little, so that the value of the bar is a round number; `map_land`, `map_home` in `[scatter]`.

## 2026-12-03 — Dependency raster in methods/urban-dependency
- **Decision:** the step that computes the contributing areas and the dependency raster left `report-01/urban_supply.py` and is now a script of its own, `methods/urban-dependency/urban_dependency.py`, with `urban_dependency.example.toml` and a local copy. It writes a named GeoTIFF, the layers behind it and a `.meta.json`.
- **Why:** author's request; the raster is a product of a method, not a by-product of a figure.
- **Impact:** the values are identical to the previous ones, cell by cell. `urban_supply.py` only reads the files (`[supply]` replaces `[cache]`) and stops when their year or projection differ. The catalog's `build.py` runs the method first.

## 2026-12-03 — Urban supply catalog: dark land under the catchments too
- **Decision:** both panels of the catchments figure use the darker land of the city maps. The intakes and dependency maps keep the light one.
- **Why:** author's request; the light outlines (yellow, green) stand out more.
- **Impact:** `dark_land`, `dark_home` in `[colors]` replace `map_land`, `map_home` in `[scatter]`.

## 2026-12-03 — Lecture water-areas-pelotas: the method with real data
- **Decision:** a third lecture, `methods/lectures/water-areas-pelotas/`, repeats the mockup `water-areas` (kept) with the water system of Pelotas. Low flow is a month below Q90, set per gauge on 1981–2010. The rule is SPI-k below a threshold **inside the low-flow season**; it is learned on 1981–2010 and judged on 2011–2025, also by leaving one gauge out.
- **Why:** author's request. The season was added because low flows concentrate in November–June, while the SPI has no season: with the SPI alone the skill is lower.
- **Impact:** six ANA gauges (two on the same streams as the intakes), catchments from GSIM. Leave-one-out CSI 0.32–0.47, better than the season alone at 6 of 6 gauges and than SPI-3 < −1 at 5 of 6. Population comes by water source (`systems_supply`), not by the equal split of the dependency raster.
- **Data note:** monthly CHIRP over this area correlates 0.64 with four ANA rain gauges (ERA5: 0.76) and has a month with 0 mm (December 2021) when the gauges measured rain. CHIRP was kept: its skill at the gauges is similar to that of ERA5, whose cells are larger than most of these catchments.

## 2026-12-03 — Lecture water-areas-pelotas: WPA without slivers
- **Decision:** the WPA is the `provisioning_areas` polygon of the Atlas database, not the plain union of the catchments; the union is kept as a check and for the area counted twice.
- **Why:** the catchments are delineated one by one and their shared edges do not match: the plain union had 16 sliver holes (0.24 km²), which were drawn as internal borders.
- **Impact:** `methods/lectures/water-areas-pelotas/`; the WPA has 850.1 km² (it was 849.9).

## 2026-12-03 — Lecture water-areas: calibration in eight steps
- **Decision:** the single calibration figure of the mockup lecture is now a sequence (4.1–4.8): two series, mark the low-flow months, try a rule, compare month by month, move the threshold, score every threshold, repeat for every window, validate. A page in plain words comes before it and a recipe after it.
- **Why:** author's request; the old figure showed only the result of the search.
- **Impact:** `methods/lectures/water-areas/`: figures `wpa_04_1` to `wpa_04_8` replace `wpa_04`; new `trials` and `zoom` in `[calibration]`. Data and scores are the same. Colours of section 4: black = hit, blue = miss (river low), red = false alarm (rule flags).

## 2026-12-03 — In-situ catalog
- **Decision:** a short document, `report-01/documents/insitu-catalog/`, with one figure script, `report-01/insitu.py`: INMET conventional and automatic stations, ANA HIDRO-WS1 rain and stream gauges, CABra and CAMELS-BR as curated copies of the ANA data, and the catchments of the stream gauges. Brazil and the RSH in every figure, as in the urban supply catalog.
- **New catchments:** read from stage 3 of the ANA-Hidro application of get-catchments-fast (work in progress, not in the warehouse). "New" means that the gauge has no catchment in CABra or CAMELS-BR: 6,443 gauges (528 in the RSH), against 1,025 published. Published ones that stage 3 delineated again (54) count as published.
- **Why:** author's request; CABra and CAMELS-BR do not cover all gauged catchments. Stations that measure only water quality are still missing.
- **Open:** agreement of the CABra and CAMELS-BR series with HIDRO-WS1; length and gaps of the series. The new catchments were only checked by area (77 % agree with the ANA register), and only Rio Grande do Sul was revised by hand.
- **Data note:** no rain gauge of Paraná, and 81 of 2,388 in São Paulo, have data in 2025 or later in HIDRO-WS1.

## 2026-12-03 — BR-DWGD into the warehouse
- **Decision:** BR-DWGD v3.2.4 (Xavier et al. 2022; 1961–2025) goes to `UFES/BR-DWGD/V324/T0/ASSETS/{DAILY,MONTHLY,CONTROLS,OBSERVED}`, extracted, with the authors' file names. The zips are not copied to SRC.
- **Why:** author's request: readable source files in T0.
- **Impact:** `organize/to_warehouse.py` now also takes a zip as source and extracts its files straight into the warehouse, with the same SHA-256 check and manifest; group `brdwgd` in its configs. About 78 GB; the copy is run by the user.

## 2026-12-03 — Discharge of the Taquari river in three databases
- **Decision:** first agreement check of the curated datasets, `report-01/discharge_compare.py` (gauges in the config): ANA HIDRO-WS1 is the reference, matched by gauge code, revised value of each day or else the raw one. Two values are equal within 0.1 %.
- **Result:** CAMELS-BR equals ANA on every revised day of the five Taquari gauges; only raw days of early 2024 differ (100 days). CABra has one of these gauges, Muçum (86510000), 1980–2010: equal on 78 % of the days, 4 % more volume, and yearly maxima 31 % higher (median of 1981–2009). Both agree up to a stage of about 6 m; above it CABra follows a higher rating curve.
- **Reading (not verified):** ANA probably revised the upper part of the rating curve after CABra was made. Which curve is right was not checked.
- **Impact:** do not mix CABra peaks with ANA or CAMELS-BR ones at this gauge. Other rivers are still to be checked.

## 2026-12-03 — In-situ catalog: Taquari comparison and BR-DWGD in place
- **Decision:** the discharge comparison of the Taquari river (same-day entry) is section 5 of the in-situ catalog, with its table and figure; `documents/insitu-catalog/discharge.toml` defines it and the catalog's `build.py` runs it.
- **Why:** author's request.
- **Impact:** BR-DWGD v3.2.4 is now in the warehouse (54 files, 83.4 GB; names and sizes match the manifests) and the catalog says so. Its control grids hold, per day and cell, the distance to the nearest station and the number of stations.

## 2026-12-03 — In-situ catalog: series of the Taquari in one plot
- **Decision:** the daily series of the three databases are shown in one plot, zoomed on the 45 days in which CABra and ANA differ most at Muçum (July–August 1983), with 8 days more on each side. The script finds the window by the largest sum of absolute differences.
- **Why:** author's request; over the whole record single floods cannot be compared.
- **Impact:** `content = "series"` in `discharge_compare.py`; last figure of section 5.

## 2026-12-03 — In-situ catalog: stations online per year, black RSH line
- **Decision:** the split of the rain gauges by data in 2025 or later is gone, with its remark on Paraná and São Paulo; a new figure has the number of stations with at least one value in each year (ANA rain, stage and discharge; INMET conventional and automatic), for Brazil and the RSH. The RSH outline is black in this catalog only; the house colour (green) is kept elsewhere.
- **Why:** author's request. The recent gap is taken as late delivery to HidroWeb, not as closed gauges (not verified); a green line is confused with the catchments.
- **Impact:** `content = "network"`, `[network]`, `[cache]` and `[colors] region` in `insitu.py` and its configs. Yearly counts are cached in `report-01/cache/insitu_years_*.csv` and counted again when a database changes.

## 2026-12-03 — In-situ catalog: rain of May 2024 in gridded products
- **Decision:** two new figures in the BR-DWGD section: its daily rain of 30 April to 3 May 2024, and the rain of May 2024 in BR-DWGD, ERA5 and CHIRP. Every panel has the mean of the same area, the Brazilian part of the RSH, because BR-DWGD stops at the border.
- **Why:** author's request. Means over the whole RSH would compare different areas.
- **Data assumption:** the day D of BR-DWGD rain is the 24 hours up to 12 UTC of D. Its daily values at 41 INMET automatic stations of the region (March to June 2024) were correlated with sums of their hourly rain: median 0.94 for that window, 0.70 for the UTC day. One-off check, not in a script yet. Shift the window before comparing with ERA5 day by day.
- **Impact:** new `report-01/rain_grids.py`, `configs/rain_grids.example.toml`, `documents/insitu-catalog/rain_grids.toml`.

## 2026-12-03 — In-situ catalog: measured rain of May 2024 beside the grids
- **Decision:** the May 2024 figure starts with the totals measured at the stations, on the same colour scale: ANA as circles, INMET (automatic and conventional) as inverted triangles. A station counts with at least 95 % of the values of the month. Nothing else is filtered.
- **Why:** author's request. Sums with gaps read as low rain, and stations failed during the flood.
- **Data assumption:** INMET rain is stored in tenths of mm (`scale` = 10 in the `specs` table); the script reads the scale there. The ANA values of that month are all raw, and a few gauges look wrong (one has 0 mm among neighbours above 300 mm).
- **Impact:** `[stations]` and `min_share` in `rain_grids.py` and its configs.

## 2026-12-03 — In-situ catalog: the four maps of May 2024 in one row
- **Decision:** the measured rain and the three products are drawn side by side as small maps (`columns = 4`), not two by two.
- **Why:** author's request; the four are compared at a glance.
- **Impact:** `[sets.month] columns` and the marker sizes in `[stations]` of the `rain_grids` configs.
