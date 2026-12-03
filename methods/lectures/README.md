# lectures — method lectures

Lecture-style LaTeX PDFs (figures of 16 × 10.4 in, above a strip with a signature line on every page). The source is in git; each lecture builds its
figures and PDFs locally, into its own git-ignored `outputs/`.

| Folder | Lecture | Data |
|---|---|---|
| `anomaly-analysis/` | From monthly rasters to normals, anomalies (absolute, relative, standardized) and regional series, in 13 steps | ERA5 potential evaporation over the Federal District (0.25° cells), read from the warehouse |
| `water-areas/` | Drought hazard over Water Provision Areas: topologies, indicators, gauges, calibration (walked through in eight steps), regionalization | **Mockup**: schematic catchments, synthetic series (no input data) |
| `water-areas-pelotas/` | The same method with **real data**: the four intake catchments of Pelotas, SPI, six stream gauges, a low-flow rule calibrated, tested by leaving one gauge out and applied to the intakes, in 8 steps | Atlas Águas, CHIRP, ANA rain and stream gauges, GSIM, read from the warehouse |

## Build

```bash
cd methods/lectures/anomaly-analysis            # or another lecture
cp build.example.toml build.local.toml          # then edit: warehouse path, signature, footer
python build.py --config build.local.toml       # [--lang en|pt] [--only figures|pdf]
```

Results: `outputs/<lecture>.pdf` (English), `outputs/<lecture>_pt.pdf` (Portuguese), and the
figures as PDF, PNG and SVG in `outputs/figures/<lang>/`. Needs the Python packages of the
repository, LuaLaTeX, latexmk and, for the intended look, the Inter font.

## Files of a lecture

| File | Holds |
|---|---|
| `build.py` | The command: figures, then PDF |
| `build.example.toml` | Every option, commented; copy it to `build.local.toml` |
| `figures.py` | Data and drawing: `load(cfg)`, `draw(data, cfg)`, `values(data)` |
| `i18n.toml` | Texts of the figures, in both languages |
| `deck.en.tex`, `deck.pt.tex` | Order of the pages and text pages; their numbers come from the run (`\val...` macros) |

Shared by all: `lecture.py` (canvas, drawing primitives, build) and `lecture.sty` (page style).
For a new lecture, copy the folder of an existing one. The layout follows the author's reference
pack and its figure guidelines, not the report figure style.
