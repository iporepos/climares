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
