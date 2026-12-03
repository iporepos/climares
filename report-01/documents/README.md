# documents — documents built from the report-01 figures

The source of each document is in git; the figures and the PDF are built locally, into its own
git-ignored `outputs/`.

| Folder | Document | Result |
|---|---|---|
| `catalog/` | Figure catalog: Lake Guaíba, Guaíba region, RSH, Brazil, La Plata basin and Amazonia (495 figures) | `outputs/catalog.pdf` |
| `yaku/` | YAKU report: hydroclimatic datasets, draft (27 figures) | `outputs/yaku.pdf` |

## Build

```bash
cd report-01/documents/yaku                     # or catalog
cp build.example.toml build.local.toml          # then edit: local folders, signature (catalog)
python build.py --config build.local.toml       # [--only figures|pdf] [--match TEXT] [--jobs N]
```

Only the figures whose definition or code changed are rebuilt (`rebuild_all.py`, with a build state
per document). Use `--only pdf` after editing a text. A change in the warehouse data is not
detected: delete `outputs/figures/` to draw everything again. Needs the Python packages of the
repository, pdfLaTeX and latexmk. A first full build of the catalog takes about an hour and 12 GB.

## Files

| File | Holds |
|---|---|
| `build.py` | The command |
| `build.example.toml` | Local options, commented; copy it to `build.local.toml` |
| `catalog/catalog.tex` | Title, introduction and page style; the list of figures is written by the build |
| `catalog/catalog.toml` | Definition of every figure: areas, products, sets; rasters to derive first |
| `yaku/report.tex` | The whole text |
| `yaku/figures/<script>/<name>.toml` | One figure each: a config of that report-01 script, with `{warehouse}`, `{inputs}`, `{cache}`, `{figures}` in place of local paths |
| `document.py` | Shared helpers: local config, figures, LaTeX |

To add a figure to the YAKU report, add its definition under `yaku/figures/<script>/` and include
the image in `report.tex` (its path is the one of `[output] dir`, without `{figures}/`).
