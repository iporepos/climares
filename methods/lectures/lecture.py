"""
lecture.py
----------
Helpers shared by the lecture decks (anomaly-analysis/, water-areas/): texts in two languages,
the 16 x 10.4 in canvas and its drawing primitives (units = inches), figure export, LaTeX build.
Layout rules: the figure guidelines kept with the reference pack (see README.md).
"""

import argparse
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.patches import Polygon, Rectangle
from matplotlib.ticker import FuncFormatter, MaxNLocator

HERE = Path(__file__).resolve().parent
W, H = 16, 10.4
INK, MUTED = "#1a1a1a", "#6b6b6b"
FONTS = [f for f in ("Inter", "Arial", "Liberation Sans", "DejaVu Sans") if f in font_manager.get_font_names()]
# PDF fonts as Type 3: OpenType fonts (Inter) embedded as Type 42 are not valid
plt.rcParams.update({
    "font.family": FONTS, "mathtext.fontset": "dejavusans",
    "svg.fonttype": "none", "svg.hashsalt": "lecture", "pdf.fonttype": 3,
    "image.composite_image": False,  # one merged image leaves grey fringes around the tiles
    "axes.unicode_minus": True})

_state = {"lang": "en", "strings": {}}


# TEXTS, CONFIG
# =======================================================================


def set_language(i18n, lang):
    with open(i18n, "rb") as f:
        _state.update(lang=lang, strings=tomllib.load(f))


def tr(key, **kw):
    """Text of i18n.toml in the current language; {name} fields are filled when given."""
    s = _state["strings"][key][_state["lang"]]
    return s.format(**kw) if kw else s


def pick(v):
    """Config text in the current language: a string, or { en = ..., pt = ... }."""
    return v.get(_state["lang"], "") if isinstance(v, dict) else v


def num(v, decimals=1, sign=False):
    """Number as text: true minus, decimal comma in Portuguese."""
    s = f"{v:{'+' if sign else ''}.{decimals}f}"
    if float(s) == 0:
        s = s.lstrip("+-")
    s = s.replace("-", "−")
    return s.replace(".", ",") if _state["lang"] == "pt" else s


def tick(v, _=None):
    s = f"{v:g}".replace("-", "−")
    return s.replace(".", ",") if _state["lang"] == "pt" else s


# DRAWING
# =======================================================================


def canvas(title, subtitle):
    fig = plt.figure(figsize=(W, H), facecolor="white")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set(xlim=(0, W), ylim=(0, H))
    ax.axis("off")
    ax.text(.4, H - .5, title, fontsize=21, weight="bold", color=INK)
    ax.text(.4, H - .88, subtitle, fontsize=13, color=MUTED)
    return fig, ax


def text(ax, x, y, s, size=11, color=INK, ha="center", va="center", **kw):
    return ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va, **kw)


def tile(ax, a, x, y, s, cmap, norm, zorder=2):
    ax.imshow(a, extent=(x, x + s, y, y + s), cmap=cmap, norm=norm, interpolation="nearest", aspect="auto",
              zorder=zorder)


def cell_lines(ax, n, x, y, s, lw=.5):
    """Thin lines between the n x n cells of a tile."""
    for k in np.linspace(0, s, n + 1):
        ax.plot([x + k, x + k], [y, y + s], color=INK, alpha=.3, lw=lw, zorder=3)
        ax.plot([x, x + s], [y + k, y + k], color=INK, alpha=.3, lw=lw, zorder=3)


def frame(ax, x, y, w, h, **kw):
    ax.add_patch(Rectangle((x, y), w, h, fill=False, **{"ec": INK, "lw": 1.6, "zorder": 4, **kw}))


def wire(ax, *pts, head=True, lw=1.4):
    """Orthogonal connector through pts; every segment must be horizontal or vertical."""
    for p, q in zip(pts, pts[1:]):
        assert np.isclose(p[0], q[0]) or np.isclose(p[1], q[1]), (p, q)
    xs, ys = (list(v) for v in zip(*pts))
    q, p = np.array(pts[-1], float), np.array(pts[-2], float)
    if head:
        u = (q - p) / np.linalg.norm(q - p)
        base, side = q - .17 * u, .06 * np.array([-u[1], u[0]])
        ax.add_patch(Polygon([q, base + side, base - side], closed=True, fc=INK, ec="none", zorder=5))
        xs[-1], ys[-1] = q - .1 * u
    ax.plot(xs, ys, color=INK, lw=lw, solid_joinstyle="miter", solid_capstyle="butt", zorder=3)


def colorbar(fig, x, y, length, cmap, norm, label, vertical=False, extend="neither"):
    size = [.13 / W, length / H] if vertical else [length / W, .13 / H]
    cax = fig.add_axes([x / W, y / H, *size])
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax, extend=extend,
                      orientation="vertical" if vertical else "horizontal", format=FuncFormatter(tick))
    cb.locator = MaxNLocator(5)
    cb.update_ticks()
    cb.set_label(label, fontsize=10.5, color=INK)
    cb.ax.tick_params(labelsize=9.5)
    cb.outline.set_visible(False)
    return cb


def chart(fig, x, y, w, h, title=""):
    """Chart axes placed in inches."""
    a = fig.add_axes([x / W, y / H, w / W, h / H])
    a.spines[["top", "right"]].set_visible(False)
    a.tick_params(labelsize=10.5)
    a.yaxis.set_major_formatter(FuncFormatter(tick))
    a.set_title(title, loc="left", fontsize=12.5, color=INK)
    return a


# EXPORT, LATEX
# =======================================================================


def save(fig, folder, name):
    """PDF (for the deck), PNG and SVG (for slides and Inkscape)."""
    folder.mkdir(parents=True, exist_ok=True)
    fig.savefig(folder / f"{name}.pdf", metadata={"CreationDate": None})
    fig.savefig(folder / f"{name}.png", dpi=200)
    fig.savefig(folder / f"{name}.svg", metadata={"Date": None})
    plt.close(fig)


def build(folder, module, doc):
    """Command line of a lecture: figures and PDF, in each language, into its outputs folder.

    `module` (the figures.py of the lecture) gives load(cfg) -> data, draw(data, cfg) ->
    {file name: figure} and values(data) -> {name: number or text}, the \\val<Name> of the pages.
    """
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--lang", choices=["en", "pt"], help="one language (default: [output] langs)")
    parser.add_argument("--only", choices=["figures", "pdf"], help="one step (pdf: uses the figures already built)")
    args = parser.parse_args()
    config = Path(args.config).resolve()
    with open(config, "rb") as f:
        cfg = tomllib.load(f)
    out = (config.parent / cfg["output"]["dir"]).resolve()
    data = module.load(cfg)
    for lang in [args.lang] if args.lang else cfg["output"]["langs"]:
        set_language(folder / "i18n.toml", lang)
        figures = out / "figures" / lang
        if args.only != "pdf":
            for name, fig in module.draw(data, cfg).items():
                save(fig, figures, name)
            print(f"figures: {figures}")
        if args.only != "figures":
            values = {**module.values(data), "Signature": pick(cfg["output"].get("signature", "")),
                      "Footer": pick(cfg["output"].get("footer", ""))}
            build_deck(folder / f"deck.{lang}.tex", values, figures, out, folder.name + ("" if lang == "en" else f"_{lang}"))


def build_deck(source, values, figures, out, name):
    """Compile deck.<lang>.tex with the figures and the numbers (\\val<Name> macros) of this run."""
    ldir = out / "latex" / name
    ldir.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, ldir / f"{name}.tex")
    (ldir / "values.tex").write_text(
        "% Generated with the figures: do not edit\n"
        + "".join(f"\\newcommand{{\\val{k}}}{{{v}}}\n" for k, v in values.items())
        + f"\\graphicspath{{{{{figures.as_posix()}/}}}}\n", encoding="utf-8")
    env = {**os.environ, "TEXINPUTS": f"{HERE}:", "SOURCE_DATE_EPOCH": "0", "FORCE_SOURCE_DATE": "1"}  # no dates in the PDF
    done = subprocess.run(["latexmk", "-lualatex", "-interaction=nonstopmode", "-halt-on-error", f"{name}.tex"],
                          cwd=ldir, env=env, capture_output=True, text=True, errors="replace")
    if done.returncode:
        print(done.stdout[-3000:])
        raise SystemExit("LaTeX failed")
    shutil.copy(ldir / f"{name}.pdf", out / f"{name}.pdf")
    print(f"deck: {out / f'{name}.pdf'}")
