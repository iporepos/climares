"""
rain_grids.py
-------------
Rain of gridded products over a study region, one map per panel (product and date), all on the same
colour scale. [figure] content picks the panels: "days" (a sequence of days of one product) or "month"
(one month of several products, after the totals measured at the stations).

A panel with `stations` has the month's total of each station as a point. Only stations with at least
[sets.<content>] min_share of the values of the month count: a sum with gaps reads as low rain.

The mean on each colour bar is that of the same area in every panel: the part of the region inside the
home country, which is all that a national product such as BR-DWGD covers. Means and largest cells of
that area go to the .meta.json ("public").

Run::

    python rain_grids.py --config configs/rain_grids.local.toml [--lang pt] [--svg]
"""

import argparse
import sqlite3
import textwrap
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from matplotlib.lines import Line2D

import figstyle as fs
import urban_supply as us
from insitu import region_line
from view_map import (add_common_args, aoi_suffix, area_mean, build_color, colorbar_and_mean, emit, frame_extent, get_lang,
                      lang_suffix, load_config, no_redraws, output_dir, passes, read_source, save_config_copy, tr, use_style, write_meta)


def largest(data, X, Y, geom):
    """Largest cell whose centre lies in geom."""
    cx, cy = (X[:-1, :-1] + X[1:, 1:]) / 2, (Y[:-1, :-1] + Y[1:, 1:]) / 2
    return float(np.ma.masked_where(~shapely.contains_xy(geom, cx, cy), data).max())


def station_totals(cfg, key, month, crs, extent, min_share):
    """Total (mm) of the month at each station of the window, from a database of records."""
    s = cfg["stations"][key]
    db = cfg["paths"][s["file"]]
    g = gpd.read_file(db, layer="sites", columns=["name"]).to_crs(crs).cx[extent[0]:extent[1], extent[2]:extent[3]]
    first = pd.Timestamp(month)
    end = first + pd.offsets.MonthBegin(1)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        scale = {r[0] for r in con.execute(f"SELECT scale FROM specs WHERE LOWER(name) IN ({', '.join('?' * len(s['specs']))})", s["specs"])}
        if len(scale) != 1:
            raise SystemExit(f"{key}: expected one scale for {s['specs']}, found {scale}")
        ids = pd.read_sql("SELECT id, name FROM sites", con)
        ids = ids[ids["name"].isin(g["name"])]
        value = f"COALESCE({', '.join(s['specs'])}, NULL)"
        d = pd.read_sql(f"SELECT site_id AS id, COUNT({value}) AS n, SUM({value}) AS total FROM records WHERE site_id IN "
                        f"({', '.join(map(str, ids.id))}) AND datetime >= {int(first.timestamp())} AND datetime < {int(end.timestamp())} GROUP BY 1", con)
    finally:
        con.close()
    expected = (end - first) / pd.Timedelta(s["step"])
    d = d[d.n >= min_share * expected].merge(ids, on="id")
    return g.merge(d.assign(total=d.total / scale.pop())[["name", "total"]], on="name")


def main():
    parser = argparse.ArgumentParser(description="Rain of gridded products over a region.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = us.CFG = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    crs, f = cfg["view"]["crs"], cfg["sets"][cfg["figure"]["content"]]
    region = us.load_region(cfg, crs)
    extent = frame_extent({"pad": cfg["region"]["pad"]}, crs, region)
    base = {**us.detailed_base(cfg, crs, extent), "widths": []}  # no river lines over the data
    common = region.intersection(base["home"].union_all())

    panels = []
    for p in f["panels"]:
        if "stations" in p:
            points = {k: station_totals(cfg, k, p["date"], crs, extent, f["min_share"]) for k in p["stations"]}
            inside = {k: g[g.within(common)] for k, g in points.items()}
            totals = pd.concat([g.total for g in inside.values()])
            panels.append({"points": points, "title": tr(f["title"]).format(
                name=tr(p["name"]), date=date.fromisoformat(p["date"]).strftime(tr(f["date_format"]))),
                "source": p["source"], "public": {"product": "stations", "date": p["date"], "stations": {k: len(g) for k, g in inside.items()},
                                                  "median": float(totals.median()), "min": float(totals.min()), "max": float(totals.max())}})
            print(panels[-1]["public"])
            continue
        product = cfg["products"][p["product"]]
        product = {**product, "path": cfg["paths"][product["file"]]}
        raster = {"path": product["path"], "variable": product.get("variable", ""), "time": p["date"] if product["dated"] else "", "scale": 1}
        data, info = read_source(raster, crs, extent)
        if info["time"] and f"{info['time']:%Y-%m-%d}" != p["date"]:
            raise SystemExit(f"{p['product']}: no time step {p['date']} (closest {info['time']:%Y-%m-%d})")
        stats = area_mean(data, info["X"], info["Y"], common)
        day = date.fromisoformat(p["date"])
        panels.append({"product": product, "data": data, "info": info, "title": tr(f["title"]).format(
            name=tr(product["name"]), date=day.strftime(tr(f["date_format"]))),
            "public": {"product": p["product"], "date": p["date"], "mean": stats["mean"], "coverage": stats["coverage"],
                       "max": largest(data, info["X"], info["Y"], common)}})
        print(panels[-1]["public"])

    def draw_all(details):
        ncols = f["columns"]
        fig, places = fs.grid_layout(len(panels), ncols, title_in=0.2, below_in=(0.72 if ncols < 3 else 0.92) if details else 0.46, gap_in=0.12 if ncols < 3 else 0.08, left_in=0.03, right_in=0.03)
        no_redraws(fig)
        for k, (p, place) in enumerate(zip(panels, places)):
            ax = fig.add_axes(place)
            data, info = p.get("data", np.ma.array([0.0])), p.get("info")
            cmap, norm, symmetric = build_color(f["style"], data, "", 1)[:3]

            def layer(ax):
                for key, g in p.get("points", {}).items():
                    g, s = g.sort_values("total"), cfg["stations"][key]  # the wettest on top
                    ax.scatter(g.geometry.x, g.geometry.y, c=g.total, cmap=cmap, norm=norm, marker=s["marker"], s=s["size"],
                               edgecolors=fs.INK, linewidths=0.25, zorder=5 + s["order"])
                if "points" not in p:
                    ax.pcolormesh(info["X"], info["Y"], data, cmap=cmap, norm=norm, shading="flat", rasterized=True, zorder=1.5)

            us.region_map(ax, cfg, crs, extent, base, None, layer, cfg["region"]["graticule_step"])
            region_line(ax, region, cfg["colors"]["region"], 500)
            colorbar_and_mean(ax, cfg["view"], {"style": {**f["style"], "region_mean": "points" not in p}, "colorbar_title": tr(f["unit"])}, data, info, cmap, norm,
                              symmetric, common, cfg["colors"]["region"], crs, extent)
            fs.panel_title(ax, "abcdefgh"[k], p["title"])
            entries = []  # key: station markers in their panel, boundaries in the first map of a grid
            for key in p.get("points", {}):
                s = cfg["stations"][key]
                if tr(s["name"]) not in [name for name, _ in entries]:
                    entries.append((tr(s["name"]), Line2D([], [], ls="", marker=s["marker"], ms=3.5, mfc="white", mec=fs.INK, mew=0.4)))
            if k == next(n for n, q in enumerate(panels) if "points" not in q):
                entries += [(tr(cfg["region"]["short"]), Line2D([], [], color=cfg["colors"]["region"], lw=0.7)),
                            (tr(cfg["labels"]["country"]), Line2D([], [], color=fs.HOME_LINE, lw=fs.BORDER_PT))]
            if entries:
                ax.legend([h for _, h in entries], [name for name, _ in entries], loc="lower right", bbox_to_anchor=(0.99, 0.06),
                          frameon=False, labelcolor=fs.INK, fontsize=fs.KEY_PT, handlelength=1.6 if ncols < 3 else 1.0, handletextpad=0.5)
            if details:
                s = p["public"]
                if "points" in p:
                    lines = [f"Source: {p['source']}", f"Region in the country: {sum(s['stations'].values())} stations, "
                             f"median {s['median']:.0f} mm, largest {s['max']:.0f} mm"]
                else:
                    lines = [f"Source: {p['product']['source']}", f"Region in the country: mean {s['mean']:.0f} mm, largest cell {s['max']:.0f} mm"]
                fs.info(ax, "\n".join(textwrap.fill(x, 180 // ncols) for x in lines))
        return fig

    out_dir = output_dir(cfg)
    name = cfg["output"]["name"] + aoi_suffix(cfg) + lang_suffix()
    collected, written = {}, []
    for details in passes(cfg):
        written += emit(draw_all(details), cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name,
               sorted({p["product"]["path"] for p in panels if "product" in p} | {
                   cfg["paths"][cfg["stations"][k]["file"]] for p in panels for k in p.get("points", {})}), {"panels": [p["public"] for p in panels]})


if __name__ == "__main__":
    main()
