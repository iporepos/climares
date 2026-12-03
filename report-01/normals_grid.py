"""
normals_grid.py
---------------
The 12 monthly normals of one product (double column):

    a   12 mini-maps, 2 rows x 6 ([grid] order: "pairs" Jan over Feb ..., or "rows" Jan-Jun, Jul-Dec), one shared colour scale
    b   seasonal series of the region mean: one grey line per year (the ensemble) and
        the normal in black (the same values as the mini-maps' μ); y range = colour scale
        -- below the maps, left, 4 maps wide
    c   histogram of the region cells of the 12 normals (area-weighted), bars in the map
        colours, y aligned with b and the colour scale -- right of b

Top to bottom, so any crop is safe: a title | maps | colour bar (right under the maps) |
b title | chart | details (details version only).

Normals: ``<root>/MONTHLY_NORMALS/*_MEAN-<MM>_*<normal>*.tif``.
Ensemble: one region statistic per monthly file of ``<root>/MONTHLY/*_<YYYY-MM>.tif``.

Cache (panel b). Reading every monthly file is slow, so the region statistics are
computed once and stored as a table (CSV, or Parquet if pyarrow is installed) in a
local cache folder, with a ``.meta.json`` next to it recording what they were computed
from (product, region, projection, grid). With ``rebuild = "auto"`` the table is
recomputed when that changes; otherwise only months not yet in it (new or changed
files) are computed. A table made elsewhere can be used with ``rebuild = "never"``;
its columns are described in ``normals_grid.example.toml``.

Run::

    python normals_grid.py --config normals_grid.local.toml [--svg]

Writes ``<name>.jpg`` (details) and ``<name>_clean.jpg`` at 600 dpi, and a copy of the
config. Shared machinery comes from ``view_map.py``.
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
import shapely

import figstyle as fs
from view_map import (emit, passes, write_meta, add_common_args, save_config_copy, frame_geom, bar_unit, BAR_THICK_IN, BAR_GAP_IN, REGION_BUFFER_PT, REGION_GREY, REGION_GREY_DARK,
                      REGION_LW, VEIL_ALPHA, aoi_suffix, area_mean, build_color, load_config,
                      dec, get_lang, lang_suffix, load_map_context, no_redraws, output_dir, read_source, t,
                      tr, use_style, veil_outside)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# layout (inches)
EDGE_IN, GAP_X_IN, TITLE_IN, GAP_ROW_IN = 0.1, 0.05, 0.16, 0.04
BELOW_DETAILS_IN, BELOW_CLEAN_IN = 0.72, 0.5  # grid only (no series)
NCOLS, NROWS = 6, 2
LETTER_IN = 0.2  # band for the "a" title above the grid
SERIES_GAP_IN = 0.34  # grid bottom to chart top (holds the "b" title)
SERIES_LEFT_IN = 0.34  # room for the y label and ticks (spec)
SERIES_SPAN = 4  # chart width in maps
SERIES_H = 1.25  # chart height, in map widths
SERIES_BOTTOM_IN = 0.34  # under the chart (x tick labels and x label)
BAR_LABELS_IN = 0.2  # colour-bar tick labels under the bar, before the next band
INFO_GAP_IN, INFO_LINE_IN = 0.12, 0.095  # details band at the bottom: gap, line height
HIST_GAP_IN = 0.2  # chart right edge to panel c's block (its y label)
# columns of the cached region-statistics table
SERIES_COLUMNS = ["date", "year", "month", "mean", "min", "max", "p10", "p25", "p50", "p75", "p90",
                  "n", "coverage", "file", "file_mtime"]


# FILES
# =======================================================================


# A source is one map: {"ref": read_source reference, "name": unique label (cache key),
# "path": file, "date": "YYYY-MM" (monthly values only)}. GeoTIFF: one file per map;
# NetCDF: one band (time step) of a file, e.g. ERA5's yearly files of 12 months.


def source_of(path, variable="", band=None, date=None):
    ref = {"path": str(path)} | ({"variable": variable} if variable else {}) | ({"band": band} if band else {})
    name = Path(path).name + (f":{date or band}" if band else "")
    return {"ref": ref, "name": name, "path": Path(path), "date": date}


def nc_times(path, variable):
    """The time steps of a NetCDF variable as 'YYYY-MM', in band order."""
    with rasterio.open(f'NETCDF:"{path}":{variable}') as src:
        tags = src.tags()
    step, origin = tags["time#units"].split(" since ")
    origin = dt.datetime.fromisoformat(origin.strip()[:19])
    sec = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}[step.strip()]
    vals = tags["NETCDF_DIM_time_VALUES"].strip("{}").split(",")
    return [f"{origin + dt.timedelta(seconds=float(v) * sec):%Y-%m}" for v in vals]


def find_normals(prod):
    """
    The 12 monthly normal means, one normal period: the MEAN-<MM> files of
    <root>/MONTHLY_NORMALS, or the 12 time steps of a NetCDF normals file
    ([product] files.normal, variables.normal).
    """
    root, normal = prod["root"], prod.get("normal", "")
    pattern = prod.get("files", {}).get("normal", "")
    if pattern.endswith(".nc"):
        hits = sorted(Path(root).glob(pattern))
        if len(hits) != 1:
            raise FileNotFoundError(f"Expected one normals file for {pattern} under {root}, found {len(hits)}")
        var = prod.get("variables", {}).get("normal", "")
        return [source_of(hits[0], var, band=m) for m in range(1, 13)]
    folder = Path(root) / "MONTHLY_NORMALS"
    files = []
    for m in range(1, 13):
        hits = sorted(folder.glob(f"*_MEAN-{m:02d}_*{normal}*.tif"))
        if len(hits) != 1:
            raise FileNotFoundError(f"Expected one MEAN-{m:02d} file in {folder} "
                                    f"(normal {normal or 'any'}), found {len(hits)}; set [product] normal.")
        files.append(source_of(hits[0]))
    return files


def monthly_files(prod):
    """
    All monthly value maps, by date: <root>/MONTHLY/*_<YYYY-MM>.tif, or a product's own
    pattern relative to root with {period} (e.g. CHIRPS "PPT/MONTHLY/*_{period}.tif"),
    or yearly NetCDF files with {year} (every time step, variable from variables.value).
    """
    root, pattern = prod["root"], prod.get("files", {}).get("value")
    month = "[0-9][0-9][0-9][0-9]-[0-9][0-9]"
    if pattern and pattern.endswith(".nc"):
        rel = Path(pattern.format(year="[0-9][0-9][0-9][0-9]", period=month))
        var = prod.get("variables", {}).get("value", "")
        out = []
        for f in sorted(Path(root, rel.parent).glob(rel.name)):
            out += [source_of(f, var, band=i, date=d) for i, d in enumerate(nc_times(f, var), 1)]
        return out
    if pattern:
        rel = Path(pattern.format(period=month))
        files = sorted(Path(root, rel.parent).glob(rel.name))
    else:
        files = sorted(Path(root, "MONTHLY").glob(f"*_{month}.tif"))
    return [source_of(f, date=re.search(r"_(\d{4}-\d{2})\.tif$", f.name).group(1)) for f in files]


# CACHE: region statistics of every monthly file
# =======================================================================


def mean_area(cfg, ctx):
    """Polygon of the area statistics: the study region or, without one, the area shown."""
    crs, region, extent, _ = ctx
    return region if region is not None else frame_geom(cfg.get("view", {}), crs, extent)


def cell_geometry(X, Y):
    """Projected area and centre of every cell (corners X, Y: rows+1 x cols+1)."""
    xa, xb, xc, xd = X[:-1, :-1], X[:-1, 1:], X[1:, 1:], X[1:, :-1]
    ya, yb, yc, yd = Y[:-1, :-1], Y[:-1, 1:], Y[1:, 1:], Y[1:, :-1]
    area = 0.5 * np.abs((xa * yb - xb * ya) + (xb * yc - xc * yb) + (xc * yd - xd * yc) + (xd * ya - xa * yd))
    return area, (xa + xb + xc + xd) / 4, (ya + yb + yc + yd) / 4


def file_stats(source, crs, extent, grid, inside, area):
    """Region statistics of one map: area-weighted mean; cell min, max, percentiles."""
    data, _ = read_source(source["ref"], crs, extent, *grid)
    if data.shape != inside.shape:
        raise ValueError(f"{source['name']}: grid differs from the product's first file")
    valid = inside & ~np.ma.getmaskarray(data)
    y, mo = source["date"].split("-")
    row = {"date": source["date"], "year": int(y), "month": int(mo),
           "file": source["name"], "file_mtime": int(os.path.getmtime(source["path"])),
           "n": int(valid.sum()), "coverage": float(area[valid].sum() / area[inside].sum())}
    if valid.any():
        v, w = data.data[valid], area[valid]
        p10, p25, p50, p75, p90 = np.percentile(v, [10, 25, 50, 75, 90])
        row |= {"mean": float(np.sum(w * v) / np.sum(w)), "min": float(v.min()), "max": float(v.max()),
                "p10": float(p10), "p25": float(p25), "p50": float(p50), "p75": float(p75), "p90": float(p90)}
    else:
        row |= {k: np.nan for k in ("mean", "min", "max", "p10", "p25", "p50", "p75", "p90")}
    return row


def read_table(path):
    return pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)


def write_table(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".parquet":
        df.to_parquet(path, index=False)  # needs pyarrow (or fastparquet)
    else:
        df.to_csv(path, index=False, float_format="%.6g")


def series_table(cfg, ctx, grid):
    """
    The region statistics of every monthly file, from the cache when it is current.
    Returns the table and a short note on what was done.
    """
    prod, scfg = cfg["product"], cfg.get("series", {})
    crs, region, extent, _ = ctx
    base = cfg["_config_path"].parent
    file = scfg.get("file") or f"cache/{Path(prod['root']).parent.parent.parent.name}_series{aoi_suffix(cfg)}.csv"
    path = (base / file).resolve()
    meta_path = path.with_name(path.name + ".meta.json")
    mode = scfg.get("rebuild", "auto")

    if mode == "never":  # a table supplied as is
        if not path.exists():
            raise FileNotFoundError(f"[series] file not found: {path}")
        return read_table(path), f"{path.name} (used as given)"

    files = monthly_files(prod)
    if not files:
        raise FileNotFoundError(f"No monthly files in {Path(prod['root'], 'MONTHLY')}")
    # what the statistics depend on (not the list of files: new months are added)
    key = {"root": str(Path(prod["root"]).resolve()), "crs": crs,
           "region": {k: cfg.get("region", {}).get(k) for k in ("path", "layer", "where")},
           "extent": [round(v, 1) for v in extent], "aggregate": grid[0],
           "stats": "area-weighted mean; cell min, max, p10, p25, p50, p75, p90; v2"}
    fp = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    old = None
    if mode == "auto" and path.exists() and meta_path.exists():
        if json.loads(meta_path.read_text()).get("fingerprint") == fp:
            old = read_table(path)

    mtimes = {f["name"]: int(os.path.getmtime(f["path"])) for f in files}
    if old is not None:  # keep rows whose file is unchanged
        keep = old[old["file"].map(mtimes).eq(old["file_mtime"])]
        todo = [f for f in files if f["name"] not in set(keep["file"])]
    else:
        keep, todo = None, files
    if not todo:
        return keep.sort_values("date").reset_index(drop=True), f"{path.name} (cache, {len(keep)} months)"

    # region cells and areas, from the first file's grid
    _, info = read_source(files[0]["ref"], crs, extent, *grid)
    area, cx, cy = cell_geometry(info["X"], info["Y"])
    area_geom = mean_area(cfg, ctx)
    shapely.prepare(area_geom)
    inside = shapely.contains_xy(area_geom, cx, cy)
    t = time.perf_counter()
    # NetCDF (HDF5) reads are not thread-safe: one at a time (they are fast anyway)
    jobs = 1 if any(f["path"].suffix == ".nc" for f in todo) else int(scfg.get("jobs", 4))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(lambda f: file_stats(f, crs, extent, grid, inside, area), todo))
    new = pd.DataFrame(rows, columns=SERIES_COLUMNS)
    df = new if keep is None else pd.concat([keep, new], ignore_index=True)
    df = df.sort_values("date").reset_index(drop=True)[SERIES_COLUMNS]
    write_table(df, path)
    meta_path.write_text(json.dumps({"fingerprint": fp, "key": key, "rows": len(df),
                                     "updated": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=1))
    note = f"{path.name} ({len(todo)} months computed in {time.perf_counter() - t:.0f} s, {len(df)} in total)"
    print(f"cache  {note}")
    return read_table(path), note  # as stored: the same figure on the first build and from the cache


def hist_table(cfg, ctx, files, layers, norm, bins):
    """
    Area-weighted histogram of the region cells of each normal map, on `bins` equal bins
    over the colour range (values beyond it counted in the end bins). Cached as a table:
    month, bin, lo, hi, area_share (share of the month's region area with data).
    """
    prod, hcfg = cfg["product"], cfg.get("histogram", {})
    crs, region, extent, _ = ctx
    base = cfg["_config_path"].parent
    file = hcfg.get("file") or f"cache/{Path(prod['root']).parent.parent.parent.name}_normals_hist{aoi_suffix(cfg)}.csv"
    path = (base / file).resolve()
    meta_path = path.with_name(path.name + ".meta.json")
    mode = hcfg.get("rebuild", "auto")
    if mode == "never":
        return read_table(path), f"{path.name} (used as given)"
    key = {"files": [[f["name"], int(os.path.getmtime(f["path"]))] for f in files], "crs": crs,
           "region": {k: cfg.get("region", {}).get(k) for k in ("path", "layer", "where")},
           "extent": [round(v, 1) for v in extent], "range": [round(float(norm.vmin), 6), round(float(norm.vmax), 6)],
           "bins": bins, "stats": "area-weighted histogram; v1" + ("" if region is not None else "; area shown")}
    fp = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    if mode == "auto" and path.exists() and meta_path.exists() \
            and json.loads(meta_path.read_text()).get("fingerprint") == fp:
        return read_table(path), f"{path.name} (cache)"
    edges = np.linspace(norm.vmin, norm.vmax, bins + 1)
    rows = []
    area_geom = mean_area(cfg, ctx)
    shapely.prepare(area_geom)
    for m, (data, info) in enumerate(layers, 1):
        area, cx, cy = cell_geometry(info["X"], info["Y"])
        valid = shapely.contains_xy(area_geom, cx, cy) & ~np.ma.getmaskarray(data)
        v = np.clip(data.data[valid], edges[0], edges[-1])
        h, _ = np.histogram(v, bins=edges, weights=area[valid])
        share = h / h.sum() if h.sum() else h
        rows += [{"month": m, "bin": k, "lo": edges[k], "hi": edges[k + 1], "area_share": share[k]}
                 for k in range(bins)]
    df = pd.DataFrame(rows)
    write_table(df, path)
    meta_path.write_text(json.dumps({"fingerprint": fp, "key": key, "rows": len(df),
                                     "updated": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=1))
    print(f"cache  {path.name} (histogram computed)")
    return read_table(path), f"{path.name} (computed)"  # as stored, see series_table


def draw_hist(ax, hist, cmap, norm, ylabel):
    """Horizontal histogram of the 12 normals pooled (equal weight per month), map colours."""
    pooled = hist.groupby("bin").agg(lo=("lo", "first"), hi=("hi", "first"), share=("area_share", "mean"))
    centres = (pooled["lo"] + pooled["hi"]) / 2
    ax.barh(centres, 100 * pooled["share"], height=(pooled["hi"] - pooled["lo"]) * 0.95,
            color=[cmap(norm(c)) for c in centres], edgecolor="none", zorder=2)
    fs.style_axes(ax, grid_axis="x")
    ax.set_ylim(norm.vmin, norm.vmax)  # aligned with the chart and the colour scale
    ax.yaxis.set_major_locator(plt.MaxNLocator(4))
    ax.yaxis.set_major_formatter(fs.PLAIN)  # own tick labels and y label: a crop of c stands alone
    fig = ax.figure
    b = ax.get_position()
    fig.text(ax._block_x, b.y0 + b.height / 2, ylabel, rotation=90, ha="left", va="center", color=fs.INK)
    ax.xaxis.set_major_locator(plt.MaxNLocator(3))
    ax.xaxis.set_major_formatter(fs.PLAIN)
    ax.set_xlabel(t("frequency"), labelpad=1.5)  # share of the region area


# FIGURE
# =======================================================================


def fig_layout(details, series, n_info_lines=0, order="pairs"):
    """
    Figure and axes, top to bottom (inches -> fractions), so any crop is safe:
      ["a" band] | grid of maps | colour bar band (directly under the maps) |
      ["b" band | chart, 4 maps wide, left] | details band (details version only).
    Returns fig, map axes, chart axes or None, and y (inches from the bottom) of the
    colour bar's bottom and of the details text top.
    """
    width = fs.WIDTH_DOUBLE_MM * fs.MM
    w = (width - 2 * EDGE_IN - (NCOLS - 1) * GAP_X_IN) / NCOLS
    grid_h = NROWS * (TITLE_IN + w) + (NROWS - 1) * GAP_ROW_IN
    bar_band = BAR_GAP_IN + BAR_THICK_IN + BAR_LABELS_IN
    info_h = (INFO_GAP_IN + n_info_lines * INFO_LINE_IN + 0.06) if details else 0.05
    hb = SERIES_H * w
    parts = [LETTER_IN if series else 0, grid_h, bar_band]
    if series:
        parts += [LETTER_IN, hb, SERIES_BOTTOM_IN]
    height = sum(parts) + info_h
    fig = plt.figure(figsize=(width, height))
    top = height - parts[0]
    axes = []
    for r in range(NROWS):
        y = top - (r + 1) * (TITLE_IN + w) - r * GAP_ROW_IN
        for c in range(NCOLS):
            x = EDGE_IN + c * (w + GAP_X_IN)
            axes.append(fig.add_axes([x / width, y / height, w / width, w / height]))
    if order == "pairs":  # month k in column k // 2, row k % 2: Jan over Feb, Mar over Apr, ...
        axes = [axes[(k % NROWS) * NCOLS + k // NROWS] for k in range(NCOLS * NROWS)]
    elif order != "rows":
        raise ValueError(f'[grid] order must be "pairs" or "rows", got {order!r}')
    grid_bottom = top - grid_h
    bar_bottom = grid_bottom - BAR_GAP_IN - BAR_THICK_IN
    chart = None
    if series:
        chart_top = grid_bottom - bar_band - LETTER_IN
        x0 = EDGE_IN + SERIES_LEFT_IN
        x1 = EDGE_IN + SERIES_SPAN * w + (SERIES_SPAN - 1) * GAP_X_IN
        chart = fig.add_axes([x0 / width, (chart_top - hb) / height, (x1 - x0) / width, hb / height])
        chart._letter_y = (chart_top + LETTER_IN - 0.02) / height  # "b" band top
        cx0 = x1 + HIST_GAP_IN  # panel c block (y label, ticks, histogram), right-aligned
        hx0 = cx0 + SERIES_LEFT_IN  # same room for y label and ticks as panel b
        hist = fig.add_axes([hx0 / width, (chart_top - hb) / height,
                             (width - EDGE_IN - hx0) / width, hb / height])
        hist._block_x = cx0 / width
        chart._hist = hist
    info_top = info_h - INFO_GAP_IN if details else 0
    return fig, axes, chart, bar_bottom, info_top


def draw_mini(ax, cfg, ctx, data, info, cmap, norm, title, nd=None):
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
    stats = area_mean(data, info["X"], info["Y"], mean_area(cfg, ctx))
    if region is not None:
        gpd.GeoSeries([region], crs=crs).simplify(fs.SIMPLIFY_M).boundary.plot(
            ax=ax, color="white", linewidth=REGION_LW + 2 * REGION_BUFFER_PT, zorder=2.58)
    for side in ax.spines.values():  # frame only (draw_top hides it); no graticule
        side.set_visible(True)
        side.set_color(fs.INK_MUTED)
        side.set_linewidth(0.5)
        side.set_zorder(9)
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.set_title(title, loc="left", color=fs.INK, fontsize=fs.FONT_PT, pad=2)
    if stats and np.isfinite(stats["mean"]):  # region mean, small, lower right
        nd = cfg.get("grid", {}).get("mean_decimals", 2) if nd is None else nd
        mean = dec(f"{stats['mean']:.{nd}f}".replace("-", "−"))
        ax.text(0.97, 0.04, rf"$\mu$ = {mean}", transform=ax.transAxes,
                ha="right", va="bottom", fontsize=fs.INFO_PT, color=fs.INK,
                path_effects=fs.halo(1.2), zorder=10)
    return stats


def draw_series(ax, table, mu, cmap, norm, ylabel, span, ymax=None):
    """Seasonal chart: one grey line per year, the normal (μ) highlighted with map colours."""
    wide = table.pivot_table(index="year", columns="month", values="mean").reindex(columns=range(1, 13))
    x = np.arange(1, 13)
    n = len(wide)
    for _, row in wide.iterrows():
        ax.plot(x, row.values, color=fs.ENSEMBLE, lw=0.25, alpha=min(0.35, 14 / max(n, 1)), zorder=1)
    ax.plot(x, mu, color="black", lw=1.1, zorder=3)
    ax.scatter(x, mu, s=14, color="black", linewidths=0, zorder=4)
    fs.style_axes(ax)
    ax.set_xlim(0.6, 12.4)
    ax.set_xticks(x, t("months_short"))
    ax.set_xlabel(t("month"), labelpad=1.5)
    # same range as the colour scale of the maps, unless [series] ymax narrows the top
    ax.set_ylim(norm.vmin, norm.vmax if ymax is None else float(ymax))
    ax.yaxis.set_major_locator(plt.MaxNLocator(4))
    ax.yaxis.set_major_formatter(fs.PLAIN)
    fig = ax.figure  # y label at the maps' left edge (spec A2), centred on the chart
    b = ax.get_position()
    fig.text(EDGE_IN / fig.get_figwidth(), b.y0 + b.height / 2, ylabel, rotation=90,
             ha="left", va="center", color=fs.INK)
    years = f"{wide.index.min()}–{wide.index.max()}" if n else ""
    # no in-chart labels for now (author); the details text and caption explain the lines
    return n, years


def main():
    parser = argparse.ArgumentParser(description="Monthly normals: grid of maps and seasonal series.")
    add_common_args(parser)
    args = parser.parse_args()

    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    prod = cfg["product"]
    files = find_normals(prod)
    m = re.search(r"(\d{4})U(\d{4})", files[0]["path"].name)
    span = f"{m.group(1)}–{m.group(2)}" if m else ""
    iso = cfg.get("figure", {}).get("date_format", "iso") == "iso"
    show_series = cfg.get("series", {}).get("show", True)

    ctx = load_map_context(cfg)
    crs, region, extent, _ = ctx
    view = cfg.get("view", {})
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    layers = [read_source(f["ref"], crs, extent, *grid) for f in files]
    table, cache_note = series_table(cfg, ctx, grid) if show_series else (None, "")

    # one colour scale for all months (auto percentiles over all 12 unless set)
    style = dict(cfg.get("style", {}))
    for key in ("lower_bound", "upper_bound"):
        if key in prod:
            style.setdefault(key, prod[key])
    if "vmin" not in style and "vmax" not in style and style.get("cmap") != "qml":
        allv = np.concatenate([d.compressed() for d, _ in layers])
        lo, hi = style.get("auto_percentiles", [2, 98])
        style["vmin"], style["vmax"] = (float(v) for v in np.percentile(allv, [lo, hi]))
    cmap, norm, _ = build_color(style, layers[0][0], str(files[0]["path"]), layers[0][1]["scale"])
    bins = int(cfg.get("histogram", {}).get("bins", 40))
    hist, hist_note = hist_table(cfg, ctx, files, layers, norm, bins) if show_series else (None, "")

    name, unit = tr(prod["name"]), tr(prod.get("unit", ""))
    src = f" ({prod['source_short']})" if prod.get("source_short") else ""
    label = f"{name} ({unit})" if unit else name
    out_dir = output_dir(cfg)
    stem = re.sub(r"MEAN-01", "MEAN-MM", files[0]["path"].stem)
    out_name = (cfg.get("output", {}).get("name") or f"{stem}_grid") + aoi_suffix(cfg) + lang_suffix()

    res = abs(layers[0][1]["src_res"][0])
    collected, written = {}, []
    for details in passes(cfg):
        info_lines = []  # filled below; the band height needs the count first
        n_info = 4 if show_series else 1  # lines of the details band
        fig, axes, chart, bar_bottom, info_top = fig_layout(details, show_series, n_info,
                                                             cfg.get("grid", {}).get("order", "pairs"))
        no_redraws(fig)
        fw, fh = fig.get_figwidth(), fig.get_figheight()
        means = []
        for k, (ax, (data, info)) in enumerate(zip(axes, layers)):
            month = t("months_short")[k]
            title = f"{k + 1:02d} | {month}" if iso else month  # "01 | Jan" / "02 | Fev"
            means.append(draw_mini(ax, cfg, ctx, data, info, cmap, norm, title))
        mu = np.array([(s or {}).get("mean", np.nan) for s in means])
        n_cells = means[0]["n"] if means[0] else 0

        # colour bar directly under the maps (a crop of panel a keeps it); usual size;
        # tips unless at a theoretical bound
        bar_w_in = cfg.get("grid", {}).get("bar_width_mm", 0.7 * fs.WIDTH_SINGLE_MM) * fs.MM
        cax = fig.add_axes([(fw - bar_w_in) / 2 / fw, bar_bottom / fh, bar_w_in / fw, BAR_THICK_IN / fh])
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
        cax.set_title(bar_unit(label) if show_series else f"{bar_unit(label)}{src}, " + t("monthly_normal", span=span),
                      color=fs.INK, fontsize=fs.FONT_PT, pad=3)

        if show_series:
            aoi = tr(cfg.get("view", {}).get("aoi_name", ""))
            parts = [t("seasonal_normals", name=name, src=src)] + ([aoi] if aoi else []) + [t("monthly_normal", span=span)]
            fs.figure_letter(fig, "a", 1 - 0.04 / fh, " | ".join(parts))
            n_years, years = draw_series(chart, table, mu, cmap, norm, label, span,
                                         cfg.get("series", {}).get("ymax"))
            fs.figure_letter(fig, "b", chart._letter_y, t("normals_series"))
            draw_hist(chart._hist, hist, cmap, norm, label)
            # "c" on the line of "b", at the left edge of its block
            fig.text(chart._hist._block_x, chart._letter_y, r"$\mathbf{c}$" + r"$\quad$" + t("normals_histogram"),
                     color=fs.INK, fontsize=fs.LETTER_PT, ha="left", va="top")
            info_lines = [f"{prod.get('source', '')}. a: mean of each month, {span}; grid {res:.4g}° "
                          f"(source cells); μ: region mean, area-weighted ({n_cells:,} cells).",
                          f"b: region mean of each monthly map, {years} ({len(table):,} months, "
                          f"{n_years} years); black: the normal (μ of panel a); y range = "
                          + ("colour scale." if cfg.get("series", {}).get("ymax") is None
                             else f"0 to {cfg['series']['ymax']} (narrowed).") ,
                          f"c: frequency (% of the region area) of the cell values of the 12 normal maps (months "
                          f"weighted equally), {bins} bins over the colour range; values beyond it in the end bins.",
                          f"Cached: {cache_note}; {hist_note}."]
        else:
            info_lines = [f"{prod.get('source', '')}; mean of each month over {span}; grid {res:.4g}° "
                          f"(source cells). μ: region mean (area-weighted, {n_cells:,} cells)."]
        if details:  # details band at the very bottom, full width
            fig.text(EDGE_IN / fw, info_top / fh, "\n".join(info_lines), ha="left", va="top",
                     fontsize=fs.INFO_PT, color=fs.INK_MUTED, linespacing=1.35)
        written += emit(fig, cfg, out_dir / out_name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{out_name}.config.toml")
    write_meta(cfg, out_dir, out_name, collected, written, Path(__file__).name,
               sorted({str(f["path"]) for f in files}))
    print("region means 01..12: " + ", ".join(f"{v:.3g}" for v in mu))
    if table is not None:
        clim = table[table["year"].between(int(span[:4]), int(span[-4:]))].groupby("month")["mean"].mean()
        print("series mean of " + span + " 01..12: " + ", ".join(f"{v:.3g}" for v in clim.values))


if __name__ == "__main__":
    main()
