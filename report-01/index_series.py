"""
index_series.py
---------------
Yearly series of land use / land cover indices over one area: one line per index, the
area-weighted mean of the yearly index maps over the study region (or the frame, without one).

The yearly means are cached (CSV + .meta.json) and recomputed when the files, region or
grid change.

Run::

    python index_series.py --config index_series.local.toml [--lang pt] [--svg]
"""

import argparse
import hashlib
import json
import os
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shapely

import figstyle as fs
from normals_grid import cell_geometry
from view_map import (add_common_args, aoi_suffix, emit, frame_geom, get_lang, lang_suffix, load_config,
                      load_map_context, no_redraws, output_dir, passes, read_source, save_config_copy, tr,
                      use_style, write_meta)

LEFT_IN, RIGHT_IN, TOP_IN, PLOT_H_IN = 0.44, 1.35, 0.22, 2.1
BOTTOM_IN = {True: 0.62, False: 0.25}  # details / clean


def yearly_means(cfg, ctx):
    """Table (index, year, mean, coverage) of every index and year, from the cache when current."""
    crs, region, extent, _ = ctx
    view = cfg.get("view", {})
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    y0, y1 = cfg["series"]["years"]
    files = {(i["id"], y): Path(i["path"].format(year=y)) for i in cfg["indices"] for y in range(y0, y1 + 1)}
    missing = [str(f) for f in files.values() if not f.exists()]
    if missing:
        raise FileNotFoundError(f"{len(missing)} index files missing, first: {missing[0]}")
    key = {"files": [[f.name, int(os.path.getmtime(f))] for f in files.values()], "crs": crs,
           "region": hashlib.sha256(shapely.to_wkb(region)).hexdigest() if region is not None else None,
           "extent": [round(v, 1) for v in extent], "aggregate": grid[0], "stats": "area-weighted mean; v1"}
    fp = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    path = (cfg["_config_path"].parent / cfg["series"]["file"]).resolve()
    meta = path.with_name(path.name + ".meta.json")
    if path.exists() and meta.exists() and json.loads(meta.read_text()).get("fingerprint") == fp:
        return pd.read_csv(path)
    geom = region if region is not None else frame_geom(view, crs, extent)
    shapely.prepare(geom)
    rows, inside, area = [], None, None
    for (iid, year), f in files.items():
        d, info = read_source({"path": str(f), "scale": 1}, crs, extent, *grid)
        if inside is None or inside.shape != d.shape:
            area, cx, cy = cell_geometry(info["X"], info["Y"])
            inside = shapely.contains_xy(geom, cx, cy)
        ok = inside & ~np.ma.getmaskarray(d)
        rows.append({"index": iid, "year": year, "mean": float(np.average(d.data[ok], weights=area[ok])),
                     "coverage": float(area[ok].sum() / area[inside].sum())})
    df = pd.DataFrame(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    meta.write_text(json.dumps({"fingerprint": fp, "key": key}, indent=1))
    return df


def draw(cfg, df, details):
    width = fs.WIDTH_DOUBLE_MM * fs.MM
    height = TOP_IN + PLOT_H_IN + BOTTOM_IN[details]
    fig = no_redraws(plt.figure(figsize=(width, height)))
    ax = fig.add_axes([LEFT_IN / width, BOTTOM_IN[details] / height, (width - LEFT_IN - RIGHT_IN) / width,
                       PLOT_H_IN / height])
    fs.style_axes(ax)
    years = sorted(df["year"].unique())
    ends = []
    for i in cfg["indices"]:
        s = df[df["index"] == i["id"]].sort_values("year")
        ax.plot(s["year"], s["mean"], color=i["color"], lw=1.1, zorder=3)
        ends.append([s["mean"].iloc[-1], i, s["mean"].iloc[0]])
    ax.set_xlim(years[0], years[-1])
    ax.set_ylim(0, cfg.get("figure", {}).get("ymax", float(np.ceil(df["mean"].max() / 10) * 10)))
    ax.xaxis.set_major_locator(plt.MultipleLocator(5))
    ax.yaxis.set_major_locator(plt.MaxNLocator(5, steps=[1, 2, 2.5, 5, 10]))
    ax.xaxis.set_major_formatter(fs.PLAIN)
    ax.yaxis.set_major_formatter(fs.PLAIN)
    fig.text(0.1 / width, ax.get_position().y0 + ax.get_position().height / 2, tr(cfg["figure"]["ylabel"]),
             rotation=90, ha="left", va="center", color=fs.INK)
    # names at the line ends, spread so they never overlap
    gap = 0.12 / PLOT_H_IN * ax.get_ylim()[1]
    ends.sort(key=lambda e: e[0])
    pos = []
    for e in ends:
        pos.append(max(e[0], pos[-1] + gap) if pos else max(e[0], gap / 3))
    for (last, i, first), y in zip(ends, pos):
        ax.annotate(f"{tr(i['name'])}  {fs.PLAIN(round(first, 1), None)} → {fs.PLAIN(round(last, 1), None)}",
                    (years[-1], last), xytext=(years[-1] + (years[-1] - years[0]) * 0.02, y), textcoords="data",
                    color=i["color"], fontsize=fs.FONT_PT, va="center", annotation_clip=False)
    fig.text(0.1 / width, 1 - 0.04 / height, tr(cfg["figure"]["title"]), fontsize=fs.LETTER_PT, color=fs.INK, va="top")
    if details:
        d = cfg.get("details", {})
        lines = [f"Source: {d.get('source', '')}", f"Statistic: {d.get('statistic', 'area-weighted mean')}",
                 f"Years: {years[0]}–{years[-1]}; smallest coverage {df['coverage'].min():.1%} of the area"]
        fig.text(LEFT_IN / width, 0.36 / height, "\n".join(lines), fontsize=fs.INFO_PT, color=fs.INK_MUTED, va="top")
    return fig


def main():
    parser = argparse.ArgumentParser(description="Yearly series of land use indices over one area.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    df = yearly_means(cfg, load_map_context(cfg))
    out_dir = output_dir(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = cfg["output"]["name"] + aoi_suffix(cfg) + lang_suffix()
    collected, written = {}, []
    for details in passes(cfg):
        written += emit(draw(cfg, df, details), cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name,
               [i["path"] for i in cfg["indices"]])


if __name__ == "__main__":
    main()
