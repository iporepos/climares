"""
inventory.py
------------
The hydroclimatic data inventory of a report, read from the warehouse:

One double-column figure, panels stacked:

a) footprint map: the extent each product was retrieved and computed over (world,
   latitude band, continental boxes), with the study areas on top;
b) timeline: the monthly record of each product, its normals baseline, and its
   variables, grid and native time step.

Facts are read from the files, not typed in: record = first and last monthly file
(yearly NetCDF files: months in the last file), extent and grid = the first file of each
folder, baseline = the years in the normals file names (``..._2001U2021.tif``). The
config adds only what the files do not hold: names, variables, native time step.

Also writes ``<name>.csv`` (one row per product, the same facts) for the report text.

Run::

    python inventory.py --config inventory_yaku.local.toml [--lang pt] [--svg]
"""

import argparse
import csv
import re
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from pyproj import Transformer
from shapely.geometry import Polygon

import figstyle as fs
from view_map import (emit, passes, write_meta, GLOBE_ROOM_IN, add_common_args, dec, get_lang, globe_frame, globe_outline,
                      lang_suffix, load_config, no_redraws, output_dir, save_config_copy, t, tr,
                      tr_en, use_style)

# File names: monthly "_YYYY-MM.ext", yearly "_YYYY.ext"; normals "_YYYYUYYYY.ext"
MONTH_RE = re.compile(r"_(\d{4})-(\d{2})\.(?:tif|nc)$")
YEAR_RE = re.compile(r"_(\d{4})\.nc$")
BASELINE_RE = re.compile(r"_(\d{4})U(\d{4})\.(?:tif|nc)$")
KM_PER_DEG = 111.32
# Footprint drawing
BAND_FILL = "#bfd9ef"  # latitude band (pale blue highlight, spec 4.2)
BAND_ALPHA = 0.55
BOX_LW = 0.8  # pt, continental boxes
AOI_FILL = fs.INK
# Timeline
RECORD_COLOR = fs.ORDINAL_BLUE[0]
BASELINE_COLOR = fs.ORDINAL_BLUE[2]
BAR_H = 0.56
ROW_IN = 0.30  # inches per product row (default; [figure] row_in)


def fig_width_in(cfg):
    """Figure width: [figure] width_mm, else the page's double-column width."""
    return cfg["figure"].get("width_mm", fs.WIDTH_DOUBLE_MM) * fs.MM


def row_in(cfg):
    return cfg["figure"].get("row_in", ROW_IN)


# FACTS FROM THE FILES
# =======================================================================


def months_in_nc(path):
    import netCDF4
    with netCDF4.Dataset(path) as d:
        if "time" in d.dimensions:
            return len(d.dimensions["time"])
        return int(getattr(d, "n_months", 12))


def record(folder):
    """(first, last) month as (year, month), and the number of months, from file names."""
    folder = Path(folder)
    months = set()
    for p in folder.iterdir():
        m = MONTH_RE.search(p.name)
        if m:
            months.add((int(m[1]), int(m[2])))
            continue
        m = YEAR_RE.search(p.name)
        if m:
            n = months_in_nc(p)
            months.update((int(m[1]), k) for k in range(1, n + 1))
    if not months:
        raise SystemExit(f"no monthly files (…_YYYY-MM.tif or …_YYYY.nc) in {folder}")
    return min(months), max(months), len(months)


def first_file(folder):
    files = sorted(p for p in Path(folder).iterdir() if p.suffix in (".tif", ".nc"))
    if not files:
        raise SystemExit(f"no .tif/.nc file in {folder}")
    return files[0]


def grid(folder):
    """Bounds (lon/lat) and cell size (degrees) of the first file of a folder."""
    with rasterio.open(first_file(folder)) as d:
        b = d.bounds
        return (b.left, b.bottom, b.right, b.top), abs(d.res[0])


def baseline(folder):
    years = {(int(m[1]), int(m[2])) for p in Path(folder).iterdir()
             if (m := BASELINE_RE.search(p.name))}
    if len(years) > 1:
        raise SystemExit(f"several normals baselines in {folder}: {sorted(years)}")
    return next(iter(years), None)


def collect(products):
    """Facts of every product: record, extents, grids, baseline (union over its folders)."""
    rows = []
    for p in products:
        firsts, lasts, extents, cells = [], [], [], []
        for folder in p["folders"]:
            a, b, _ = record(folder)
            firsts.append(a)
            lasts.append(b)
            ext, res = grid(folder)
            extents.append(ext)
            cells.append(res)
        start, end = min(firsts), max(lasts)
        n = (end[0] - start[0]) * 12 + end[1] - start[1] + 1
        base = None
        if p.get("normals"):
            base = baseline(p["normals"])
        elif p.get("baseline"):
            base = tuple(p["baseline"])
        rows.append({"cfg": p, "start": start, "end": end, "n_months": n, "extents": extents,
                     "cells": sorted(set(round(c, 4) for c in cells)), "baseline": base})
    return rows


def cell_label(deg):
    km = deg * KM_PER_DEG
    return f"{dec(f'{deg:g}')}° (~{dec(f'{km:.0f}' if km >= 2 else f'{km:.1f}')} km)"


def extent_kind(ext, tol=0.5):
    """'world', 'band' (all longitudes) or 'box'."""
    l, b, r, tp = ext
    if r - l >= 360 - tol:
        return "world" if b <= -55 and tp >= 80 else "band"  # land products stop near 60°S
    return "box"


def round_ext(ext):
    return tuple(round(v, 1) for v in ext)


# PANEL A: FOOTPRINT MAP
# =======================================================================


def lonlat_polygon(ext, crs, n=200):
    """A lon/lat box densified along its edges, projected."""
    l, b, r, tp = ext
    l, r = max(l, -180), min(r, 180)
    b, tp = max(b, -90), min(tp, 90)
    xs = np.linspace(l, r, n)
    ys = np.linspace(b, tp, n)
    ring = ([(x, b) for x in xs] + [(r, y) for y in ys] + [(x, tp) for x in xs[::-1]]
            + [(l, y) for y in ys[::-1]])
    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x, y = fwd.transform(*zip(*ring))
    return Polygon(zip(x, y)).buffer(0)


def footprints(rows):
    """Distinct extents, each with the products computed over it (in config order)."""
    out = {}
    for r in rows:
        for ext in r["extents"]:
            key = round_ext(ext)
            item = out.setdefault(key, {"ext": ext, "kind": extent_kind(ext), "names": []})
            name = tr(r["cfg"]["short"])
            if name not in item["names"]:
                item["names"].append(name)
    return list(out.values())


def lat_label(v):
    hemi = t("south") if v < 0 else t("north")
    return f"{abs(v):.0f}°{hemi}"


TITLE_IN = 0.2  # title band above each panel
MARGIN_IN = 0.1  # figure side margins


def block_title(fig, height, x_in, top_in, letter, text):
    """Panel title (bold letter, quad, title; 8 pt) at a fixed figure x, so the titles of
    stacked panels align on the left."""
    s = rf"$\mathbf{{{letter}}}$" if letter else ""
    if text:
        s = s + r"$\quad$" + text if s else text
    fig.text(x_in / fig.get_figwidth(), (top_in - TITLE_IN + fs.TICK_MM * fs.MM) / height, s,
             fontsize=fs.LETTER_PT, color=fs.INK, ha="left", va="bottom")


def map_geometry(cfg, details):
    """Map block: (crs, outline bounds, map width and height, band below the map), inches."""
    view = cfg.get("view", {})
    crs = view.get("crs", "+proj=eqearth +datum=WGS84 +units=m +no_defs")
    lat0, lat1 = view.get("bbox", [-180, -90, 180, 90])[1::2]
    bounds = globe_outline(crs, lat0, lat1).bounds
    x0, y0, x1, y1 = bounds
    left, bottom = GLOBE_ROOM_IN
    w = fig_width_in(cfg) - 2 * MARGIN_IN - left
    h = w * (y1 - y0) / (x1 - x0)
    below = bottom + (0.66 if details else 0.40)
    return crs, bounds, w, h, below


def draw_footprint(fig, height, base_in, cfg, rows, aois, details):
    """Panel a, its block starting base_in above the figure's bottom; returns its top (in)."""
    view = cfg.get("view", {})
    crs, (x0, y0, x1, y1), w, h, below = map_geometry(cfg, details)
    width = fig.get_figwidth()
    left, bottom = GLOBE_ROOM_IN
    ax = fig.add_axes([(MARGIN_IN + left) / width, (base_in + below) / height, w / width, h / height])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    prints = footprints(rows)

    land = fs.read_vector(Path(cfg["basemap"]["file_land"]), crs)
    land.plot(ax=ax, color=fs.LAND, edgecolor=fs.COAST_LINE, linewidth=fs.BORDER_PT, zorder=1)

    handles, labels = [], []
    world = [p for p in prints if p["kind"] == "world"]
    if world:
        names = ", ".join(n for p in world for n in p["names"])
        handles.append(mpatches.Patch(facecolor=fs.LAND, edgecolor=fs.INK_MUTED, linewidth=0.5))
        labels.append(f"{t('inv_world')}: {names}")
    for p in (p for p in prints if p["kind"] == "band"):
        geom = lonlat_polygon(p["ext"], crs)
        gpd.GeoSeries([geom], crs=crs).plot(ax=ax, color=BAND_FILL, alpha=BAND_ALPHA, linewidth=0,
                                            zorder=2.2)
        handles.append(mpatches.Patch(facecolor=BAND_FILL, alpha=BAND_ALPHA, edgecolor="none"))
        band = f"{lat_label(p['ext'][1])}–{lat_label(p['ext'][3])}"
        labels.append(f"{t('inv_band', band=band)}: {', '.join(p['names'])}")
    boxes = [p for p in prints if p["kind"] == "box"]
    for p in boxes:
        geom = lonlat_polygon(p["ext"], crs)
        gpd.GeoSeries([geom.exterior], crs=crs).plot(ax=ax, color=fs.INK, linewidth=BOX_LW,
                                                     linestyle=(0, (3, 1.5)), zorder=2.6)
    if boxes:
        names = []
        for p in boxes:
            names += [n for n in p["names"] if n not in names]
        handles.append(plt.Line2D([], [], color=fs.INK, linewidth=BOX_LW, linestyle=(0, (3, 1.5))))
        labels.append(f"{t('inv_boxes')}: {', '.join(names)}")

    # study areas, filled, named
    for a in aois:
        a["geom"].plot(ax=ax, color=AOI_FILL, linewidth=0, zorder=3)
    handles.append(mpatches.Patch(facecolor=AOI_FILL, edgecolor="none"))
    labels.append(tr(cfg["aois"].get("legend", t("inv_aois"))))
    halo = [pe.withStroke(linewidth=1.5, foreground="white")]
    for a in aois:
        c = a["geom"].union_all().representative_point()
        dx, dy = a.get("offset", [4, 0])
        ax.annotate(a["name"], (c.x, c.y), xytext=(dx, dy), textcoords="offset points",
                    fontsize=fs.FONT_PT, color=fs.INK, ha=a.get("ha", "left"), va="center",
                    path_effects=halo, zorder=10)

    globe_frame(ax, crs, view)
    ax.set_xlabel("")
    ax.set_ylabel("")
    top = base_in + below + h + TITLE_IN
    fcfg = cfg["figure"]
    block_title(fig, height, fcfg.get("title_x_in", MARGIN_IN), top, fcfg.get("letter_map", ""),
                tr(fcfg["title_map"]))
    fig.legend(handles, labels, loc="upper center", ncol=fcfg.get("legend_ncol", 2),
               bbox_to_anchor=(0.5, (base_in + below - bottom - 0.06) / height), frameon=False,
               fontsize=fs.FONT_PT, handlelength=1.6, handleheight=0.9, columnspacing=1.5,
               borderaxespad=0, borderpad=0)
    if details:
        txt = ("Source: warehouse T1 folders (files listed in the .csv); extents read from the "
               "first file of each folder; study areas: " + ", ".join(Path(a["path"]).name for a in aois)
               + f"\nProjection: {crs}")
        fig.text((MARGIN_IN + left) / width, (base_in + 0.04) / height, txt, fontsize=fs.INFO_PT,
                 color=fs.INK_MUTED, va="bottom", ha="left")
    return top


# PANEL B: TIMELINE
# =======================================================================


def year_frac(ym, end=False):
    y, m = ym
    return y + (m - (0 if end else 1)) / 12


def timeline_height(cfg, rows, details):
    """Timeline block: (chart height, band above for the table header, band below), inches."""
    return len(rows) * row_in(cfg), 0.16, (0.55 if details else 0.38)


def draw_timeline(fig, height, base_in, cfg, rows, details):
    """Panel b, its block starting base_in above the figure's bottom; returns its top (in)."""
    fcfg = cfg["figure"]
    x0, x1 = fcfg.get("years", [1940, 2026])
    width = fig.get_figwidth()
    n = len(rows)
    left_in = fcfg.get("label_in", 0.75)  # product names
    chart_w = fcfg.get("chart_in", 1.9)
    table_x = [left_in + chart_w + 0.15 + v for v in fcfg.get("table_cols_in", [0.0, 1.82, 2.58])]
    h, top_in, below = timeline_height(cfg, rows, details)
    ax = fig.add_axes([left_in / width, (base_in + below) / height, chart_w / width, h / height])
    fs.style_axes(ax, grid_axis="x")
    ax.set_xlim(x0, x1)
    ax.set_ylim(n - 0.5, -0.5)
    ax.set_yticks(range(n))
    ax.set_yticklabels([tr(r["cfg"]["name"]) for r in rows])
    ax.tick_params(axis="y", length=0)
    ax.xaxis.set_major_formatter(fs.PLAIN)
    step = fcfg.get("year_step", 20)
    ax.set_xticks(np.arange(int(np.ceil(x0 / step) * step), x1 + 1, step))

    for i, r in enumerate(rows):
        a, b = year_frac(r["start"]), year_frac(r["end"], end=True)
        ax.barh(i, b - a, left=a, height=BAR_H, color=RECORD_COLOR, linewidth=0, zorder=2)
        if r["baseline"]:
            ba, bb = r["baseline"]
            ax.barh(i, bb + 1 - ba, left=ba, height=BAR_H, color=BASELINE_COLOR, linewidth=0, zorder=3)
        ax.annotate(f"{r['start'][0]}", (a, i), xytext=(2, 0), textcoords="offset points",
                    ha="left", va="center", fontsize=fs.INFO_PT, color=fs.INK, zorder=4,
                    path_effects=[pe.withStroke(linewidth=1.2, foreground="white")])
    # table columns right of the chart
    head_y = (base_in + below + h + 0.04) / height
    for key, x in zip(("inv_col_variables", "inv_col_grid", "inv_col_step"), table_x):
        fig.text(x / width, head_y, t(key), fontsize=fs.FONT_PT, color=fs.INK, fontweight="bold",
                 va="bottom", ha="left")
    for i, r in enumerate(rows):
        y = (base_in + below + h - (i + 0.5) * row_in(cfg)) / height
        cells = [tr(r["cfg"]["variables"]), "\n".join(cell_label(c) for c in r["cells"]),
                 tr(r["cfg"]["native"])]
        for text, x in zip(cells, table_x):
            fig.text(x / width, y, text, fontsize=fs.FONT_PT, color=fs.INK, va="center", ha="left",
                     linespacing=1.1)
    top = base_in + below + h + top_in + TITLE_IN
    block_title(fig, height, fcfg.get("title_x_in", MARGIN_IN), top, fcfg.get("letter_timeline", ""),
                tr(fcfg["title_timeline"]))
    handles = [mpatches.Patch(color=RECORD_COLOR), mpatches.Patch(color=BASELINE_COLOR)]
    fig.legend(handles, [t("inv_record"), t("inv_baseline")], loc="upper left", ncol=2,
               bbox_to_anchor=(left_in / width, (base_in + below - 0.17) / height), frameon=False,
               fontsize=fs.FONT_PT, handlelength=1.6, columnspacing=1.5, borderaxespad=0, borderpad=0)
    if details:
        txt = ("Record: first to last monthly file in each folder; baseline: years in the normals "
               "file names; grid: cell size of the first file (km at the equator)")
        fig.text(left_in / width, (base_in + 0.04) / height, txt, fontsize=fs.INFO_PT,
                 color=fs.INK_MUTED, va="bottom", ha="left")
    return top


def draw_inventory(cfg, rows, aois, details):
    """Panels a (map) over b (timeline), [figure] width_mm wide (default: double column)."""
    _, _, _, map_h, map_below = map_geometry(cfg, details)
    tl_h, tl_top, tl_below = timeline_height(cfg, rows, details)
    gap = cfg["figure"].get("gap_in", 0.12)
    map_block = TITLE_IN + map_h + map_below
    tl_block = TITLE_IN + tl_top + tl_h + tl_below
    height = map_block + gap + tl_block
    fig = no_redraws(plt.figure(figsize=(fig_width_in(cfg), height)))
    draw_timeline(fig, height, 0.0, cfg, rows, details)
    draw_footprint(fig, height, tl_block + gap, cfg, rows, aois, details)
    return fig


# TABLE
# =======================================================================


def write_table(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "name", "variables", "native_step", "grid_deg", "start", "end", "n_months",
                    "baseline", "extents_lonlat", "folders"])
        for r in rows:
            c = r["cfg"]
            w.writerow([c["id"], tr_en(c["name"]), tr_en(c["variables"]), tr_en(c["native"]),
                        " / ".join(f"{v:g}" for v in r["cells"]),
                        f"{r['start'][0]}-{r['start'][1]:02d}", f"{r['end'][0]}-{r['end'][1]:02d}",
                        r["n_months"], f"{r['baseline'][0]}-{r['baseline'][1]}" if r["baseline"] else "",
                        " | ".join(",".join(f"{v:.2f}" for v in e) for e in r["extents"]),
                        " | ".join(Path(p).relative_to(c["_root"]).as_posix() for p in c["folders"])])


def main():
    parser = argparse.ArgumentParser(description="Data inventory: footprint map and timeline.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = load_config(args.config, args.set)
    cfg["_svg"] = args.svg
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    root = cfg.get("paths", {}).get("warehouse", "")
    products = cfg["products"]
    for p in products:
        p["_root"] = root
    rows = collect(products)
    for r in rows:
        c = r["cfg"]
        base = f"{r['baseline'][0]}-{r['baseline'][1]}" if r["baseline"] else "-"
        print(f"{c['id']:<12} {r['start'][0]}-{r['start'][1]:02d} .. {r['end'][0]}-{r['end'][1]:02d} "
              f"({r['n_months']} months)  grid {r['cells']}  baseline {base}  "
              f"extents {[round_ext(e) for e in r['extents']]}")

    acfg = cfg["aois"]
    aois = []
    for a in acfg["items"]:
        path = Path(acfg.get("dir", "")) / a["file"]
        geom = gpd.read_file(path).to_crs(cfg.get("view", {}).get("crs", "+proj=eqearth +datum=WGS84 +units=m +no_defs"))
        aois.append({**a, "path": str(path), "geom": geom, "name": tr(a["name"])})

    out_dir = output_dir(cfg)
    name = cfg.get("output", {}).get("name", "inventory")
    stem = f"{name}{lang_suffix()}"
    collected, written = {}, []
    for details in passes(cfg):
        fig = draw_inventory(cfg, rows, aois, details)
        written += emit(fig, cfg, out_dir / stem, details, args.svg, collected)
    table = out_dir / f"{name}.csv"
    write_table(rows, table)
    print(table)
    save_config_copy(cfg, out_dir / f"{stem}.config.toml")
    write_meta(cfg, out_dir, stem, collected, written + [table], Path(__file__).name,
               [f for r in rows for f in r["cfg"]["folders"]])


if __name__ == "__main__":
    main()
