"""
month_anomaly.py
----------------
Maps of one product for one period, side by side (double column):

    panels = ["value", "anomaly"]             a  value     b  anomaly        (default)
    panels = ["value", "normal", "anomaly"]   a  value     b  normal     c  anomaly

The period is a month ("2024-05") or a year ("2024"); files come from the matching
warehouse folders of the product:

    month   MONTHLY/*_<YYYY-MM>.tif   MONTHLY_NORMALS/*_MEAN-<MM>_*_<P>.tif   MONTHLY_ANOMALY-<K>/*_<YYYY-MM>.tif
    year    ANNUAL/*_MEAN_*_<YYYY>.tif ANNUAL_NORMALS/*_MEAN_*_<P>.tif        ANNUAL_ANOMALY-<K>/*_<YYYY>.tif

<P> is the normal period of the anomaly file (e.g. 2001U2021), so the normal shown
is the one the anomaly was computed against. Value and normal share one colour scale.

Anomaly kinds (checked against the normals):
    Z = (x - mean) / std          (z-score, no unit)
    A = x - mean                  (product unit)
    R = 100 (x - mean) / mean     (%)

Run::

    python month_anomaly.py --config month_anomaly.local.toml [--svg]

Writes ``<name>.jpg`` (details) and ``<name>_clean.jpg`` at 600 dpi, and a copy of
the config. Map drawing is shared with ``view_map.py``.
"""

import argparse
import re
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

import figstyle as fs
from view_map import emit, passes, write_meta, add_common_args, save_config_copy, BELOW_DETAILS_IN, aoi_suffix, draw_map_panel, fig_maps, fig_stacked, frame_ratio, get_lang, outside_room, lang_suffix, no_redraws, t, tr, load_config, load_map_context, log_values, output_dir, \
    read_source, use_style

ANOMALY = {
    "Z": {"title": "Z-score anomaly", "label": "z-score", "unit": None,
          "statistic": "z-score, (x − mean) / std", "short": "z = (x − mean) / std"},
    "A": {"title": "Anomaly", "label": "anomaly", "unit": "product",
          "statistic": "absolute anomaly, x − mean", "short": "x − mean"},
    "R": {"title": "Relative anomaly", "label": "relative anomaly", "unit": "%",
          "statistic": "relative anomaly, 100 (x − mean) / mean", "short": "100 (x − mean) / mean"},
    # standardized indices delivered by the data provider (e.g. CHIRPS SPI); title and
    # statistic usually set in the config (anomaly_name, anomaly_statistic)
    "SPI": {"title": "SPI", "label": "SPI", "unit": None,
            "statistic": "standardized precipitation index", "short": "SPI",
            "shipped": True},  # delivered by the data provider: its title names the source
    "SRI": {"title": "SRI", "label": "SRI", "unit": None,
            "statistic": "standardized runoff index", "short": "SRI", "shipped": True},
}
STANDARDIZED = ("Z", "SPI", "SRI")  # unitless, read on a fixed ±3 scale
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
# three-panel layout (inches): edge margins and gap between maps, as in layout A1
EDGE_IN, GAP_IN, TITLE_IN = 0.1, 0.12, 0.2
BELOW_DETAILS_3_IN, BELOW_CLEAN_3_IN = 0.72, 0.5


def find_one(folder, pattern):
    """The single GeoTIFF in folder matching pattern."""
    hits = sorted(Path(folder).glob(pattern))
    if len(hits) != 1:
        raise FileNotFoundError(f"Expected one file {pattern} in {folder}, found {len(hits)}.")
    return hits[0]


def resolve_patterns(root, period, files):
    """
    Value, normal and anomaly files from explicit patterns (relative to root, with
    {period} and/or {year}; normal optional), for products outside the NASA folder
    layout. A NetCDF file holding several time steps (e.g. one year of months) is read
    at the period's time step.
    """
    root = Path(root)

    def one(key):
        if not files.get(key):
            return None
        pat = root / files[key].format(period=period, year=period[:4])
        return find_one(pat.parent, pat.name)

    when = period
    if re.fullmatch(r"\d{4}-\d{2}", period):
        year, mm = period.split("-")
        when = f"{MONTHS[int(mm) - 1]} {year}"
    return one("value"), one("normal"), one("anomaly"), when, when.split(" ")[0] if " " in when else ""


def resolve_files(root, period, kind):
    """
    Value, normal and anomaly files for a month ("YYYY-MM") or a year ("YYYY"), plus
    labels: when ("May 2024" / "2024"), base ("May" / "" for the normal's season).
    """
    root = Path(root)
    if re.fullmatch(r"\d{4}-\d{2}", period):
        year, mm = period.split("-")
        anomaly = find_one(root / f"MONTHLY_ANOMALY-{kind}", f"*_{period}.tif")
        p = normal_token(anomaly)
        value = find_one(root / "MONTHLY", f"*_{period}.tif")
        normal = find_one(root / "MONTHLY_NORMALS", f"*_MEAN-{mm}_*_{p}.tif")
        month = MONTHS[int(mm) - 1]
        return value, normal, anomaly, f"{month} {year}", month
    if re.fullmatch(r"\d{4}", period):
        anomaly = find_one(root / f"ANNUAL_ANOMALY-{kind}", f"*_{period}.tif")
        p = normal_token(anomaly)
        value = find_one(root / "ANNUAL", f"*_MEAN_*_{period}.tif")  # ANNUAL also holds STD
        normal = find_one(root / "ANNUAL_NORMALS", f"*_MEAN_*_{p}.tif")
        return value, normal, anomaly, period, ""
    raise ValueError(f"period must be 'YYYY-MM' or 'YYYY', got {period!r}")


def normal_token(path):
    """'2001U2021' from a name like ..._ANM-Z-2001U2021_..."""
    m = re.search(r"ANM-[AZR]-(\d{4}U\d{4})", Path(path).name)
    if not m:
        raise ValueError(f"No normal period in {Path(path).name}")
    return m.group(1)


def anomaly_style(style, kind):
    """
    Colours of an anomaly map: diverging, blue = positive, red = negative (all products),
    symmetric. Limits: explicit vmin/vmax win; else ±limit; standardized kinds default to
    ±3 with a tick every 1, so periods compare; relative anomalies cannot fall below -100 %.
    """
    acfg = dict(style)
    acfg.setdefault("cmap", "anomaly")
    acfg["symmetric"] = True
    limit = acfg.pop("limit", 3.0 if kind in STANDARDIZED else None)
    if limit and "vmin" not in acfg and "vmax" not in acfg:
        acfg["vmin"], acfg["vmax"] = -float(limit), float(limit)
    if kind == "R":
        acfg.setdefault("lower_bound", -100.0)
    if kind in STANDARDIZED and (acfg.get("vmin"), acfg.get("vmax")) == (-3.0, 3.0):
        acfg.setdefault("ticks", [-3, -2, -1, 0, 1, 2, 3])  # z bar reads -3 to +3
    return acfg


def main():
    parser = argparse.ArgumentParser(description="Value, normal and anomaly maps of one period.")
    add_common_args(parser)
    args = parser.parse_args()

    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    prod = cfg["product"]
    period = str(prod.get("period") or prod["month"])  # `month` kept for older configs
    kind = prod.get("anomaly", "Z").upper()
    if kind not in ANOMALY:
        raise ValueError(f"anomaly must be one of {list(ANOMALY)}, got {kind!r}")
    spec = ANOMALY[kind]
    show = cfg.get("figure", {}).get("panels", ["value", "anomaly"])
    if show not in (["value", "anomaly"], ["value", "normal", "anomaly"]):
        raise ValueError(f"panels must be [value, anomaly] or [value, normal, anomaly], got {show}")
    three = len(show) == 3

    if prod.get("files"):  # explicit patterns (e.g. CHIRPS)
        path_v, path_n, path_a, when, season = resolve_patterns(prod["root"], period, prod["files"])
    else:
        path_v, path_n, path_a, when, season = resolve_files(prod["root"], period, kind)
    if three and path_n is None:
        raise ValueError("Three maps need a normal; this product has none (use two panels).")
    try:
        span = normal_token(path_a).replace("U", "–")
    except ValueError:  # provider index without a normal period in its name
        span = prod.get("normal_period", "")
    if cfg.get("figure", {}).get("date_format", "iso") == "iso":
        # "2024-05" / "2024": sortable, fits frame-by-frame animations
        when = period
        season = period.split("-")[1] if "-" in period else ""
        normal_label = f"{span} ({season})" if season else span  # "2001–2021 (05)"
    else:  # "long": "May 2024" / "maio 2024", "May 2001–2021"
        if "-" in period:
            month_name = t("months_long")[int(period.split("-")[1]) - 1]
            when, season = f"{month_name} {period[:4]}", month_name
        normal_label = f"{season} {span}".strip()
    # anomaly title and colour-bar label in the figure's language
    spec = dict(spec, title=t(f"anomaly_{kind}"), label=t(f"anomaly_{kind}_label"))
    if prod.get("anomaly_name"):  # e.g. "SPI-1"
        spec = dict(spec, title=tr(prod["anomaly_name"]), label=tr(prod["anomaly_name"]))
    if prod.get("anomaly_statistic"):
        spec = dict(spec, statistic=prod["anomaly_statistic"], short=prod["anomaly_statistic"])
    unit, name = tr(prod.get("unit", "")), tr(prod["name"])
    short = tr(prod.get("short_name")) or name
    src = f" ({prod['source_short']})" if prod.get("source_short") else ""  # e.g. " (CHIRPS)"
    # anomalies computed in the warehouse (Z, A, R) are ours, not the provider's: no source
    # in their title; indices shipped by the provider (SPI) keep it
    src_a = src if spec.get("shipped") else ""

    ctx = load_map_context(cfg)
    crs, _, extent, _ = ctx
    view = cfg.get("view", {})
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    def source_cfg(path, role):
        """Raster reference; NetCDF: the period's time step and the configured variable."""
        ref = {"path": str(path)}
        if Path(path).suffix == ".nc":
            ref["time"] = f"{period}-01" if "-" in period else f"{period}-01-01"
            var = prod.get("variables", {}).get(role)
            if var:
                ref["variable"] = var
        return ref

    data = {"value": read_source(source_cfg(path_v, "value"), crs, extent, *grid),
            "anomaly": read_source(source_cfg(path_a, "anomaly"), crs, extent, *grid)}
    if three:
        data["normal"] = read_source(source_cfg(path_n, "normal"), crs, extent, *grid)
    if prod.get("mask_like_anomaly"):  # e.g. ERA5 land fields stored as 0 over the sea
        amask = np.ma.getmaskarray(data["anomaly"][0])
        for key in [k for k in ("value", "normal") if k in data]:
            arr, info = data[key]
            if arr.shape != amask.shape:
                raise ValueError(f"mask_like_anomaly: {key} grid {arr.shape} differs from the anomaly's {amask.shape}")
            data[key] = (np.ma.masked_where(amask, arr), info)

    # value and normal share one colour scale (unless set in the config)
    vstyle = dict(cfg.get("month_style", {}))
    for key in ("lower_bound", "upper_bound"):  # theoretical range of the product
        if key in prod:
            vstyle.setdefault(key, prod[key])
    if three and "vmin" not in vstyle and "vmax" not in vstyle and vstyle.get("cmap") != "qml":
        both = np.concatenate([data["value"][0].compressed(), data["normal"][0].compressed()])
        lo, hi = vstyle.get("auto_percentiles", [2, 98])
        vstyle["vmin"], vstyle["vmax"] = (float(v) for v in np.percentile(both, [lo, hi]))

    acfg = anomaly_style(cfg.get("anomaly_style", {}), kind)

    a_unit = unit if spec["unit"] == "product" else spec["unit"]
    source, statistic = prod.get("source", ""), prod.get("statistic", "monthly value")
    v_bar = f"{name} ({unit})" if unit else name
    a_bar = spec["label"] + (f" ({a_unit})" if a_unit else "")
    stacked = bool(cfg.get("figure", {}).get("stacked", False))  # one column, panels stacked
    if stacked:  # single-column titles: the short product name keeps them on one line
        name = short
    if three and not stacked:  # narrow panels: short titles, compact details
        panels = {
            "value": {"style": vstyle, "path": str(path_v), "title": t("title_value", name=short, src=src, when=when),
                      "colorbar_title": v_bar, "key": True,
                      "info_lines": [f"{source}, {statistic}"]},
            "normal": {"style": vstyle, "path": str(path_n), "title": t("title_normal", name=short, src=src, normal=normal_label),
                       "colorbar_title": v_bar, "key": False,
                       "info_lines": [f"Mean of {normal_label}"]},
            "anomaly": {"style": acfg, "path": str(path_a), "title": spec["title"] + src_a,
                        "colorbar_title": a_bar, "key": False,
                        "info_lines": [f"{spec['short']}, normal {normal_label}"]},
        }
    else:
        panels = {
            "value": {"style": vstyle, "path": str(path_v), "title": t("title_value", name=name, src=src, when=when),
                      "colorbar_title": v_bar, "key": True,
                      "details": {"source": source, "statistic": statistic, "period": when}},
            "normal": {"style": vstyle, "path": str(path_n) if path_n else "",
                       "title": t("title_normal", name=name, src=src, normal=normal_label),
                       "colorbar_title": v_bar, "key": False,
                       "details": {"source": source, "statistic": f"mean of {normal_label}",
                                   "period": normal_label}},
            "anomaly": {"style": acfg, "path": str(path_a),
                        "title": t("title_anomaly_vs", anomaly=spec["title"], src=src_a, span=span) if span
                        else t("title_anomaly_when", anomaly=spec["title"], src=src_a, when=when),
                        "colorbar_title": a_bar, "key": False,  # one key per figure
                        "details": {"source": prod.get("anomaly_source", source),
                                    "statistic": spec["statistic"],
                                    "period": f"{when}; normal {normal_label}" if span else when}},
        }
    order = [panels[k] for k in show]
    for letter, p in zip("abc", order):
        p["letter"] = letter
        override = tr(cfg.get("titles", {}).get(letter))  # optional title overrides
        if override:
            p["title"] = override

    out_dir = output_dir(cfg)
    tag = "_vs_normal_ANM-" if three else "_vs_ANM-"
    out_name = ((cfg.get("output", {}).get("name") or f"{path_v.stem}{tag}{kind}")
                + ("_stacked" if stacked else "") + aoi_suffix(cfg) + lang_suffix())
    collected, written = {}, []
    for details in passes(cfg):
        ratio = frame_ratio(extent)  # 1 for square frames; e.g. ~0.45 for a global map
        if stacked:
            fig, axes = fig_stacked(len(show), details, ratio, BELOW_DETAILS_IN, 0.55,
                                    room=outside_room(view))
        elif three:
            fig, axes = fig_maps(3, details, ratio, BELOW_DETAILS_3_IN, BELOW_CLEAN_3_IN,
                                 margin_in=EDGE_IN, gap_in=GAP_IN, room=outside_room(view))
        else:
            fig, axes = fig_maps(2, details, ratio, BELOW_DETAILS_IN, 0.55, room=outside_room(view))
        no_redraws(fig)
        for ax, key, panel in zip(axes, show, order):
            draw_map_panel(ax, cfg, ctx, *data[key], panel, details)
        written += emit(fig, cfg, out_dir / out_name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{out_name}.config.toml")
    write_meta(cfg, out_dir, out_name, collected, written, Path(__file__).name, [p["path"] for p in order])
    for key, panel in zip(show, order):
        log_values(key if key != "anomaly" else f"anomaly-{kind}", *data[key], panel.get("_stats"))


if __name__ == "__main__":
    main()
