"""
compare_maps.py
---------------
Side-by-side (or stacked) maps of chosen panels: the same variable on different dates,
or different variables, each panel = one product + one period + one kind:

    kind = "value"    the map of that period (MONTHLY / ANNUAL)
    kind = "normal"   its normal (MONTHLY_NORMALS / ANNUAL_NORMALS)
    kind = "anomaly"  its anomaly (MONTHLY_ANOMALY-<K> / ANNUAL_ANOMALY-<K>)
    kind = "change"   the value map of `period` minus that of `baseline`, cell by cell

Products are defined in the config ([products.<id>]), with the same keys as [product]
in month_anomaly configs, plus their colours (`style`, `anomaly_style`).

Colour scales: panels of the same product and kind share one scale (e.g. NDVI May 2023
vs May 2024), so their colours compare; different variables keep their own. Set a
panel's `scale` to group panels by hand ("" = own scale).

Layout: 2 panels as month_anomaly's two maps, 3 as its three maps; `stacked = true`
puts them in one column. Map drawing, languages, --set, area alias: as the other scripts.

Run::

    python compare_maps.py --config compare_maps.local.toml [--lang pt] [--svg]
"""

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

import figstyle as fs
from month_anomaly import (ANOMALY, BELOW_CLEAN_3_IN, BELOW_DETAILS_3_IN, EDGE_IN, GAP_IN, anomaly_style,
                           normal_token, resolve_files, resolve_patterns)
from view_map import (emit, passes, write_meta, BELOW_DETAILS_IN, LEGEND_GAP_IN, add_common_args, class_index, class_legend_plan,
                      draw_class_legend, is_categorical, legend_band_in, load_classes, aoi_suffix, draw_map_panel, fig_maps, fig_stacked,
                      frame_ratio, get_lang, lang_suffix, load_config, load_map_context, log_values,
                      no_redraws, output_dir, outside_room, read_source, save_config_copy, t, tr, use_style)

KINDS = ("value", "normal", "anomaly", "change")


def panel_inputs(prod, period, kind_map, iso):
    """File of the panel and its date labels: when ("2024-05"), normal label."""
    akind = prod.get("anomaly", "Z").upper()
    if prod.get("files"):
        v, n, a, when, season = resolve_patterns(prod["root"], period, prod["files"])
    else:
        v, n, a, when, season = resolve_files(prod["root"], period, akind)
    path = {"value": v, "normal": n, "anomaly": a, "change": v}[kind_map]
    if path is None:
        raise FileNotFoundError(f"No {kind_map} file for {period} in {prod['root']}")
    panel_inputs.anomaly_path = a  # for mask_like_anomaly
    try:
        span = normal_token(a).replace("U", "–")
    except (ValueError, TypeError):
        span = prod.get("normal_period", "")
    if iso:
        when = period
        season = period.split("-")[1] if "-" in period else ""
        normal_label = f"{span} ({season})" if season else span
    else:
        if "-" in period:
            month_name = t("months_long")[int(period.split("-")[1]) - 1]
            when, season = f"{month_name} {period[:4]}", month_name
        normal_label = f"{season} {span}".strip()
    return path, when, span, normal_label, akind


def nc_ref(path, prod, kind, period):
    """Raster reference; NetCDF: the period's time step and the product's variable for this kind."""
    ref = {"path": str(path)}
    if kind != "anomaly" and "scale" in prod:  # explicit scale of the value maps, when the name's code misleads
        ref["scale"] = prod["scale"]
    if Path(path).suffix == ".nc":
        ref["time"] = f"{period}-01" if "-" in period else f"{period}-01-01"
        var = prod.get("variables", {}).get(kind)
        if var:
            ref["variable"] = var
    return ref


def main():
    parser = argparse.ArgumentParser(description="Maps of chosen products, periods and kinds, side by side.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    fig_cfg, view = cfg.get("figure", {}), cfg.get("view", {})
    iso = fig_cfg.get("date_format", "iso") == "iso"
    stacked = bool(fig_cfg.get("stacked", False))
    specs = cfg["panels"]
    if not 2 <= len(specs) <= 3:
        raise ValueError("compare_maps draws 2 or 3 panels")

    ctx = load_map_context(cfg)
    crs, _, extent, _ = ctx
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))

    panels, data = [], []
    for k, p in enumerate(specs):
        prod = cfg["products"][p["product"]]
        kind = p.get("kind", "value")
        if kind not in KINDS:
            raise ValueError(f"panel kind must be one of {KINDS}, got {kind!r}")
        path, when, span, normal_label, akind = panel_inputs(prod, str(p["period"]), kind, iso)
        categorical = is_categorical(prod.get("style")) and kind not in ("anomaly", "change")
        period = str(p["period"])
        d_info = read_source(nc_ref(path, prod, kind, period), crs, extent, *grid, categorical=categorical)
        a_path = panel_inputs.anomaly_path
        if kind == "change":  # minus the baseline, on the same source grid
            b_path = panel_inputs(prod, str(p["baseline"]), "value", iso)[0]
            b_data, _ = read_source(nc_ref(b_path, prod, "value", str(p["baseline"])), crs, extent, *grid)
            if b_data.shape != d_info[0].shape:
                raise ValueError("change: the two periods have different grids")
            d_info = (d_info[0] - b_data, d_info[1])
        if prod.get("mask_like_anomaly") and kind != "anomaly" and a_path is not None:
            # e.g. ERA5 land fields stored as 0 over the sea: keep the anomaly's cells only
            a_data, _ = read_source(nc_ref(a_path, prod, "anomaly", period), crs, extent, *grid)
            amask = np.ma.getmaskarray(a_data)
            if amask.shape != d_info[0].shape:
                raise ValueError("mask_like_anomaly: value and anomaly grids differ")
            d_info = (np.ma.masked_where(amask, d_info[0]), d_info[1])
        data.append(d_info)
        name, unit = tr(prod["name"]), tr(prod.get("unit", ""))
        short = tr(prod.get("short_name")) or name
        if stacked or len(specs) == 3:  # narrower or one-column titles: short name
            name = short
        src = f" ({prod['source_short']})" if prod.get("source_short") else ""
        spec = dict(ANOMALY[akind], title=t(f"anomaly_{akind}"), label=t(f"anomaly_{akind}_label"))
        if prod.get("anomaly_name"):
            spec.update(title=tr(prod["anomaly_name"]), label=tr(prod["anomaly_name"]))
        if kind == "anomaly":
            style = anomaly_style(prod.get("anomaly_style", {}), akind)
            src_a = src if spec.get("shipped") else ""
            title = t("title_anomaly_of", anomaly=spec["title"] + src_a, name=name, when=when)
            a_unit = unit if spec["unit"] == "product" else spec["unit"]
            bar = spec["label"] + (f" ({a_unit})" if a_unit else "")
            statistic = f"{spec['statistic']}; normal {normal_label}"
        elif kind == "change":
            style = anomaly_style(prod.get("change_style", {}), "A")
            title = t("title_change", name=name, src=src, start=p["baseline"], end=when)
            c_unit = tr(prod.get("change_unit", "")) or unit
            bar = t("change_label") + (f" ({c_unit})" if c_unit else "")
            statistic = f"{prod.get('statistic', 'value')}: {when} minus {p['baseline']}"
        else:
            style = dict(prod.get("style", {}))
            for key in ("lower_bound", "upper_bound"):
                if key in prod:
                    style.setdefault(key, prod[key])
            title = (t("title_value", name=name, src=src, when=when) if kind == "value"
                     else t("title_normal", name=name, src=src, normal=normal_label))
            bar = f"{name} ({unit})" if unit else name
            statistic = prod.get("statistic", "monthly value") if kind == "value" else f"mean of {normal_label}"
        style.update(p.get("style", {}))  # per-panel overrides
        if categorical:
            statistic = prod.get("statistic", "class")
        panels.append({
            "style": style, "path": str(path), "letter": "abc"[k],
            "title": tr(p["title"]) if p.get("title") else title, "colorbar_title": bar,
            "key": k == 0, "scale": "" if categorical else p.get("scale", f"{p['product']}/{kind}"),
            "details": {"source": prod.get("source", ""), "statistic": statistic,
                        "period": when if kind != "normal" else normal_label}})

    # shared colour scales: panels of one group share auto limits (explicit ones win)
    groups = {}
    for panel, (d, _) in zip(panels, data):
        if panel["scale"]:
            groups.setdefault(panel["scale"], []).append((panel, d))
    for members in groups.values():
        styles = [p["style"] for p, _ in members]
        if len(members) < 2 or any("vmin" in s or "vmax" in s or s.get("cmap") == "qml" for s in styles):
            continue
        values = np.concatenate([d.compressed() for _, d in members])
        if styles[0].get("symmetric"):
            lim = float(np.percentile(np.abs(values), 95))
            lo, hi = -lim, lim
        else:
            lo, hi = (float(v) for v in np.percentile(values, styles[0].get("auto_percentiles", [2, 98])))
        for s in styles:
            s["vmin"], s["vmax"] = lo, hi

    # class maps: one legend under the row of maps, classes present in any panel
    plan = None
    cat = [is_categorical(pn["style"]) for pn in panels]
    if any(cat):
        if not all(cat) or len({id(cfg["products"][sp["product"]]) for sp in specs}) != 1:
            raise ValueError("class maps (style kind = \"categorical\") compare only with panels of the same product")
        if stacked:
            raise ValueError("class maps are drawn side by side only (stacked = false)")
        classes = load_classes(panels[0]["style"], cfg["_config_path"].parent)
        present = set()
        for pn, (d, _) in zip(panels, data):
            pn["classes"] = classes
            present.update(class_index(d, classes)[3])
        probe, paxes = (fig_maps(3, False, frame_ratio(extent), 0.5, 0.5, margin_in=EDGE_IN, gap_in=GAP_IN,
                                 room=outside_room(view)) if len(panels) == 3
                        else fig_maps(2, False, frame_ratio(extent), 0.5, 0.5, room=outside_room(view)))
        span_w = (paxes[-1].get_position().x1 - paxes[0].get_position().x0) * probe.get_figwidth()
        plt.close(probe)
        title = panels[0]["colorbar_title"]
        plan = class_legend_plan(classes, present, title, span_w, panels[0]["style"].get("legend_ncol"),
                                 panels[0]["style"].get("legend_min_ncol", 2))

    out_dir = output_dir(cfg)
    default = "compare_" + "_".join(f"{p['product']}-{p.get('kind', 'value')}-"
                                    + (f"{p['baseline']}-" if p.get("kind") == "change" else "") + f"{p['period']}"
                                    for p in specs)
    out_name = ((cfg.get("output", {}).get("name") or default)
                + ("_stacked" if stacked else "") + aoi_suffix(cfg) + lang_suffix())
    n = len(panels)
    collected, written = {}, []
    for details in passes(cfg):
        ratio = frame_ratio(extent)
        room = outside_room(view)
        below_d2, below_c2, below_d3, below_c3 = BELOW_DETAILS_IN, 0.55, BELOW_DETAILS_3_IN, BELOW_CLEAN_3_IN
        if plan:  # the legend band replaces the colour bars' band; details go under it
            below_d2 = below_d3 = legend_band_in(plan, True)
            below_c2 = below_c3 = legend_band_in(plan, False)
            for pn in panels:
                pn["details_offset_pt"] = -(LEGEND_GAP_IN + room[1] + plan["height_in"] + 0.08) * 72
        if stacked:
            fig, axes = fig_stacked(n, details, ratio, BELOW_DETAILS_IN, 0.55, room=room)
        elif n == 3:
            fig, axes = fig_maps(3, details, ratio, below_d3, below_c3,
                                 margin_in=EDGE_IN, gap_in=GAP_IN, room=room)
        else:
            fig, axes = fig_maps(2, details, ratio, below_d2, below_c2, room=room)
        no_redraws(fig)
        for ax, panel, (d, info) in zip(axes, panels, data):
            if n == 3 and not stacked:  # narrow panels: compact details
                dt = panel["details"]
                panel = dict(panel, info_lines=[f"{dt['source']}", f"{dt['statistic']}, {dt['period']}"])
            draw_map_panel(ax, cfg, ctx, d, info, panel, details)
        if plan:
            draw_class_legend(fig, plan, axes, room[1])
        written += emit(fig, cfg, out_dir / out_name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{out_name}.config.toml")
    write_meta(cfg, out_dir, out_name, collected, written, Path(__file__).name, [p.get("path", "") for p in panels])
    for panel, (d, info) in zip(panels, data):
        log_values(panel["letter"], d, info, panel.get("_stats"))


if __name__ == "__main__":
    main()
