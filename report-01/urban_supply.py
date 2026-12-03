"""
urban_supply.py
---------------
Where the water of the cities comes from: figures of the Atlas Águas database (ANA 2021, T2
GeoPackage), each with two square panels. [figure] content picks one:

  intakes      surface intakes by the urban population they serve | a: country, b: region
  catchments   outlines of the contributing area of each intake (its catchment and the areas
               transferred into it), coloured and thickened by area | a: country, b: region
  dependency   people who depend on each cell: the population of each intake spread evenly over
               its contributing area, then summed | a: country, b: region
  cities       a: provisioning area against urban population of every municipality supplied by
               surface water, the chosen cities named; b: their provisioning areas in the region
  city         the same for one city ([figure] city); b: zoom on its own provisioning area

The population of a supply system is split equally among its surface intakes and summed over the
systems an intake feeds: nobody is counted twice. The provisioning area of a municipality is the
union of the contributing areas of its intakes, as stored in the database.

The first three read the intakes, contributing areas and dependency raster made by
methods/urban-dependency/urban_dependency.py ([supply]); run it before.

Run::

    python urban_supply.py --config configs/urban_supply.local.toml [--lang pt] [--svg]
"""

import argparse
import json
import math
import sqlite3
import unicodedata
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from matplotlib.colors import LogNorm
from matplotlib.legend_handler import HandlerBase
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, LogLocator, NullLocator
from shapely.geometry import Point, box

import figstyle as fs
from view_map import (add_common_args, aoi_suffix, dec, emit, frame_extent, get_lang, graticule_fmt, lang_suffix,
                      load_config, load_map_context, no_redraws, output_dir, passes, read_layer, save_config_copy, tr,
                      use_style, write_meta)

BELOW_IN = {True: 0.95, False: 0.47}  # band under the panels: details / clean
SURFACE = "Superficial"
BAR_EM = 4.0  # length of the scale bar and of the other legend handles, in legend font sizes
BAR_KM = [a * 10 ** k for k in range(-1, 4) for a in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9)]


# DATA
# =======================================================================


def query(db, sql, params=()):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, con, params=params)
    finally:
        con.close()


def load_supply(cfg, crs):
    """Intakes, contributing areas and path of the raster, made by methods/urban-dependency."""
    base = cfg["_config_path"].parent
    layers, raster = ((base / cfg["supply"][k]).resolve() for k in ("layers", "raster"))
    meta = layers.with_suffix(".meta.json")
    if not (layers.exists() and raster.exists() and meta.exists()):
        raise SystemExit(f"[supply] files not found ({layers.parent}): run methods/urban-dependency/urban_dependency.py first")
    key = json.loads(meta.read_text(encoding="utf-8"))["key"]
    if key["year"] != cfg["figure"]["year"] or key["crs"] != crs:
        raise SystemExit(f"[supply] files are of {key['year']}, projection {key['crs']}: not those of this config")
    return gpd.read_file(layers, layer="intakes"), gpd.read_file(layers, layer="areas"), raster, key["cell_m"]


def load_region(cfg, crs):
    """Study region: union of [region] layers (200 m closing, so slivers between them vanish)."""
    parts = pd.concat([read_layer(lay, crs)[["geometry"]] for lay in cfg["region"]["layers"]])
    return parts.make_valid().buffer(200).union_all().buffer(-200)


def load_municipios(cfg, crs, region):
    """Municipalities supplied by surface water: provisioning area, urban population, in the region or not."""
    db = cfg["paths"]["atlas"]
    m = gpd.read_file(db, layer="provisioning_areas").to_crs(crs)
    m = m[(m.n_intakes_surface > 0) & (m.area_km2 > 0)]
    m = m.merge(query(db, "SELECT municipio_code, population_urban FROM municipios_indicators WHERE year = ?",
                      (cfg["figure"]["year"],)), on="municipio_code")
    m = m[m.population_urban > 0].reset_index(drop=True)
    seats = gpd.read_file(db, layer="municipios")[["municipio_code", "unidade_alias", "geometry"]].to_crs(crs)
    seats["in_region"] = seats.representative_point().within(region)
    m = m.merge(seats.drop(columns="geometry"), on="municipio_code")
    m["m2_per_inhabitant"] = m.area_km2 * 1e6 / m.population_urban
    return m


def chosen_cities(cfg, muni):
    """The [[cities]] with their data, numbered from the largest to the smallest."""
    opts = {c["code"]: c for c in cfg["cities"]}
    missing = set(opts) - set(muni.municipio_code)
    if missing:
        raise SystemExit(f"[[cities]] without surface supply in the database: {', '.join(sorted(missing))}")
    d = muni[muni.municipio_code.isin(opts)].sort_values("population_urban", ascending=False).reset_index(drop=True)
    d["number"] = d.index + 1
    d["place"] = [opts[c].get("label", "right") for c in d.municipio_code]
    return d


def city_intakes(db, code, crs):
    codes = query(db, "SELECT DISTINCT intake_code FROM provisioning_links WHERE municipio_code = ?", (code,)).intake_code
    g = gpd.read_file(db, layer="intakes", where="intake_code IN ({})".format(", ".join(f"'{c}'" for c in codes)))
    g = g[g.intake_type == SURFACE].to_crs(crs)
    return g.set_geometry(g.geometry.centroid)


# MAPS
# =======================================================================


def detailed_base(cfg, crs, extent):
    """Basemap of a regional window: countries, states and water bodies (IBGE), rivers (HydroRIVERS)."""
    z = cfg["detail"]
    frame = gpd.GeoSeries([box(extent[0], extent[2], extent[1], extent[3])], crs=crs)
    side_km = (extent[1] - extent[0]) / 1000
    bbox = tuple(frame.buffer(side_km * 10).to_crs(4674).total_bounds)
    level = next(v for v in z["rivers"] if side_km <= v["up_to_km"])
    widths = list(zip(level["upland_km2"], level["width_pt"]))
    tol = side_km * 1000 / 4000

    def read(lay, **kw):
        g = gpd.read_file(lay["path"], layer=lay.get("layer"), bbox=bbox, **kw).to_crs(crs)
        g = g.set_geometry(g.make_valid())
        return g.set_geometry(g.simplify(tol))

    countries = read(z["countries"])
    home = countries["sigla"] == z["home"]
    water = read(z["water"])
    return {"countries": countries, "home": countries[home], "states": read(z["states"]),
            "water": water[water.area > (side_km * 1000 / 500) ** 2],  # smaller ones are dots in print
            "rivers": read(z["river_lines"], where=f"UPLAND_SKM >= {widths[0][0]}", columns=["UPLAND_SKM"]), "widths": widths}


def detailed_under(ax, b, colors):
    ax.set_facecolor(fs.OCEAN)
    b["countries"].plot(ax=ax, color=colors["land"], edgecolor="none")
    b["home"].plot(ax=ax, color=colors["home"], edgecolor="none")


def detailed_over(ax, b, extent, region=None, z=2.5):
    b["states"].boundary.plot(ax=ax, color="white", linewidth=0.4, alpha=0.9, zorder=z - 0.05)
    for k, (skm, lw) in enumerate(b["widths"]):
        top = b["widths"][k + 1][0] if k + 1 < len(b["widths"]) else np.inf
        r = b["rivers"][(b["rivers"].UPLAND_SKM >= skm) & (b["rivers"].UPLAND_SKM < top)]
        if len(r):
            r.plot(ax=ax, color=fs.WATER, linewidth=lw, zorder=z)
    if len(b["water"]):
        b["water"].plot(ax=ax, color=fs.WATER, edgecolor="none", zorder=z)
    b["countries"].boundary.plot(ax=ax, color=fs.COAST_LINE, linewidth=fs.BORDER_PT, zorder=z)
    b["home"].boundary.plot(ax=ax, color=fs.HOME_LINE, linewidth=fs.BORDER_PT, zorder=z + 0.05)
    if region is not None:
        gpd.GeoSeries([region]).simplify(500).boundary.plot(ax=ax, color=fs.REGION_LINE, linewidth=0.7, zorder=z + 2)
    ax.set_xlim(*extent[:2])
    ax.set_ylim(*extent[2:])
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])


def no_axis_names(ax):
    """Remove the axis names (Easting, Northing) that geopandas writes."""
    ax.set_xlabel("")
    ax.set_ylabel("")


def land_colors(cfg):
    """Fills of the neighbours and of the country: dark under coloured outlines, light under the rest."""
    c = cfg["colors"]
    dark = cfg["figure"]["content"] in ("catchments", "cities", "city")
    return {"land": c["dark_land"], "home": c["dark_home"]} if dark else c


def country_map(ax, cfg, ctx, region, layer):
    crs, _, extent, base = ctx
    colors = land_colors(cfg)
    fs.draw_base(ax, base, colors["land"], colors["home"])
    layer(ax)
    fs.unit_borders(ax, base)
    fs.draw_top(ax, {**base, "extent": extent}, region)
    no_axis_names(ax)
    fs.frame_ticks(ax, crs, cfg["view"]["graticule_step"], fmt=graticule_fmt)


def region_map(ax, cfg, crs, extent, base, region, layer, step):
    detailed_under(ax, base, land_colors(cfg))
    layer(ax)
    detailed_over(ax, base, extent, region)
    no_axis_names(ax)
    fs.frame_ticks(ax, crs, step, fmt=graticule_fmt)


def graticule_step(extent):
    """At most five lines across the window."""
    span = (extent[1] - extent[0]) / 111e3
    return next(s for s in (0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10) if span / s <= 5)


def count(v):
    """Round label: 100, 10 k, 1 M (pt: 10 mil, 1 mi)."""
    k, m = LABELS("units")
    return dec(f"{v / 1e6:g} {m}" if v >= 1e6 else f"{v / 1e3:g} {k}" if v >= 1e3 else f"{v:g}")


def exact(v):
    """Value of a city: 5.2, 152, 85 403 (thin spaces)."""
    return dec(f"{v:.1f}") if v < 10 else f"{v:,.0f}".replace(",", "\u2009")


def LABELS(key, **fields):
    """A text of [labels] in the current language."""
    text = tr(CFG["labels"][key])
    return text.format(**fields) if fields else text


def log_bar(ax, cmap, norm, title, extend="neither"):
    cb = fs.colorbar(ax, cmap, norm, title=title, extend=extend)
    cb.ax.xaxis.set_major_locator(LogLocator())
    cb.ax.xaxis.set_minor_locator(NullLocator())
    cb.ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: count(v)))
    return cb


def intakes_layer(points, s, scale):
    """Classes by population served, large on top; returns the layer and its legend."""
    edges, colors = s["edges"], [fs.CLASS_COLORS[k] for k in (0, 2, 3, 5)]
    cls = np.digitize(points.population_served, edges)

    def layer(ax):
        for k, c in enumerate(colors):
            p = points[cls == k]
            ax.scatter(p.geometry.x, p.geometry.y, s=s["sizes"][k] * scale, c=c, edgecolors="white", linewidths=0.15, zorder=4 + k)

    def key(ax):
        names = [f"< {count(edges[0])}", *(f"{count(a)}–{count(b)}" for a, b in zip(edges, edges[1:])), f"≥ {count(edges[-1])}"]
        handles = [Line2D([], [], ls="", marker="o", ms=max(s["sizes"][k] * scale, 3) ** 0.5, mfc=c, mec="white", mew=0.15)
                   for k, c in enumerate(colors)]
        fs.below_legend(ax, handles, names, LABELS("intakes_key"))
    return layer, key


def outlines_layer(areas, s, norm, tolerance):
    """Outlines, large first: colour and width grow with the area."""
    d = areas.sort_values("area_km2", ascending=False)
    t = np.clip(norm(d.area_km2.to_numpy()), 0, 1)
    lw0, lw1 = s["widths_pt"]
    lines = d.boundary.simplify(tolerance)

    def layer(ax):
        lines.plot(ax=ax, color=plt.get_cmap(s["cmap"])(t), linewidth=lw0 + (lw1 - lw0) * t, zorder=3)
    return layer, lambda ax: log_bar(ax, plt.get_cmap(s["cmap"]), norm, LABELS("catchments_key"), "min")


def people_layer(path, s, extent, smooth):
    """Cells of the dependency raster; the scale ends at the largest value in the window."""
    with rasterio.open(path) as src:
        a, b, res = src.read(1, masked=True), src.bounds, src.res[0]
    c0, c1 = (int(np.clip((x - b.left) / res, 0, a.shape[1])) for x in extent[:2])
    r0, r1 = (int(np.clip((b.top - y) / res, 0, a.shape[0])) for y in extent[:1:-1])
    norm = LogNorm(s["min"], a[r0:r1, c0:c1].max())
    how = {"interpolation": "antialiased", "interpolation_stage": "rgba"} if smooth else {"interpolation": "nearest"}

    def layer(ax):
        ax.imshow(a, extent=(b.left, b.right, b.bottom, b.top), cmap=fs.PLASMA, norm=norm, zorder=2, **how)
    return layer, lambda ax: log_bar(ax, fs.PLASMA, norm, LABELS("dependency_key"), "min"), norm.vmax


# SCATTER
# =======================================================================


PLACES = {"right": (1, 0, "left", "center"), "left": (-1, 0, "right", "center"),
          "above": (0, 1, "center", "bottom"), "below": (0, -1, "center", "top"),
          "above-left": (-0.6, 0.6, "right", "bottom")}


def scatter(ax, cfg, muni, cities, norm, named):
    """Provisioning area against urban population; `named`: the one city in focus, else all are named."""
    s = cfg["scatter"]
    for part, color, size, z in ((muni[~muni.in_region], s["country_color"], 2, 3), (muni[muni.in_region], s["region_color"], 5, 4)):
        ax.scatter(part.population_urban, part.area_km2, s=size, c=color, linewidths=0, zorder=z)
    ax.set_xscale("log")
    ax.set_yscale("log")
    x0, x1 = muni.population_urban.min() / 2, muni.population_urban.max() * 2
    y0, y1 = muni.area_km2.min() / 2, muni.area_km2.max() * 2
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    for line in s["per_inhabitant"]:
        k = line["m2"] / 1e6
        ax.plot([x0, x1], [x0 * k, x1 * k], color=fs.INK_MUTED, lw=0.5, ls=(0, (4, 3)), zorder=2.5)
        xe = min(x1, y1 / k) / 1.6
        (ax0, ay0), (ax1, ay1) = ax.transData.transform([(xe, xe * k), (xe * 10, xe * 10 * k)])
        ax.text(xe, xe * k, LABELS("per_inhabitant", amount=line["label"]), color=fs.INK_MUTED, fontsize=fs.INFO_PT,
                rotation=np.degrees(np.arctan2(ay1 - ay0, ax1 - ax0)), rotation_mode="anchor", ha="right", va="bottom",
                zorder=5, path_effects=fs.halo())
    cmap = plt.get_cmap(cfg["catchments"]["cmap"])
    for c in cities.itertuples():
        focus = named is None or c.municipio_code == named
        size = 26 if focus else 11
        ax.scatter(c.population_urban, c.area_km2, s=size, color=cmap(norm(c.area_km2)) if focus else s["others_color"],
                   edgecolors=fs.INK if focus else "white", linewidths=0.5 if focus else 0.3, zorder=7 if focus else 6)
        if focus:
            dx, dy, ha, va = PLACES[c.place]
            r = size ** 0.5 / 2 + 2
            text = c.municipio_name if named is None else \
                f"{c.municipio_name}\n{LABELS('city_values', people=exact(c.population_urban), area=exact(c.area_km2))}"
            ax.annotate(text, (c.population_urban, c.area_km2), xytext=(dx * r, dy * r), textcoords="offset points", ha=ha,
                        va=va, fontsize=fs.KEY_PT, color=fs.INK, zorder=8, path_effects=fs.halo(), linespacing=1.15)
    fs.style_axes(ax)
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_formatter(FuncFormatter(lambda v, _: count(v)))
        axis.set_minor_locator(NullLocator())
    ax.set_xlabel(LABELS("urban_population"), labelpad=1.5)
    ax.set_ylabel(LABELS("provisioning_area"), labelpad=1.5)
    dot = dict(ls="", marker="o", mec="none")
    handles = [Line2D([], [], mfc=s["country_color"], ms=2.5, **dot), Line2D([], [], mfc=s["region_color"], ms=3, **dot)]
    names = [LABELS("other_municipalities"), LABELS("region_municipalities")]
    if named is not None:
        handles.append(Line2D([], [], mfc=s["others_color"], ms=3.5, **dot))
        names.append(LABELS("other_cities"))
    ax.legend(handles, names, loc="upper center", bbox_to_anchor=(0.5, -0.115), ncol=len(names), frameon=False,
              labelcolor=fs.INK, fontsize=fs.KEY_PT, handletextpad=0.2, columnspacing=1.0, borderaxespad=0)


class ScaleBar:
    """Legend handle: a bar with a tick up at each end, as long as the handle."""


class ScaleBarHandler(HandlerBase):
    def create_artists(self, legend, handle, x0, y0, width, height, fontsize, trans):
        low, up = y0 + 0.1 * height, y0 + 0.75 * height
        return [Line2D([x0, x0, x0 + width, x0 + width], [up, low, low, up], color=fs.INK, lw=0.7, transform=trans,
                       solid_capstyle="butt", solid_joinstyle="miter")]


def bar_share():
    """Length of the scale bar as a share of the map side."""
    return BAR_EM * fs.KEY_PT / 72 / square_in()


def round_bar(extent):
    """The window widened (or cut by at most 3 %, less than its margin) until the scale bar, of constant
    printed length, is a round number of km."""
    side = extent[1] - extent[0]
    km = next(v for v in BAR_KM if v >= side / 1000 * bar_share() * 0.97)
    half = km * 1000 / bar_share() / 2
    cx, cy = (extent[0] + extent[1]) / 2, (extent[2] + extent[3]) / 2
    return cx - half, cx + half, cy - half, cy + half


def map_legend(ax, extent, handles, names, loc):
    """Legend inside the map, the scale bar last."""
    km = (extent[1] - extent[0]) / 1000 * bar_share()
    ax.legend([*handles, ScaleBar()], [*names, dec(f"{round(km, 3):g} km")], handler_map={ScaleBar: ScaleBarHandler()}, loc=loc,
              borderaxespad=1.6, frameon=True, facecolor="white", edgecolor="none", framealpha=0.85, labelcolor=fs.INK,
              fontsize=fs.KEY_PT, handlelength=BAR_EM).set_zorder(10)


def areas_map(ax, cfg, crs, extent, base, region, muni, cities, norm, intakes, named):
    """Provisioning areas in the window: all outlines grey, the chosen ones coloured by their size."""
    cmap = plt.get_cmap(cfg["catchments"]["cmap"])
    tol = (extent[1] - extent[0]) / 3000
    near = muni.cx[extent[0]:extent[1], extent[2]:extent[3]]
    focus = cities if named is None else cities[cities.municipio_code == named]

    def layer(ax):
        if named is not None:
            gpd.GeoSeries(focus.geometry).plot(ax=ax, color=cmap(norm(focus.area_km2.iloc[0])), alpha=0.25, zorder=2)
        near.boundary.simplify(tol).plot(ax=ax, color=cfg["scatter"]["outline_color"], linewidth=0.25, zorder=2.2)
        for c in focus.sort_values("area_km2", ascending=False).itertuples():  # small areas on top
            gpd.GeoSeries([c.geometry]).boundary.simplify(tol).plot(ax=ax, color=cmap(norm(c.area_km2)), linewidth=0.9, zorder=5,
                                                                    path_effects=fs.halo(1.9))
    region_map(ax, cfg, crs, extent, base, region if named is None else None, layer, graticule_step(extent))
    if named is None:
        map_legend(ax, extent, [Line2D([], [], color=fs.REGION_LINE, lw=0.7), Line2D([], [], color=cfg["scatter"]["outline_color"], lw=0.4)],
                   [tr(cfg["region"]["short"]), LABELS("other_areas")], "lower right")
        for c in focus.itertuples():
            p = intakes[c.municipio_code].geometry.union_all().centroid
            ax.scatter(p.x, p.y, s=26, color=cmap(norm(c.area_km2)), edgecolors=fs.INK, linewidths=0.5, zorder=8)
            dx, dy, ha, va = PLACES[MAP_PLACES.get(c.municipio_code, "right")]
            ax.annotate(c.municipio_name, (p.x, p.y), xytext=(dx * 4.5, dy * 4.5), textcoords="offset points", ha=ha, va=va,
                        fontsize=fs.KEY_PT, color=fs.INK, zorder=9, path_effects=fs.halo())
    else:
        p = intakes[named].geometry
        ax.scatter(p.x, p.y, s=9, color=cfg["scatter"]["intake_color"], edgecolors="white", linewidths=0.4, zorder=8)
        handles = [Line2D([], [], color=cmap(norm(focus.area_km2.iloc[0])), lw=0.9),
                   Line2D([], [], color=cfg["scatter"]["outline_color"], lw=0.4),
                   Line2D([], [], ls="", marker="o", ms=3, mfc=cfg["scatter"]["intake_color"], mec="white", mew=0.4)]
        corners = {"lower right": (1, 2), "lower left": (0, 2), "upper right": (1, 3), "upper left": (0, 3)}
        far = max(corners, key=lambda k: focus.geometry.iloc[0].distance(Point(*(extent[i] for i in corners[k]))))
        map_legend(ax, extent, handles, [LABELS("this_area"), LABELS("other_areas"), LABELS("surface_intakes")], far)
    cb = log_bar(ax, cmap, norm, LABELS("provisioning_key"), "min")
    if named is not None:
        fs.mean_marker(cb, max(focus.area_km2.iloc[0], norm.vmin), fs.INK)


def city_extent(geom, opts):
    """Square window around a provisioning area, never smaller than min_km."""
    x0, y0, x1, y1 = geom.bounds
    half = max(max(x1 - x0, y1 - y0) * (0.5 + opts["margin"]), opts["min_km"] * 500)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - half, cx + half, cy - half, cy + half


# FIGURES
# =======================================================================


LEFT_IN, GAP_IN, RIGHT_IN = 0.42, 0.14, 0.03


def square_in():
    """Side of the two panels of the scatter figures, in inches."""
    return (fs.WIDTH_DOUBLE_MM * fs.MM - LEFT_IN - GAP_IN - RIGHT_IN) / 2


def two_squares(details):
    """Two equal squares; room on the left for the y labels of the scatter."""
    width, left, gap, title, below = fs.WIDTH_DOUBLE_MM * fs.MM, LEFT_IN, GAP_IN, 0.2, BELOW_IN[details]
    w = square_in()
    height = title + w + below
    fig = plt.figure(figsize=(width, height))
    return fig, [fig.add_axes([(left + k * (w + gap)) / width, below / height, w / width, w / height]) for k in (0, 1)]


def slug(name):
    plain = unicodedata.normalize("NFKD", name.replace("'", "")).encode("ascii", "ignore").decode()
    return "-".join(plain.lower().split())


def main():
    global CFG, MAP_PLACES
    parser = argparse.ArgumentParser(description="Urban water supply: intakes, catchments, dependency, cities.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = CFG = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    content, year = cfg["figure"]["content"], cfg["figure"]["year"]
    crs = cfg["view"]["crs"]
    region = load_region(cfg, crs)
    zoom = frame_extent({"pad": cfg["region"]["pad"]}, crs, region)
    source = f"Source: {cfg['details']['source']}"
    public, draw_all = {}, None

    if content in ("intakes", "catchments", "dependency"):
        points, areas, raster, cell_m = load_supply(cfg, crs)
        inside = points.within(region)
        public = {"intakes": len(points), "intakes_region": int(inside.sum()),
                  "people": float(points.population_served.sum()), "people_region": float(points.population_served[inside].sum())}
        ctx = load_map_context({**cfg, "region": {}})
        views = (ctx[2], zoom)
        if content == "intakes":
            layers = [intakes_layer(points, cfg["intakes"], k) for k in (1, cfg["intakes"]["region_scale"])]
            notes = [f"{n:,} surface intakes, {p / 1e6:.1f} M inhabitants served" for n, p in
                     ((len(points), public["people"]), (public["intakes_region"], public["people_region"]))]
            statistic = f"urban population {year} of each system split equally among its surface intakes"
        elif content == "catchments":
            s = cfg["catchments"]
            norm = LogNorm(s["min_km2"], areas.area_km2.max())
            layers = [outlines_layer(areas, s, norm, t) for t in (2000, 200)]
            near = areas.intake_code.isin(points.intake_code[inside])
            notes = [f"{len(a):,} areas, {a.area_km2.min():.1f} to {a.area_km2.max():,.0f} km², median {a.area_km2.median():,.0f} km²"
                     for a in (areas, areas[near])]
            public["median_km2"], public["median_km2_region"] = float(areas.area_km2.median()), float(areas.area_km2[near].median())
            statistic = "catchment of each intake with population, united with the areas transferred into it"
        else:
            made = [people_layer(raster, cfg["dependency"], v, k == 0) for k, v in enumerate(views)]
            layers = [m[:2] for m in made]
            notes = [f"largest cell in the window: {m[2]:,.0f} inhabitants" for m in made]
            statistic = f"population {year} of each intake spread evenly over its area, summed; {cell_m / 1000:g} km cells"
        base = detailed_base(cfg, crs, zoom)

        def draw_all(details):
            fig, axes = fs.fig_two_maps(details, below_details_in=BELOW_IN[True], below_clean_in=BELOW_IN[False])
            no_redraws(fig)
            country_map(axes[0], cfg, ctx, region, layers[0][0])
            region_map(axes[1], cfg, crs, zoom, base, region, layers[1][0], cfg["region"]["graticule_step"])
            titles = (LABELS(f"{content}_title"), tr(cfg["region"]["name"]))
            for ax, (_, key), letter, title, note in zip(axes, layers, "ab", titles, notes):
                key(ax)
                fs.panel_title(ax, letter, title)
                if details:
                    fs.info(ax, f"{source}\nStatistic: {statistic}\n{note}")
            fs.boundary_key(axes[0], ((tr(cfg["region"]["short"]), fs.REGION_LINE, 0.7),
                                      (LABELS("country"), fs.HOME_LINE, fs.BORDER_PT)))
            return fig
        name = cfg["output"]["name"]

    elif content in ("cities", "city"):
        muni = load_municipios(cfg, crs, region)
        cities = chosen_cities(cfg, muni)
        MAP_PLACES = {c["code"]: c.get("map_label", "right") for c in cfg["cities"]}
        norm = LogNorm(cfg["catchments"]["min_km2"], muni.area_km2.max())
        named = cfg["figure"]["city"] if content == "city" else None
        name = cfg["output"]["name"]
        view = zoom
        if named is not None:
            if named not in set(cities.municipio_code):
                raise SystemExit(f"[figure] city {named} is not in [[cities]]")
            city = cities[cities.municipio_code == named].iloc[0]
            view = city_extent(city.geometry, cfg["zoom"])
            name = f"{name}_{named}_{slug(city.municipio_name)}"
        view = round_bar(view)
        intakes = {c: city_intakes(cfg["paths"]["atlas"], c, crs) for c in ([named] if named else cities.municipio_code)}
        base = detailed_base(cfg, crs, view)
        inr = muni[muni.in_region]
        public = {"municipalities": len(muni), "municipalities_region": len(inr),
                  "cities": [{"code": c.municipio_code, "name": c.municipio_name, "state": c.unidade_alias, "number": c.number,
                              "population": c.population_urban, "area_km2": c.area_km2, "m2_per_inhabitant": c.m2_per_inhabitant,
                              "intakes": int(c.n_intakes_surface), "share_lower": float((inr.m2_per_inhabitant < c.m2_per_inhabitant).mean())}
                             for c in cities.itertuples() if named in (None, c.municipio_code)]}

        def draw_all(details):
            fig, axes = two_squares(details)
            no_redraws(fig)
            scatter(axes[0], cfg, muni, cities, norm, named)
            areas_map(axes[1], cfg, crs, view, base, region, muni, cities, norm, intakes, named)
            fs.panel_title(axes[0], "a", LABELS("scatter_title"))
            fs.panel_title(axes[1], "b", LABELS("areas_title") if named is None else LABELS("area_title", city=city.municipio_name))
            if details:
                fs.info(axes[0], f"{source}\nStatistic: union of the contributing areas of the intakes of each municipality; "
                                 f"population {year}\n{len(muni):,} municipalities with surface supply, {len(inr)} in the region", -42)
                if named is not None:
                    fs.info(axes[1], f"{city.population_urban:,.0f} inhabitants, {city.area_km2:,.1f} km², "
                                     f"{city.m2_per_inhabitant:,.0f} m² per inhabitant, {len(intakes[named])} surface intakes", -42)
            return fig
    else:
        raise SystemExit(f"[figure] content: unknown {content!r}")

    out_dir = output_dir(cfg)
    name += aoi_suffix(cfg) + lang_suffix()
    collected, written = {}, []
    for details in passes(cfg):
        written += emit(draw_all(details), cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name, [cfg["paths"]["atlas"]], public)


if __name__ == "__main__":
    main()
