"""
normals_grid.py
---------------
The 12 monthly normals of one product as a grid of mini-maps (double column):
2 rows x 6 maps, January to June on top, July to December below, one shared colour
scale and a single colour bar under the grid.

Files: ``<root>/MONTHLY_NORMALS/*_MEAN-<MM>_*<normal>*.tif`` (``normal`` = e.g.
"2001U2021"; optional when the folder holds one normal period).

Each mini-map: basemap, source cells, veil outside the region, region line, frame, and
the region mean (area-weighted) as small text. No graticule labels, places or key.

Run::

    python normals_grid.py --config normals_grid.local.toml [--svg]

Writes ``<name>.jpg`` (details) and ``<name>_clean.jpg`` at 600 dpi, and a copy of the
config. Shared machinery comes from ``view_map.py``.
"""

import argparse
import re
import shutil
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np

import figstyle as fs
from view_map import (BAR_THICK_IN, BAR_GAP_IN, REGION_BUFFER_PT, REGION_GREY, REGION_GREY_DARK,
                      REGION_LW, VEIL_ALPHA, aoi_suffix, area_mean, build_color, load_config,
                      load_map_context, no_redraws, output_dir, read_source, use_style, veil_outside)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# layout (inches)
EDGE_IN, GAP_X_IN, TITLE_IN, GAP_ROW_IN = 0.1, 0.05, 0.16, 0.04
BELOW_DETAILS_IN, BELOW_CLEAN_IN = 0.72, 0.5
NCOLS, NROWS = 6, 2


def find_normals(root, normal=""):
    """The 12 MEAN-<MM> files of MONTHLY_NORMALS, one normal period."""
    folder = Path(root) / "MONTHLY_NORMALS"
    files = []
    for m in range(1, 13):
        hits = sorted(folder.glob(f"*_MEAN-{m:02d}_*{normal}*.tif"))
        if len(hits) != 1:
            raise FileNotFoundError(f"Expected one MEAN-{m:02d} file in {folder} "
                                    f"(normal {normal or 'any'}), found {len(hits)}; set [product] normal.")
        files.append(hits[0])
    return files


def fig_grid(details):
    """Double column, NROWS x NCOLS square maps; returns fig, axes (row-major), map width."""
    width = fs.WIDTH_DOUBLE_MM * fs.MM
    w = (width - 2 * EDGE_IN - (NCOLS - 1) * GAP_X_IN) / NCOLS
    below = BELOW_DETAILS_IN if details else BELOW_CLEAN_IN
    height = NROWS * (TITLE_IN + w) + (NROWS - 1) * GAP_ROW_IN + below
    fig = plt.figure(figsize=(width, height))
    axes = []
    for r in range(NROWS):
        y = height - (r + 1) * (TITLE_IN + w) - r * GAP_ROW_IN
        for c in range(NCOLS):
            x = EDGE_IN + c * (w + GAP_X_IN)
            axes.append(fig.add_axes([x / width, y / height, w / width, w / height]))
    return fig, axes


def draw_mini(ax, cfg, ctx, data, info, cmap, norm, title):
    """One mini-map; returns the region statistics (or None)."""
    crs, region, extent, base = ctx
    view = cfg.get("view", {})
    x0, x1, y0, y1 = extent
    fs.draw_base(ax, base)
    ax.pcolormesh(info["X"], info["Y"], data, cmap=cmap, norm=norm, shading="flat",
                  edgecolors="none", antialiased=False, rasterized=True, zorder=2)
    base["extent"] = extent
    veil = view.get("veil", True) and region is not None
    if veil:
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        veil_outside(ax, region, crs, alpha=view.get("veil_alpha", VEIL_ALPHA),
                     color=view.get("veil_color", "white"))
    rcfg = cfg.get("region", {})
    region_color = rcfg.get("color_veil", REGION_GREY_DARK) if veil else rcfg.get("color", REGION_GREY)
    fs.draw_top(ax, base, region, region_color=region_color)
    fs.unit_borders(ax, base)
    stats = None
    if region is not None:
        gpd.GeoSeries([region], crs=crs).simplify(fs.SIMPLIFY_M).boundary.plot(
            ax=ax, color="white", linewidth=REGION_LW + 2 * REGION_BUFFER_PT, zorder=2.58)
        stats = area_mean(data, info["X"], info["Y"], region)
    for side in ax.spines.values():  # frame only (draw_top hides it); no graticule
        side.set_visible(True)
        side.set_color(fs.INK_MUTED)
        side.set_linewidth(0.5)
        side.set_zorder(9)
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.set_title(title, loc="left", color=fs.INK, fontsize=fs.FONT_PT, pad=2)
    if stats and np.isfinite(stats["mean"]):  # region mean, small, lower right
        nd = cfg.get("grid", {}).get("mean_decimals", 2)
        mean = f"{stats['mean']:.{nd}f}".replace("-", "−")
        ax.text(0.97, 0.04, rf"$\mu$ = {mean}", transform=ax.transAxes,
                ha="right", va="bottom", fontsize=fs.INFO_PT, color=fs.INK,
                path_effects=fs.halo(1.2), zorder=10)
    return stats


def main():
    parser = argparse.ArgumentParser(description="Grid of the 12 monthly normals of a product.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--svg", action="store_true", help="also export SVG")
    args = parser.parse_args()

    cfg = load_config(args.config)
    use_style(cfg.get("page", {}))
    prod = cfg["product"]
    files = find_normals(prod["root"], prod.get("normal", ""))
    m = re.search(r"(\d{4})U(\d{4})", files[0].name)
    span = f"{m.group(1)}–{m.group(2)}" if m else ""
    iso = cfg.get("figure", {}).get("date_format", "iso") == "iso"

    ctx = load_map_context(cfg)
    crs, region, extent, _ = ctx
    view = cfg.get("view", {})
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    layers = [read_source({"path": str(f)}, crs, extent, *grid) for f in files]

    # one colour scale for all months (auto percentiles over all 12 unless set)
    style = dict(cfg.get("style", {}))
    for key in ("lower_bound", "upper_bound"):
        if key in prod:
            style.setdefault(key, prod[key])
    if "vmin" not in style and "vmax" not in style and style.get("cmap") != "qml":
        allv = np.concatenate([d.compressed() for d, _ in layers])
        lo, hi = style.get("auto_percentiles", [2, 98])
        style["vmin"], style["vmax"] = (float(v) for v in np.percentile(allv, [lo, hi]))
    cmap, norm, _ = build_color(style, layers[0][0], str(files[0]), layers[0][1]["scale"])

    name, unit = prod["name"], prod.get("unit", "")
    src = f" ({prod['source_short']})" if prod.get("source_short") else ""
    out_dir = output_dir(cfg)
    stem = re.sub(r"MEAN-01", "MEAN-MM", files[0].stem)
    out_name = (cfg.get("output", {}).get("name") or f"{stem}_grid") + aoi_suffix(cfg)

    for details in (True, False):
        fig, axes = fig_grid(details)
        no_redraws(fig)
        means = []
        for k, (ax, (data, info)) in enumerate(zip(axes, layers)):
            title = f"{k + 1:02d} | {MONTHS[k]}" if iso else MONTHS[k]  # "01 | Jan"
            means.append(draw_mini(ax, cfg, ctx, data, info, cmap, norm, title))

        # shared colour bar, centred under the grid; tips unless at a theoretical bound
        fw, fh = fig.get_figwidth(), fig.get_figheight()
        bottom = axes[-1].get_position().y0
        # same bar as the other figures: 70 % of a single-column map, fixed thickness
        bar_w = cfg.get("grid", {}).get("bar_width_mm", 0.7 * fs.WIDTH_SINGLE_MM) * fs.MM / fw
        cax = fig.add_axes([(1 - bar_w) / 2, bottom - (BAR_GAP_IN + BAR_THICK_IN) / fh, bar_w, BAR_THICK_IN / fh])
        lo_b, hi_b = style.get("lower_bound"), style.get("upper_bound")
        lo_tip = not (lo_b is not None and norm.vmin <= lo_b)
        hi_tip = not (hi_b is not None and norm.vmax >= hi_b)
        extend = {(True, True): "both", (True, False): "min", (False, True): "max",
                  (False, False): "neither"}[(lo_tip, hi_tip)]
        cb = plt.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax,
                          orientation="horizontal", extend=extend)
        cb.outline.set_visible(False)
        cb.ax.tick_params(length=1.5, width=0.5, pad=1)
        cb.ax.xaxis.set_major_formatter(fs.PLAIN)
        bar_title = f"{name} ({unit})" if unit else name
        cax.set_title(f"{bar_title}{src}, monthly normal {span}", color=fs.INK, fontsize=fs.FONT_PT, pad=3)

        if details:
            src_full = prod.get("source", "")
            res = abs(layers[0][1]["src_res"][0])
            n = means[0]["n"] if means[0] else 0
            text = (f"{src_full}; mean of each month over {span}; grid {res:.4g}° (source cells). "
                    f"μ: region mean (area-weighted, {n:,} cells).")
            fig.text(EDGE_IN / fw, (bottom * fh - 0.48) / fh, text, ha="left", va="top",
                     fontsize=fs.INFO_PT, color=fs.INK_MUTED)
        print(*fs.save(fig, fs.clean_name(out_dir / out_name, details), svg=args.svg), sep="\n")
        plt.close(fig)
    shutil.copyfile(cfg["_config_path"], out_dir / f"{out_name}.config.toml")
    vals = ", ".join(f"{(s or {}).get('mean', float('nan')):.3g}" for s in means)
    print(f"region means 01..12: {vals}")


if __name__ == "__main__":
    main()
