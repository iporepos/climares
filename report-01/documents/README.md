# documents — documents built from tracked sources

The source of each document is in git; the figures and the PDF are built locally, into its own
git-ignored `outputs/`.

| Folder | Document | Result |
|---|---|---|
| `raster-catalog/` | Raster catalog: Lake Guaíba, Guaíba region, RSH, Brazil, La Plata basin and Amazonia (495 figures) | `outputs/raster-catalog.pdf` |
| `yaku/` | YAKU report: hydroclimatic datasets, draft (27 figures) | `outputs/yaku.pdf` |
| `urban-supply-catalog/` | Urban supply in Brazil and the RSH: intakes, catchments, dependency, and ten cities of Rio Grande do Sul on the scatter of area and population (14 figures) | `outputs/urban-supply-catalog.pdf` |
| `insitu-catalog/` | In-situ data of Brazil and the RSH: INMET stations, ANA rain and stream gauges, CABra and CAMELS-BR, the gauged catchments still being delineated, and the discharge of the Taquari river compared between databases, and the rain of May 2024 in gridded products (11 figures) | `outputs/insitu-catalog.pdf` |
| `atlas-capitals/` | Atlas Águas: water supply of the 27 state capitals, tables, checks and maps | `outputs/atlas-capitals.pdf` |
| `atlas-rs/` | The same for the 30 largest cities of Rio Grande do Sul | `outputs/atlas-rs.pdf` |

## Build

```bash
cd report-01/documents/yaku                     # or another
cp build.example.toml build.local.toml          # then edit: local folders, signature
python build.py --config build.local.toml       # [--only figures|pdf] [--match TEXT] [--jobs N]
```

Only the figures whose definition or code changed are rebuilt (`rebuild_all.py`, with a build state
per document). Use `--only pdf` after editing a text. A change in the warehouse data is not
detected: delete `outputs/figures/` to draw everything again. Needs the Python packages of the
repository, pdfLaTeX and latexmk. A first full build of the catalog takes about an hour and 12 GB.

The `atlas-*` documents take `--only figures|pdf` only. They run `atlas-aguas/municipio_checks.py`,
which calls the map script of the build-atlasaguas repository without changing it, so that
repository and its Python environment are needed. The tables are always made again; the maps only
when their options, that script or the database change. A first build takes 2 to 5 minutes.

`urban-supply-catalog/` first runs `methods/urban-dependency/` (contributing areas and dependency
raster), so that folder needs its own `.local.toml`. It rebuilds the figures when the Atlas database changes.

`insitu-catalog/` reads the stage 3 file of the ANA-Hidro application of the get-catchments-fast repository
(`[paths] derived`), without changing it. It rebuilds the figures when that file or a database changes.
The first build reads the records of four databases to count the stations of each year (a few minutes), into `report-01/cache/`.

## Files

| File | Holds |
|---|---|
| `build.py` | The command |
| `build.example.toml` | Local options, commented; copy it to `build.local.toml` |
| `raster-catalog/raster-catalog.tex` | Title, introduction and page style; the list of figures is written by the build |
| `raster-catalog/raster-catalog.toml` | Definition of every figure: areas, products, sets; rasters to derive first |
| `yaku/report.tex` | The whole text |
| `yaku/figures/<script>/<name>.toml` | One figure each: a config of that report-01 script, with `{warehouse}`, `{inputs}`, `{cache}`, `{figures}` in place of local paths |
| `urban-supply-catalog/urban-supply-catalog.toml`, `.tex` | Options of its figures, with the list of cities; the text (its numbers come from the results) |
| `insitu-catalog/insitu-catalog.toml`, `discharge.toml`, `rain_grids.toml`, `.tex` | Options of its maps, of the discharge comparison and of the gridded rain; the text (its numbers come from the results) |
| `atlas-*/cities.toml`, `report.tex` | Cities of the document (IBGE codes, or the largest of a state); title and introduction |
| `atlas/` | Shared by the `atlas-*` documents: builder, page style, "how to read", limits of the checks and map options |
| `document.py` | Shared helpers: local config, figures, LaTeX |

To add a figure to the YAKU report, add its definition under `yaku/figures/<script>/` and include
the image in `report.tex` (its path is the one of `[output] dir`, without `{figures}/`).

For an Atlas document of other cities, copy `atlas-rs/` and edit `cities.toml`, `report.tex` and the
titles in `build.py` and `build.example.toml`.
