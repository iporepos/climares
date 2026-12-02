"""
series_story.py
---------------
A monthly series told with maps (double column):

    a   monthly series of the area mean (black) and the interquartile range of the
        cells (p25-p75, band) over a chosen range; the months shown in b are marked
        with vertical lines, a small "YYYY-MM" label and a point on the mean
    b   mini-maps of those months in a row (default 5, evenly spaced over the range),
        one shared colour scale and a vertical colour bar at the row's left, under
        panel a's y axis (same left edge, same label place); each map is titled with
        the month of its mark in a

The area is the study region, else the bbox / frame, else the globe (world maps).
The series comes from the region-statistics cache of normals_grid.py
(`[series]`: one row per monthly file; computed once, then reused).
Values only for now (anomalies later).

Top to bottom, so any crop is safe: a title | chart | b title | maps + colour bar |
details (details version only; public facts only).

Writes <name>.meta.json next to the figure: "public" (titles, source, area, period,
story months and their means: for captions) and "private" (script, config, overrides,
input files, cache: for reproduction).

Run::

    python series_story.py --config series_story.local.toml [--lang pt] [--svg]
"""

import argparse
import json
import re
import time
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import figstyle as fs
from compare_maps import nc_ref, panel_inputs
from month_anomaly import ANOMALY, STANDARDIZED, anomaly_style
from normals_grid import draw_mini, series_table
from view_map import (emit, passes, BAR_THICK_IN, add_common_args, bar_unit, text_width_pt, aoi_suffix, build_color, dec, get_lang,
                      lang_suffix, load_config, load_map_context, no_redraws, output_dir, read_source,
                      save_config_copy, t, tr, use_style)

# layout (inches)
EDGE_IN, LETTER_IN, CHART_LEFT_IN = 0.1, 0.2, 0.34  # left column: y label and tick labels (a and b)
CHART_H_IN, CHART_BOTTOM_IN = 1.04, 0.3  # chart (short: a timeline), x tick labels under it
TITLE_IN, GAP_X_IN = 0.16, 0.06  # mini-map title band, gap between maps
CHART_GAP_IN, ROW_GAP_IN = 0.08 + 1 / 25.4, 0.06  # between stacked series charts (+1 mm); between map rows
BAR_GAP_X_IN = 0.1  # colour bar to the first map
ROW_BOTTOM_IN = 0.06  # under a map row
INFO_GAP_IN, INFO_LINE_IN = 0.12, 0.095
SHORT_WIDTH_MM = 120  # the "short" variant
LEGEND_ROW_IN = 0.17  # its legend line above the chart
BAND = "#c9d6e3"  # IQR band (neutral: the series is not a region-vs-rest comparison)
MEAN_LW = 0.75  # mean line (pt)
ANOM_LW = 0.45  # anomaly series line (pt): the fills carry it
MARK_MS = 2.1  # story-month points on the series (pt; was 3)
ANOM_POS, ANOM_NEG = "#9ec5f4", "#f2a3a0"  # anomaly series fill above / below zero (light ends of the anomaly scale)
ANOM_LINE = "#3f1f5c"  # anomaly series line: dark purple, apart from both fill colours


def story_months(series, cfg):
    """Months of the maps: given ([story] dates) or `n` evenly spaced over the series."""
    st = cfg.get("story", {})
    if st.get("dates"):
        return [str(d) for d in st["dates"]]
    n = int(st.get("short_n_maps", 3) if st.get("short") else st.get("n_maps", 5))
    idx = np.unique(np.round(np.linspace(0, len(series) - 1, n)).astype(int))
    return [series["date"].iloc[i] for i in idx]


def anomaly_steps(st, prod):
    """Steps of the anomaly chart's stepped fill: [story] anomaly_steps; standardized indices only."""
    if prod.get("anomaly", "Z").upper() not in STANDARDIZED:
        return None  # A and R have no common scale: one light fill
    return [float(v) for v in st.get("anomaly_steps", [0.5, 1, 1.5, 2, 2.5, 3])] or None


def fig_layout(details, n_maps, n_rows, n_charts, n_info, width_mm=None, legend_row=False):
    """
    Top to bottom: "a" band, n_charts series charts sharing the time axis (tick labels
    under the last), "b" band, one grid of maps (month titles over the first row; one
    row per variable / kind), details band. Each map row has a vertical colour bar whose
    tick axis sits on the charts' y-axis line; the maps follow it and end with the
    charts. Returns fig, charts, rows [(maps, cax)], positions.
    """
    width = (width_mm or fs.WIDTH_DOUBLE_MM) * fs.MM
    leg = LEGEND_ROW_IN if legend_row else 0.0  # legend on its own line above the chart
    axis_x = EDGE_IN + CHART_LEFT_IN  # the charts' y axis = the colour bars' tick axis
    maps_x0 = axis_x + BAR_THICK_IN + BAR_GAP_X_IN  # maps after the bar, ending with the charts
    w = (width - EDGE_IN - maps_x0 - (n_maps - 1) * GAP_X_IN) / n_maps
    info_h = (INFO_GAP_IN + n_info * INFO_LINE_IN + 0.06) if details else 0.05
    charts_h = n_charts * CHART_H_IN + (n_charts - 1) * CHART_GAP_IN
    grid_h = TITLE_IN + n_rows * w + (n_rows - 1) * ROW_GAP_IN
    height = LETTER_IN + leg + charts_h + CHART_BOTTOM_IN + LETTER_IN + grid_h + ROW_BOTTOM_IN + info_h
    fig = plt.figure(figsize=(width, height))
    charts = []
    y = height - LETTER_IN - leg
    for c in range(n_charts):
        y -= CHART_H_IN
        charts.append(fig.add_axes([axis_x / width, y / height, (width - EDGE_IN - axis_x) / width,
                                    CHART_H_IN / height]))
        y -= CHART_GAP_IN
    b_top = y + CHART_GAP_IN - CHART_BOTTOM_IN  # top of the "b" band
    rows = []
    y = b_top - LETTER_IN - TITLE_IN
    for r in range(n_rows):
        y -= w
        maps = [fig.add_axes([(maps_x0 + k * (w + GAP_X_IN)) / width, y / height, w / width, w / height])
                for k in range(n_maps)]
        cax = fig.add_axes([axis_x / width, (y + 0.08 * w) / height, BAR_THICK_IN / width, 0.84 * w / height])
        rows.append((maps, cax))
        y -= ROW_GAP_IN
    return fig, charts, rows, {"a": 1 - 0.04 / height, "b": (b_top - 0.02) / height,
                               "info": info_h - INFO_GAP_IN if details else 0}


def row_inputs(cfg, row, months, crs, extent, grid):
    """
    Data, colour style and texts of one map row. row: {product (id in [products], default
    "main" = [product]), kind ("value" | "normal" | "anomaly"), style, title}.
    """
    products = {"main": cfg["product"], **cfg.get("products", {})}
    pid = row.get("product", "main")
    prod = products[pid]
    kind = row.get("kind", "value")
    if kind not in ("value", "normal", "anomaly"):
        raise ValueError(f"row kind must be value, normal or anomaly, got {kind!r}")
    layers, paths = [], []
    for m in months:
        path, when, span, normal_label, akind = panel_inputs(prod, m, kind, True)
        a_path = panel_inputs.anomaly_path
        paths.append(path)
        data, info = read_source(nc_ref(path, prod, kind, m), crs, extent, *grid)
        if prod.get("mask_like_anomaly") and kind != "anomaly" and a_path is not None:
            a_data, _ = read_source(nc_ref(a_path, prod, "anomaly", m), crs, extent, *grid)
            if a_data.shape != data.shape:
                raise ValueError("mask_like_anomaly: value and anomaly grids differ")
            data = np.ma.masked_where(np.ma.getmaskarray(a_data), data)  # e.g. ERA5 sea stored as 0
        layers.append((data, info))
    name, unit = tr(prod["name"]), tr(prod.get("unit", ""))
    src = f" ({prod['source_short']})" if prod.get("source_short") else ""
    if kind == "anomaly":
        spec = dict(ANOMALY[akind], title=t(f"anomaly_{akind}"), label=t(f"anomaly_{akind}_label"))
        if prod.get("anomaly_name"):
            spec.update(title=tr(prod["anomaly_name"]), label=tr(prod["anomaly_name"]))
        style = anomaly_style(prod.get("anomaly_style", {}), akind)
        src_a = src if spec.get("shipped") else ""
        title = t("story_anomaly", anomaly=spec["title"], name=name, src=src_a or src, span=span)
        a_unit = unit if spec["unit"] == "product" else spec["unit"]
        # chart and colour-bar label: "Anomaly (Z-Score)", "Anomaly (mm/month)", "Anomaly (%)", "Anomaly (SPI-1)"
        what = t(f"anomaly_{akind}_axis") if akind == "Z" else (a_unit or spec["label"])
        label = t("anomaly_axis", what=what)
        what = f"{spec['statistic']} (normal {span})"
    else:
        style = dict(cfg.get("style", {}) if pid == "main" else prod.get("style", {}))
        for key in ("lower_bound", "upper_bound"):
            if key in prod:
                style.setdefault(key, prod[key])
        title = (t("story_maps", name=name, src=src) if kind == "value"
                 else t("story_normal", name=name, src=src, span=span))
        label = f"{name} ({unit})" if unit else name
        what = prod.get("statistic", "monthly value") if kind == "value" else f"monthly normal {span}"
    label = bar_unit(label)
    style.update(row.get("style", {}))
    if "vmin" not in style and "vmax" not in style and style.get("cmap") != "qml":  # one scale per row
        allv = np.concatenate([d.compressed() for d, _ in layers])
        if style.get("symmetric"):
            lim = float(np.percentile(np.abs(allv), 95))
            style["vmin"], style["vmax"] = -lim, lim
        else:
            lo, hi = style.get("auto_percentiles", [2, 98])
            style["vmin"], style["vmax"] = (float(v) for v in np.percentile(allv, [lo, hi]))
    cmap, norm, symmetric = build_color(style, layers[0][0], str(paths[0]), layers[0][1]["scale"])
    span_v = max(abs(norm.vmin), abs(norm.vmax))  # μ decimals follow the value range
    decimals = int(style.get("mean_decimals", 0 if span_v >= 100 else 1 if span_v >= 10 else 2))
    return {"decimals": decimals, "name": name, "src": src, "prod": prod, "id": pid, "kind": kind, "layers": layers, "paths": paths, "style": style, "cmap": cmap,
            "norm": norm, "symmetric": symmetric, "title": tr(row["title"]) if row.get("title") else title,
            "label": label, "source": prod.get("source", ""), "what": what,
            "res": abs(layers[0][1]["src_res"][0])}


def row_colorbar(fig, cax, rw):
    """Vertical colour bar of a row: a's tick style, ticks left; title at the figure's left edge."""
    style, norm = rw["style"], rw["norm"]
    lo_b, hi_b = style.get("lower_bound"), style.get("upper_bound")
    lo_tip = not (lo_b is not None and norm.vmin <= lo_b)
    hi_tip = not (hi_b is not None and norm.vmax >= hi_b)
    extend = {(True, True): "both", (True, False): "min", (False, True): "max",
              (False, False): "neither"}[(lo_tip, hi_tip)]
    cb = plt.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=rw["cmap"]), cax=cax, orientation="vertical",
                      extend=extend)
    cb.outline.set_visible(False)
    # same ticks as panel a's y axis (length, width, padding, colour): labels line up
    cb.ax.tick_params(length=fs.TICK_MM * fs.PT_MM, width=0.5, pad=1.5, color=fs.INK_MUTED, direction="out")
    if style.get("ticks"):
        cb.set_ticks([float(v) for v in style["ticks"]])
    else:
        cb.ax.yaxis.set_major_locator(plt.MaxNLocator(5, steps=[1, 2, 2.5, 5, 10], symmetric=rw["symmetric"]))
    cb.ax.yaxis.set_major_formatter(fs.SIGNED if rw["symmetric"] else fs.PLAIN)
    cb.ax.yaxis.set_ticks_position("left")
    fw = fig.get_figwidth()
    cbp = cb.ax.get_position()
    fig.text(EDGE_IN / fw, cbp.y0 + cbp.height / 2, rw["label"], rotation=90, ha="left", va="center", color=fs.INK)


def series_for(cfg, ctx, grid, pid, prod, st, kind="value"):
    """
    Region statistics series (cached) of a product's monthly maps of one kind, within the
    story range: "value" (MONTHLY), or "anomaly" (MONTHLY_ANOMALY-<K>, or the product's
    `files.anomaly` pattern).
    """
    if pid == "main" and kind == "value":
        c = cfg
    else:  # its own cache file, same area and options
        scfg = dict(cfg.get("series", {}))
        tag = pid if kind == "value" else f"{pid}-{kind}"
        scfg["file"] = prod.get("series_file" if kind == "value" else "anomaly_series_file") \
            or f"cache/{tag}_series{aoi_suffix(cfg)}.csv"
        pr = prod
        if kind == "anomaly":  # read the anomaly maps as the "value" files of this series
            pattern = prod.get("files", {}).get("anomaly") or \
                f"MONTHLY_ANOMALY-{prod.get('anomaly', 'Z').upper()}/*_{{period}}.tif"
            pr = dict(prod, files={**prod.get("files", {}), "value": pattern})
            if prod.get("variables", {}).get("anomaly"):  # NetCDF: the anomaly variable
                pr["variables"] = {**prod["variables"], "value": prod["variables"]["anomaly"]}
        c = dict(cfg, product=pr, series=scfg)
    table, note = series_table(c, ctx, grid)
    sr = table.sort_values("date").reset_index(drop=True)
    if st.get("start"):
        sr = sr[sr["date"] >= str(st["start"])]
    if st.get("end"):
        sr = sr[sr["date"] <= str(st["end"])]
    return sr.reset_index(drop=True), note


def wrap_lines(lines, width_pt, size):
    """Greedy word wrap of text lines to a printed width (pt), measured in the figure font."""
    out = []
    for line in lines:
        words, cur = line.split(" "), ""
        for wd in words:
            trial = f"{cur} {wd}".strip()
            if cur and text_width_pt(trial, size) > width_pt:
                out.append(cur)
                cur = wd
            else:
                cur = trial
        out.append(cur)
    return out


def level_crossings(x, y, levels):
    """Insert the points where the line crosses any of the levels (NaN gaps kept)."""
    xs, ys = [x[0]], [y[0]]
    for k in range(1, len(x)):
        y0, y1 = y[k - 1], y[k]
        if np.isfinite(y0) and np.isfinite(y1) and y0 != y1:
            cuts = [lv for lv in levels if min(y0, y1) < lv < max(y0, y1)]
            for lv in sorted(cuts, reverse=y1 < y0):  # in the direction of travel
                xs.append(x[k - 1] + (x[k] - x[k - 1]) * (lv - y0) / (y1 - y0))
                ys.append(lv)
        xs.append(x[k])
        ys.append(y1)
    return np.array(xs), np.array(ys)


def step_colors(cmap, norm, steps):
    """
    Fill colours of the anomaly bands 0-s1, s1-s2, ..., beyond the last step, each side:
    an even ramp from a slight tint of the anomaly scale's colour at ±1 (the scale itself is
    grey near zero) to its colour at the last step, so every step is a visible increase.
    """
    edges = [0.0] + [float(v) for v in steps]
    n = len(edges)  # bands, the last open-ended
    out = {}
    for sign in (1, -1):
        light = 0.85 * np.array(cmap(norm(sign * 1.0))) + 0.15 * np.ones(4)
        strong = np.array(cmap(norm(sign * edges[-1])))
        out[sign] = [tuple(light + (strong - light) * k / max(n - 1, 1)) for k in range(n)]
    return edges, out


def draw_series(chart, sr, months, style, norm_fixed, label, fig, mark_labels, ticks, st, short, anomaly=False,
                steps=None, cmap=None):
    """Mean line + IQR band; marks of the story months; y label at the figure's left edge."""
    dates = pd.to_datetime(sr["date"] + "-15")
    if anomaly and steps and cmap is not None and norm_fixed is not None:
        # stepped fill: bands 0-1, 1-2, 2-3, beyond 3 (the steps), stronger toward the scale's ends
        edges, cols = step_colors(cmap, norm_fixed, steps)
        levels = sorted({0.0} | {e * sg for e in edges[1:] for sg in (1, -1)})
        xs, ys = level_crossings(mdates.date2num(dates), sr["mean"].to_numpy(dtype=float), levels)
        bounds = list(zip(edges, edges[1:] + [np.inf]))
        for sign in (1, -1):
            for (lo, hi), col in zip(bounds, cols[sign]):
                y = np.clip(sign * ys, lo, hi)  # this band's share of the departure
                chart.fill_between(xs, sign * lo, sign * y, where=np.isfinite(ys), color=col, lw=0, zorder=1)
    elif anomaly:  # fill between the line and zero: light blue above, light red below
        zero = np.zeros(len(sr))
        chart.fill_between(dates, sr["mean"], zero, where=sr["mean"] >= 0, interpolate=True,
                           color=ANOM_POS, lw=0, zorder=1)
        chart.fill_between(dates, sr["mean"], zero, where=sr["mean"] < 0, interpolate=True,
                           color=ANOM_NEG, lw=0, zorder=1)
    else:
        chart.fill_between(dates, sr["p25"], sr["p75"], color=BAND, lw=0, zorder=1)
    if anomaly:  # one dark line over the fills
        chart.plot(dates, sr["mean"], color=ANOM_LINE, lw=ANOM_LW, zorder=3)
    else:
        chart.plot(dates, sr["mean"], color="black", lw=MEAN_LW, zorder=3)
    fs.style_axes(chart)
    # from the 1st of the first month (its tick shows) to the 28th of the last
    chart.set_xlim(dates.iloc[0] - pd.Timedelta(days=14), dates.iloc[-1] + pd.Timedelta(days=13))
    step = int(st.get("short_tick_months", 6) if short else st.get("tick_months", 3))
    if step >= 12:  # ticks only on years: label them with the year alone; steps of n years work
        chart.xaxis.set_major_locator(mdates.YearLocator(base=max(1, step // 12)))
        chart.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    else:  # months between the years: YYYY-MM
        chart.xaxis.set_major_locator(mdates.MonthLocator(bymonth=range(1, 13, step)))
        chart.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    chart.tick_params(axis="x", labelbottom=ticks)
    if norm_fixed is not None:
        chart.set_ylim(norm_fixed.vmin, norm_fixed.vmax)  # fixed colour range: the chart reads on that scale
    chart.yaxis.set_major_locator(plt.MaxNLocator(4, steps=[1, 2, 2.5, 5, 10]))
    chart.yaxis.set_major_formatter(fs.PLAIN)
    b = chart.get_position()
    fig.text(EDGE_IN / fig.get_figwidth(), b.y0 + b.height / 2, label, rotation=90, ha="left", va="center",
             color=fs.INK)
    means = dict(zip(sr["date"], sr["mean"]))
    for m in months:
        x = pd.Timestamp(m + "-15")
        chart.axvline(x, color=fs.INK_MUTED, lw=0.5, ls=(0, (2, 1.5)), zorder=2)
        if mark_labels:  # labels near the chart's ends lean inward so they stay inside it
            xl, xr = chart.get_xlim()
            frac = (mdates.date2num(x) - xl) / (xr - xl)
            ha, dx = ("left", 1.5) if frac < 0.04 else ("right", -1.5) if frac > 0.96 else ("center", 0)
            chart.annotate(m, (x, 1.0), xycoords=("data", "axes fraction"), xytext=(dx, -1.5),
                           textcoords="offset points", ha=ha, va="top", fontsize=fs.INFO_PT,
                           color=fs.INK_MUTED, path_effects=fs.halo(1.5), zorder=5)
        if m in means and np.isfinite(means[m]):
            chart.plot([x], [means[m]], "o", color="black", ms=MARK_MS, zorder=4)
    return means


def main():
    parser = argparse.ArgumentParser(description="Monthly series with linked mini-maps.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    prod, view, st = cfg["product"], cfg.get("view", {}), cfg.get("story", {})
    short = bool(st.get("short", False))  # 120 mm wide, 3 maps, legend on its own line
    # map rows: none configured = the simple story (one row of the variable itself)
    rows_cfg = cfg.get("rows") or [{"kind": "value"}]
    simple = not cfg.get("rows")

    ctx = load_map_context(cfg)
    crs, region, extent, _ = ctx
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    series, cache_note = series_for(cfg, ctx, grid, "main", prod, st)
    if series.empty:
        raise ValueError("No months in the chosen range")
    months = story_months(series, cfg)
    rows = [row_inputs(cfg, row, months, crs, extent, grid) for row in rows_cfg]

    # series charts: the main value series, then one per map row of another kind or
    # variable (e.g. its z-score, or rain): every row of maps has its series
    charted = [("main", "value", prod, None)]
    for rw in rows:
        if (rw["id"], rw["kind"]) not in [(c[0], c[1]) for c in charted]:
            charted.append((rw["id"], rw["kind"], rw["prod"], rw))
    chart_series, notes = [], []
    for pid, kind, pr, _ in charted:
        if (pid, kind) == ("main", "value"):
            sr, note = series, cache_note
        else:  # same months as the main series: the charts share one time axis
            sr, note = series_for(cfg, ctx, grid, pid, pr, {**st, "start": series["date"].iloc[0],
                                                             "end": series["date"].iloc[-1]}, kind=kind)
        chart_series.append(sr)
        notes.append(note)

    def label_of(pid, kind, pr, rw):
        if rw is not None:
            return rw["label"]  # the same text as the row's colour bar
        n, u = tr(pr["name"]), tr(pr.get("unit", ""))
        return bar_unit(f"{n} ({u})" if u else n)

    def fixed_norm(pid, kind, pr, rw):  # a chart reads on its row's colour scale when it is fixed
        if kind == "anomaly":
            return (rw or {}).get("norm")
        style = cfg.get("style", {}) if pid == "main" else pr.get("style", {})
        if "vmin" in style and "vmax" in style:
            row = rw or next((r for r in rows if r["id"] == pid and r["kind"] == "value"), None)
            return row["norm"] if row else None
        return None

    name = tr(prod["name"])
    src = f" ({prod['source_short']})" if prod.get("source_short") else ""
    mean_word = t("region_mean") if region is not None else t("area_mean")
    aoi = tr(view.get("aoi_name", ""))
    span = f"{series['date'].iloc[0]} – {series['date'].iloc[-1]}"
    names = list(dict.fromkeys(f"{tr(pr['name'])}{' (' + pr['source_short'] + ')' if pr.get('source_short') else ''}"
                               for _, _, pr, _ in charted))  # each variable once
    title_a = " | ".join([f" {t('and')} ".join(names)] + ([aoi] if aoi else []))
    title_b = t("story_maps", name=name, src=src) if simple else t("story_grid")
    first = rows[0]
    stem = re.sub(r"_\d{4}-\d{2}$", "", Path(first["paths"][0]).stem) if first["kind"] == "value" \
        else f"{Path(prod['root']).parts[-4]}_{Path(prod['root']).name}"
    rows_tag = "" if simple else "_" + "-".join(
        (f"{r['id']}+" if r["id"] != "main" else "") + r["kind"] for r in rows)  # no "." (read as an extension)
    out_name = ((cfg.get("output", {}).get("name") or f"{stem}_story_{series['date'].iloc[0]}_{series['date'].iloc[-1]}")
                + rows_tag + ("_short" if short else "") + aoi_suffix(cfg) + lang_suffix())
    out_dir = output_dir(cfg)
    where = "region" if region is not None else "area"
    nd = cfg.get("grid", {}).get("mean_decimals", 2)

    row_stats = [[] for _ in rows]  # filled by the details pass
    collected, written = {}, []
    for details in passes(cfg):
        info_lines = [f"a: {where} mean of each monthly map (area-weighted) and interquartile range of the "
                      f"cells (p25–p75), {span}: " + "; ".join(
                          f"{label_of(pid, kind, pr, rw)} ({pr.get('source', '')})" for pid, kind, pr, rw in charted) + "."]
        info_lines.append("b: maps of the marked months, one colour scale per row: " + "; ".join(
            f"{rw['what']} ({rw['source']}, {rw['res']:.4g}°)" for rw in rows) + f"; μ: {where} mean (area-weighted).")
        # wrap the details to the figure width (measured text widths), so nothing is clipped
        avail_pt = ((SHORT_WIDTH_MM if short else fs.WIDTH_DOUBLE_MM) * fs.MM - 2 * EDGE_IN) * 72
        info_lines = wrap_lines(info_lines, avail_pt, fs.INFO_PT)
        legend_row = short or len(charted) > 1  # long combined titles: legend on its own line
        fig, charts, row_axes, pos = fig_layout(details, len(months), len(rows), len(charted), len(info_lines),
                                                width_mm=SHORT_WIDTH_MM if short else None, legend_row=legend_row)
        no_redraws(fig)
        fw, fh = fig.get_figwidth(), fig.get_figheight()

        # a: series charts (shared time axis; tick labels under the last; month labels on the first)
        means_main = None
        for k, ((pid, kind, pr, rw), sr, chart) in enumerate(zip(charted, chart_series, charts)):
            means = draw_series(chart, sr, months, None, fixed_norm(pid, kind, pr, rw), label_of(pid, kind, pr, rw),
                                fig, mark_labels=(k == 0), ticks=(k == len(charts) - 1), st=st, short=short,
                                anomaly=(kind == "anomaly"), cmap=(rw or {}).get("cmap"),
                                steps=anomaly_steps(st, pr) if kind == "anomaly" else None)
            if kind == "anomaly":
                chart.axhline(0, color=fs.INK, lw=0.5, zorder=2)  # the normal
                chart.yaxis.set_major_formatter(fs.SIGNED)
            if k == 0:
                means_main = means
        fs.figure_letter(fig, "a", pos["a"], title_a)
        # legend in the "a" band (one row, no frame): right-aligned, or above the chart (short)
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch
        handles = [Line2D([], [], color="black", lw=MEAN_LW, marker="o", ms=MARK_MS, markevery=[0]),
                   Patch(color=BAND, lw=0),
                   Line2D([], [], color=fs.INK_MUTED, lw=0.5, ls=(0, (2, 1.5)))]
        labels = [mean_word, t("legend_iqr"), t("legend_marks")]
        if any(kind == "anomaly" for _, kind, _, _ in charted):  # the anomaly chart's line
            handles.insert(2, Line2D([], [], color=ANOM_LINE, lw=MEAN_LW))
            labels.insert(2, t("legend_anomaly_region" if region is not None else "legend_anomaly_area"))
        b_ax = charts[0].get_position()
        fig.legend(handles, labels, loc="lower left" if legend_row else "lower right",
                   bbox_to_anchor=(b_ax.x0 if legend_row else b_ax.x1, b_ax.y1 + 0.02 / fh),
                   ncol=len(handles), frameon=False, fontsize=fs.INFO_PT + 0.5, labelcolor=fs.INK, handlelength=1.6,
                   handletextpad=0.4, columnspacing=1.2, borderaxespad=0)

        # b: one grid of maps; month titles over the first row; each row's bar names its variable
        for k, (rw, (maps, cax)) in enumerate(zip(rows, row_axes)):
            for ax, m, (data, info) in zip(maps, months, rw["layers"]):
                st_map = draw_mini(ax, cfg, ctx, data, info, rw["cmap"], rw["norm"], m if k == 0 else "",
                                   nd=rw["decimals"])
                if details:
                    row_stats[k].append(st_map)
            row_colorbar(fig, cax, rw)
        fs.figure_letter(fig, "b", pos["b"], title_b)

        if details:
            fig.text(EDGE_IN / fw, pos["info"] / fh, "\n".join(info_lines), ha="left", va="top",
                     fontsize=fs.INFO_PT, color=fs.INK_MUTED, linespacing=1.35)
        written += emit(fig, cfg, out_dir / out_name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{out_name}.config.toml")

    # sidecar metadata: public facts (captions, reports) and private provenance (reproduction)
    def rnd(v):
        return None if v is None or not np.isfinite(v) else round(float(v), 4)

    meta = {
        "public": {
            "figure": "series_story", "language": get_lang(args, cfg), "titles": {"a": title_a, "b": title_b},
            "area": aoi or ("study region" if region is not None else "map extent"),
            "statistic": {"line": f"{where} mean of each monthly map, area-weighted",
                          "band": "interquartile range of the cells (p25-p75)"},
            "period": {"start": series["date"].iloc[0], "end": series["date"].iloc[-1], "months": len(series)},
            "series": [{"variable": tr(pr["name"]), "kind": kind, "label": label_of(pid, kind, pr, rw),
                        "unit": tr(pr.get("unit", "")), "source": pr.get("source", ""),
                        "months_without_data": [d for d, v in zip(sr["date"], sr["mean"]) if not np.isfinite(v)],
                        "story_months": {m: rnd(dict(zip(sr["date"], sr["mean"])).get(m)) for m in months}}
                       for (pid, kind, pr, rw), sr in zip(charted, chart_series)],
            "rows": [{"product": rw["id"], "kind": rw["kind"], "label": rw["label"], "what": rw["what"],
                      "source": rw["source"], "grid_deg": rw["res"],
                      "colour_scale": {"min": float(rw["norm"].vmin), "max": float(rw["norm"].vmax),
                                       "cmap": rw["style"].get("cmap")},
                      "maps": [{"month": m, "mean": rnd((sm or {}).get("mean")), "cells": (sm or {}).get("n"),
                                "coverage": rnd((sm or {}).get("coverage"))} for m, sm in zip(months, stats)]}
                     for rw, stats in zip(rows, row_stats)],
        },
        "private": {
            "script": Path(__file__).name, "config": str(cfg["_config_path"]), "overrides": cfg.get("_overrides", []),
            "inputs": [dict(zip(months, map(str, rw["paths"]))) for rw in rows], "series_cache": notes,
            "outputs": [Path(p).name for p in written] + [f"{out_name}.config.toml"],
            "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    }
    (out_dir / f"{out_name}.meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    print(out_dir / f"{out_name}.meta.json")
    print("story months: " + ", ".join(f"{m} ({dec(f'{means_main.get(m, np.nan):.{nd}f}')})" for m in months))


if __name__ == "__main__":
    main()
