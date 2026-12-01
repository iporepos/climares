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
