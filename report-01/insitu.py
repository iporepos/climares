"""
insitu.py
---------
Where Brazil is measured: maps of the in-situ databases of the warehouse (INMET, ANA HIDRO-WS1,
CABra, CAMELS-BR) and of the gauged catchments delineated by get-catchments-fast (ANA-Hidro
application, stage 3, work in progress). Each figure has two panels; [figure] content picks one:

  weather            INMET stations, conventional (daily) and automatic (hourly) | country, region
  rain               ANA rain gauges                                             | country, region
  stream             ANA stream gauges: stage and discharge, stage only, discharge only | country, region
  catchments         published catchments (CABra, CAMELS-BR) | those of the other gauges; country
  catchments_region  the same for the gauges of the region
  check              outlets of the new catchments by the result of the area check | country, region

  network            number of stations with data in each year, ANA (rain, stage, discharge) and INMET | country, region

Gauges are matched by ANA code. Only "network" reads the records: it counts the values of every station
and year once, into [cache] dir (insitu_years_<database>.csv), and again when the database changes.
The counts go to the .meta.json ("public"), from which the catalog writes its text and tables.
A published catchment that the stage 3 work replaced is still drawn and counted as published.

Run::

    python insitu.py --config configs/insitu.local.toml [--lang pt] [--svg]
"""

import argparse
import json
import sqlite3
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm
from matplotlib.lines import Line2D

import figstyle as fs
import urban_supply as us
from view_map import (add_common_args, aoi_suffix, emit, frame_extent, get_lang, lang_suffix, load_config, load_map_context,
                      no_redraws, output_dir, passes, save_config_copy, tr, use_style, write_meta)

LABELS = us.LABELS
KEY_IN = 0.25  # band under the panels of a point map, clean version (one row of legend)


# Yearly counts: series name and value expression, by database
YEARLY = {"ana_rain": {"rain": "COALESCE(ppt_daily_ana_revised, ppt_daily_ana_raw)"},
          "ana_stream": {"stage": "COALESCE(h_daily_ana_revised, h_daily_ana_raw)", "discharge": "COALESCE(q_daily_ana_revised, q_daily_ana_raw)"},
          "inmet_daily": {"daily": "COALESCE(ppt_daily_inmet, tas_max_daily_inmet, tas_min_daily_inmet, rhas_mean_daily_inmet)"},
          "inmet_hourly": {"hourly": "COALESCE(ppt_hourly_inmet, tas_hourly_inmet, rhas_hourly_inmet, aps_hourly_inmet)"}}


# DATA
# =======================================================================


def sites(path, crs, region, columns=()):
    """Station points of a database, with in_region."""
    g = gpd.read_file(path, layer="sites", columns=["name", *columns]).to_crs(crs)
    g["in_region"] = g.within(region)
    return g


def counts(g, column=None):
    """Stations in all and in the region, by class of `column`."""
    if column is None:
        return {"all": len(g), "region": int(g.in_region.sum())}
    return {k: counts(g[g[column] == k]) for k in g[column].unique()}


def weather(cfg, crs, region):
    names = {"hourly": "inmet_hourly", "daily": "inmet_daily"}
    parts = [sites(cfg["paths"][p], crs, region).assign(kind=k) for k, p in names.items()]
    return pd.concat(parts, ignore_index=True)


def rain(cfg, crs, region):
    return sites(cfg["paths"]["ana_rain"], crs, region).assign(kind="gauge")


def yearly_counts(cfg, database):
    """Number of values of each station, year and series of a database (cached)."""
    db = Path(cfg["paths"][database])
    folder = (cfg["_config_path"].parent / cfg["cache"]["dir"]).resolve()
    table, meta = folder / f"insitu_years_{database}.csv", folder / f"insitu_years_{database}.meta.json"
    key = {"database": db.name, "bytes": db.stat().st_size, "modified": int(db.stat().st_mtime), "series": YEARLY[database]}
    if not (table.exists() and meta.exists() and json.loads(meta.read_text(encoding="utf-8")) == key):
        print(f"counting the values of every year in {db.name} ...", flush=True)
        columns = ", ".join(f"COUNT({v}) AS {k}" for k, v in YEARLY[database].items())
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            d = pd.read_sql(f"SELECT s.name, r.year, {', '.join('r.' + k for k in YEARLY[database])} FROM (SELECT site_id, "
                            f"CAST(strftime('%Y', datetime, 'unixepoch') AS INTEGER) AS year, {columns} FROM records GROUP BY 1, 2) r "
                            "JOIN sites s ON s.id = r.site_id", con)
        finally:
            con.close()
        folder.mkdir(parents=True, exist_ok=True)
        d.to_csv(table, index=False)
        meta.write_text(json.dumps(key, indent=1), encoding="utf-8")
    return pd.read_csv(table, dtype={"name": str})


def online(cfg, crs, region):
    """Stations with at least one value in each year: one column per series, for the country and the region."""
    out = {"country": {}, "region": {}}
    years = range(cfg["network"]["first_year"], cfg["network"]["last_year"] + 1)
    for database, series in YEARLY.items():
        d = yearly_counts(cfg, database)
        g = sites(cfg["paths"][database], crs, region)
        inside = d["name"].isin(g["name"][g.in_region])
        for k in series:
            for where, part in (("country", d), ("region", d[inside])):
                out[where][k] = part[part[k] > 0].groupby("year").size().reindex(years, fill_value=0)
    return {k: pd.DataFrame(v) for k, v in out.items()}


def stream(cfg, crs, region):
    g = sites(cfg["paths"]["ana_stream"], crs, region, ["d1_count", "d3_count"])
    stage, flow = g.d1_count.fillna(0) > 0, g.d3_count.fillna(0) > 0
    g["kind"] = np.select([stage & flow, stage, flow], ["both", "stage", "flow"], "none")
    return g


def published(cfg, crs):
    """Catchments as published: CABra, and those of CAMELS-BR whose gauge is not in CABra."""
    a, b = (gpd.read_file(cfg["paths"][k], layer="catchments", columns=["name"]).to_crs(crs) for k in ("cabra", "camels"))
    g = pd.concat([a, b[~b["name"].isin(a["name"])]], ignore_index=True)[["name", "geometry"]]
    g["area_km2"] = g.area / 1e6
    return g, set(a["name"]), set(b["name"])


def derived(cfg, crs, known):
    """Catchments of the gauges without a published one, with the result of the area check."""
    g = gpd.read_file(cfg["paths"]["derived"], layer="catchments_stage03",
                      columns=["name", "stage", "status_stage03", "area_geod_km2"]).to_crs(crs)
    total, redone = len(g), int((g["name"].isin(known) & (g.stage != "stage01")).sum())
    g = g[~g["name"].isin(known)].rename(columns={"area_geod_km2": "area_km2"}).reset_index(drop=True)
    status = {"ok": "ok", "probable overestimate": "large", "probable underestimate": "small"}
    g["kind"] = g.status_stage03.map(status).fillna("open")  # no area to compare with, or several parts
    return g, total, redone


# LAYERS
# =======================================================================


def points_layer(points, styles, scale):
    """Classes of points, in the order of [[points.<content>]] (the last on top); returns the layer and its legend."""
    def layer(ax):
        for z, s in enumerate(styles):
            p = points[points.kind == s["kind"]]
            ax.scatter(p.geometry.x, p.geometry.y, s=s["size"] * scale, c=s["color"], edgecolors="white", linewidths=0.15, zorder=4 + z)

    def key(ax):
        handles = [Line2D([], [], ls="", marker="o", ms=3.5, mfc=s["color"], mec="white", mew=0.15) for s in styles]
        fs.below_legend(ax, handles, [tr(s["label"]) for s in styles], None)
    return layer, key


def region_line(ax, region, color, tolerance):
    """Outline of the region above everything else, in the colour of this catalog; the window is kept."""
    window = ax.get_xlim(), ax.get_ylim()
    gpd.GeoSeries([region]).simplify(tolerance).boundary.plot(ax=ax, color=color, linewidth=0.7, zorder=9)
    ax.set_xlim(window[0])
    ax.set_ylim(window[1])
    us.no_axis_names(ax)


def note(points, styles, inside):
    p = points[points.in_region] if inside else points
    return "; ".join(f"{tr(s['label'])}: {(p.kind == s['kind']).sum():,}" for s in styles)


def network_figure(details, cfg, table, titles):
    """Two rows (ANA, INMET), two columns (country, region)."""
    width = fs.WIDTH_DOUBLE_MM * fs.MM
    left, gap, right, title, h, key, notes = 0.46, 0.5, 0.06, 0.2, 1.5, 0.45, 0.3 if details else 0
    w = (width - left - gap - right) / 2
    height = 2 * (title + h + key) + notes
    fig = plt.figure(figsize=(width, height))
    for row, (group, styles) in enumerate((k, cfg["network"][k]) for k in ("ana", "inmet")):
        bottom = notes + key + (1 - row) * (h + key + title)
        for col, where in enumerate(("country", "region")):
            ax = fig.add_axes([(left + col * (w + gap)) / width, bottom / height, w / width, h / height])
            for s in styles:
                y = table[where][s["series"]]
                y = y[y.index >= y[y > 0].index.min()]
                ax.plot(y.index, y, color=s["color"], lw=1.1, label=tr(s["label"]))
            ax.set_xlim(table[where].index[0] - 1, table[where].index[-1] + 1)
            ax.set_ylim(0)
            ax.yaxis.set_major_formatter(fs.PLAIN)
            fs.style_axes(ax)
            fs.panel_title(ax, "abcd"[2 * row + col], LABELS(f"network_{group}", place=titles[col]))
            if col == 0:
                ax.set_ylabel(LABELS("network_y"), labelpad=2)
                handles, names = ax.get_legend_handles_labels()
        fig.legend(handles, names, loc="center", bbox_to_anchor=(0.5, (bottom - 0.28) / height), ncol=len(names), frameon=False,
                   labelcolor=fs.INK, handlelength=1.4, columnspacing=1.6)
    if details:
        fig.text(0, 0.03 / height, f"Source: {cfg['details']['network']}\nStatistic: stations with at least one value in the year",
                 color=fs.INK_MUTED, fontsize=fs.INFO_PT, ha="left", va="bottom")
    return fig


def main():
    parser = argparse.ArgumentParser(description="In-situ databases: stations and gauged catchments.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = us.CFG = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    content, crs = cfg["figure"]["content"], cfg["view"]["crs"]
    region = us.load_region(cfg, crs)
    zoom = frame_extent({"pad": cfg["region"]["pad"]}, crs, region)
    country, region_name = LABELS("country"), tr(cfg["region"]["name"])
    used, outlines = [], content.startswith("catchments")

    if content == "network":
        used, table = list(YEARLY), online(cfg, crs, region)
        public = {"first_year": cfg["network"]["first_year"], "last_year": cfg["network"]["last_year"],
                  "peak": {w: {k: {"year": int(v.idxmax()), "stations": int(v.max()), "last": int(v.iloc[-1])} for k, v in d.items()}
                           for w, d in table.items()}}
    elif content in ("weather", "rain", "stream"):
        points = {"weather": weather, "rain": rain, "stream": stream}[content](cfg, crs, region)
        used = {"weather": ["inmet_daily", "inmet_hourly"], "rain": ["ana_rain"], "stream": ["ana_stream"]}[content]
        public = {"kinds": counts(points, "kind")}
        if content == "rain":
            other = sites(cfg["paths"]["camels_rain"], crs, region)
            public |= {"camels": counts(other), "shared": len(set(points["name"]) & set(other["name"]))}
            used.append("camels_rain")
        if content == "stream":
            for k in ("cabra", "camels"):
                other = sites(cfg["paths"][k], crs, region)
                public[k] = {**counts(other), "shared": len(set(points["name"]) & set(other["name"]))}
            net = gpd.read_file(cfg["paths"]["network"], ignore_geometry=True, columns=["CodigoEstacao", "TipoEstacao", "MedicaoQA"])
            net = net[net.TipoEstacao == "Fluviométrica"]
            rest = net[~net.CodigoEstacao.astype(int).isin(points["name"].astype(int))]
            public["network"] = {"stream": len(net), "without_series": len(rest), "quality": int((rest.MedicaoQA == "Sim").sum())}
            used += ["cabra", "camels", "network"]
    else:
        used = ["cabra", "camels", "derived", "ana_stream"]
        gauges = stream(cfg, crs, region)
        old, cabra, camels = published(cfg, crs)
        new, total, redone = derived(cfg, crs, cabra | camels)
        places = gauges.set_index("name")
        for g in (old, new):
            g["in_region"] = g["name"].map(places.in_region).fillna(False).astype(bool)
            g["gauge"] = g["name"].map(places.kind)
        public = {"published": {**counts(old), "cabra": len(cabra), "camels": len(camels), "both": len(cabra & camels)},
                  "new": counts(new), "new_gauge": counts(new, "gauge"), "check": counts(new, "kind"),
                  "total": total, "redone": redone, "gauges": counts(gauges),
                  "median_km2": {"published": float(old.area_km2.median()), "new": float(new.area_km2.median())},
                  "below_100_km2": {"published": int((old.area_km2 < 100).sum()), "new": int((new.area_km2 < 100).sum())}}
        if content == "check":
            points = new.set_geometry(gpd.GeoSeries(new["name"].map(places.geometry), crs=crs))

    if content == "network":
        maps = ()
    elif not outlines:
        styles = cfg["points"][content]
        layers = [points_layer(points, styles, k) for k in (1, cfg["points"]["region_scale"])]
        titles = (LABELS(f"{content}_title"), region_name)
        notes = [note(points, styles, k) for k in (False, True)]
        maps = ("country", "region")
    else:
        local = content == "catchments_region"
        parts = [g[g.in_region] if local else g for g in (old, new)]
        s = cfg["catchments"]
        norm = LogNorm(s["min_km2"], max(g.area_km2.max() for g in parts))
        layers = [us.outlines_layer(g, s, norm, 200 if local else 2000) for g in parts]
        titles = (LABELS("published_title"), LABELS("new_title"))
        notes = [f"{len(g):,} catchments, {g.area_km2.min():.1f} to {g.area_km2.max():,.0f} km², median {g.area_km2.median():,.0f} km²"
                 for g in parts]
        maps = ("region", "region") if local else ("country", "country")
    c = cfg["colors"]
    cfg["colors"] = {**c, "land": c["dark_land"], "home": c["dark_home"]} if outlines else c
    ctx = load_map_context({**cfg, "region": {}}) if "country" in maps else None
    base = us.detailed_base(cfg, crs, zoom) if "region" in maps else None

    def draw_all(details):
        if content == "network":
            return network_figure(details, cfg, table, (country, tr(cfg["region"]["short"])))
        fig, axes = fs.fig_two_maps(details, below_details_in=us.BELOW_IN[True], below_clean_in=us.BELOW_IN[False] if outlines else KEY_IN)
        no_redraws(fig)
        for ax, kind, (layer, key), letter, title, text in zip(axes, maps, layers, "ab", titles, notes):
            if kind == "country":
                us.country_map(ax, cfg, ctx, None, layer)
            else:
                us.region_map(ax, cfg, crs, zoom, base, None, layer, cfg["region"]["graticule_step"])
            region_line(ax, region, c["region"], 2000 if kind == "country" else 500)
            key(ax)
            fs.panel_title(ax, letter, title)
            if details:
                fs.info(ax, f"Source: {cfg['details'][content]}\n{text}")
        fs.boundary_key(axes[0], ((tr(cfg["region"]["short"]), c["region"], 0.7), (country, fs.HOME_LINE, fs.BORDER_PT)))
        return fig

    out_dir = output_dir(cfg)
    name = cfg["output"]["name"] + aoi_suffix(cfg) + lang_suffix()
    collected, written = {}, []
    for details in passes(cfg):
        written += emit(draw_all(details), cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name, [cfg["paths"][k] for k in used], public)


if __name__ == "__main__":
    main()
