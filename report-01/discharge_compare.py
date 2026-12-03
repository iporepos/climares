"""
discharge_compare.py
--------------------
The same stream gauges in three databases: ANA HIDRO-WS1 (reference), CAMELS-BR and CABra. Compares
the daily discharge day by day, for the gauges of [[gauges]], matched by ANA code.

Table (<name>.csv): for each gauge and pair of databases, the days in common, the share of equal
days (relative difference up to [compare] equal), of days within 1 %, of days more than 10 % apart,
and the difference in total volume over the common days; all days, then raw and revised ones.

Figure, [figure] content = "agreement", four panels:
  a  days with discharge of every gauge in each database
  b  discharge of CAMELS-BR and CABra divided by that of ANA, against the ANA discharge
  c  discharge against the stage of the same day (ANA), high stages only
  d  highest daily discharge of each year (years with at least [compare] min_days in the database)
b, c and d show one gauge, [figure] gauge.

Figure, content = "series": the daily discharge of that gauge in the three databases, one plot, zoomed on the
[compare] zoom_days days in which CABra and ANA differ most (largest sum of absolute differences),
with zoom_margin_days more on each side.

In every database the revised value of a day is used, else the raw one. No value is corrected.

Run::

    python discharge_compare.py --config configs/discharge_compare.local.toml [--lang pt] [--svg]
"""

import argparse
import sqlite3
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.dates import DayLocator, num2date
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

import figstyle as fs
from view_map import (add_common_args, dec, emit, get_lang, lang_suffix, load_config, output_dir, passes, save_config_copy,
                      tr, use_style, write_meta)

# database: revised column, raw column, further columns
COLUMNS = {"ana": ("q_daily_ana_revised", "q_daily_ana_raw", ", COALESCE(h_daily_ana_revised, h_daily_ana_raw) AS stage_cm"),
           "camels": ("q_daily_camels_controlled", "q_daily_camels_raw", ""),
           "cabra": ("q_daily_cabra_consistent", "q_daily_cabra_raw", "")}
PAIRS = (("ana", "camels"), ("ana", "cabra"), ("camels", "cabra"))


# DATA
# =======================================================================


def read_series(path, key, code):
    """Daily discharge of a gauge: q (m³/s), revised (or raw) and, for ANA, stage_cm."""
    revised, raw, more = COLUMNS[key]
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        d = pd.read_sql(f"SELECT datetime, COALESCE({revised}, {raw}) AS q, {revised} IS NOT NULL AS revised{more} FROM records "
                        f"WHERE site_id = (SELECT id FROM sites WHERE name = ?) AND COALESCE({revised}, {raw}) IS NOT NULL", con, params=(code,))
    finally:
        con.close()
    d.index = pd.to_datetime(d.pop("datetime"), unit="s")
    return d


def compare(a, b, equal):
    """Agreement of b with a on their common days."""
    both = a[["q", "revised"]].join(b[["q"]].rename(columns={"q": "other"}), how="inner")
    rows = {}
    for group, m in (("all", both), ("revised", both[both.revised == 1]), ("raw", both[both.revised == 0])):
        if len(m):
            gap = (m.other - m.q).abs()
            rows[group] = {"first_day": m.index.min().date(), "last_day": m.index.max().date(), "common_days": len(m),
                           "equal_pct": 100 * (gap <= equal * m.q).mean(), "within_1_pct": 100 * (gap <= 0.01 * m.q).mean(),
                           "days_over_10_pct": int((gap > 0.1 * m.q).sum()), "volume_diff_pct": 100 * (m.other.sum() / m.q.sum() - 1)}
    return rows


def yearly_max(d, min_days):
    g = d.q.groupby(d.index.year)
    return g.max()[g.size() >= min_days]


# FIGURE
# =======================================================================


def days_panel(ax, gauges, series, styles):
    """One strip per database and gauge, drawn where it has discharge."""
    step = {k: 0.26 * (1 - i) for i, k in enumerate(styles)}  # first database on top
    for row, g in enumerate(gauges):
        for k, s in styles.items():
            d = series[g["code"]][k]
            if len(d):
                start = np.flatnonzero(np.diff(d.index.values, prepend=np.datetime64("1800-01-01")) > np.timedelta64(1, "D"))
                stop = np.append(start[1:], len(d)) - 1
                year = d.index.year + (d.index.day_of_year - 1) / 365.25
                ax.broken_barh([(year[i], max(year[j] - year[i], 0.1)) for i, j in zip(start, stop)],
                               (-row + step[k] - 0.11, 0.22), color=s["color"], lw=0)
    ax.set_yticks([-r for r in range(len(gauges))], [g["name"] for g in gauges])
    ax.set_ylim(-len(gauges) + 0.45, 0.55)
    fs.style_axes(ax, "x")
    ax.tick_params(axis="y", length=0)


def widest_gap(reference, other, days):
    """First and last day of the window in which two series differ most."""
    gap = (other.q - reference.q).abs().dropna().asfreq("D").fillna(0).rolling(days).sum()
    last = gap.idxmax()
    return last - pd.Timedelta(days=days - 1), last


def series_figure(details, shown, s, styles, text, source, window):
    """Daily discharge of one gauge in the window, one line per database; gaps are left open."""
    width = fs.WIDTH_DOUBLE_MM * fs.MM
    left, right, title, h, below = 0.5, 0.06, 0.2, 2.4, 0.72 if details else 0.46
    height = title + h + below
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([left / width, below / height, (width - left - right) / width, h / height])
    looks = {"cabra": {"lw": 1.1, "zorder": 2}, "camels": {"lw": 3, "zorder": 3}, "ana": {"lw": 1, "zorder": 4}}  # CAMELS-BR lies under ANA
    for k, style in styles.items():
        q = s[k].q.asfreq("D")[window[0]:window[1]]
        ax.plot(q.index, q, color=style["color"], marker="o", ms=looks[k]["lw"] + 1, mec="none", label=tr(style["name"]), **looks[k])
    ax.set_xlim(window[0] - pd.Timedelta(days=1), window[1] + pd.Timedelta(days=1))
    ax.set_ylim(0)
    ax.xaxis.set_major_locator(DayLocator(bymonthday=(1, 11, 21)))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: num2date(v).strftime(text["date_format"])))
    ax.set_ylabel(text["discharge"], labelpad=2)
    fs.style_axes(ax)
    fs.panel_title(ax, "", text["series_title"].format(gauge=shown["name"]))
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=len(styles), frameon=False, labelcolor=fs.INK, borderaxespad=0)
    if details:
        fs.info(ax, f"Source: {source}\nRevised value of each day, else the raw one. Window with the largest sum of absolute "
                    f"differences between CABra and ANA, with a margin: {window[0]:%Y-%m-%d} to {window[1]:%Y-%m-%d}", -36)
    return fig


def peak_summary(reference, other):
    """Yearly maxima of `other` against those of the reference, over the years that both have."""
    m = pd.concat([reference.rename("reference"), other.rename("other")], axis=1).dropna()
    if m.empty:
        return None
    top = m.other.idxmax()
    return {"years": len(m), "first": int(m.index.min()), "last": int(m.index.max()),
            "median_diff_pct": float(100 * ((m.other / m.reference).median() - 1)),
            "largest": {"year": int(top), "reference": float(m.reference[top]), "other": float(m.other[top])}}


def main():
    parser = argparse.ArgumentParser(description="Daily discharge of the same gauges in ANA HIDRO-WS1, CAMELS-BR and CABra.")
    add_common_args(parser)
    args = parser.parse_args()
    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    gauges, styles, opts = cfg["gauges"], cfg["databases"], cfg["compare"]
    series = {g["code"]: {k: read_series(cfg["paths"][k], k, g["code"]) for k in COLUMNS} for g in gauges}
    rows = [{"code": g["code"], "gauge": g["name"], "reference": a, "other": b, "days": group, **r}
            for g in gauges for a, b in PAIRS
            for group, r in compare(series[g["code"]][a], series[g["code"]][b], opts["equal"]).items()]
    table = pd.DataFrame(rows)
    content = cfg["figure"]["content"]
    if content not in ("agreement", "series"):
        raise SystemExit(f"[figure] content: unknown {content!r}")
    out_dir = output_dir(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = cfg["output"]["name"]
    if content == "agreement":
        table.round(3).to_csv(out_dir / f"{name}.csv", index=False)
        print(table.round(2).to_string(index=False))

    shown = next(g for g in gauges if g["code"] == cfg["figure"]["gauge"])
    s = series[shown["code"]]
    label = {k: tr(v["name"]) for k, v in styles.items()}
    text = {k: tr(v) for k, v in cfg["labels"].items()}
    plain = FuncFormatter(lambda v, _: dec(f"{v:g}"))
    ratio = {k: s["ana"][["q", "stage_cm"]].join(s[k][["q"]].rename(columns={"q": "other"}), how="inner") for k in ("camels", "cabra")}
    margin = pd.Timedelta(days=opts["zoom_margin_days"])  # so that the floods at the ends are whole
    first, last = widest_gap(s["ana"], s["cabra"], opts["zoom_days"])
    window = first - margin, last + margin
    peaks = {k: yearly_max(d, opts["min_days"]) for k, d in s.items()}

    def dots(k, **kw):
        return {"ls": "", "marker": "o", "ms": 1.6, "mfc": styles[k]["color"], "mec": "none", **kw}

    def draw(details):
        if content == "series":
            return series_figure(details, shown, s, styles, text, cfg["details"]["source"], window)
        width = fs.WIDTH_DOUBLE_MM * fs.MM
        left, gap, right, title, h = 0.66, 0.52, 0.06, 0.2, 1.75
        w, below, between = (width - left - gap - right) / 2, 0.72 if details else 0.5, 0.36
        height = title + h + between + title + h + below
        fig = plt.figure(figsize=(width, height))
        axes = [fig.add_axes([(left + c * (w + gap)) / width, (below + (1 - r) * (h + between + title)) / height, w / width, h / height])
                for r in (0, 1) for c in (0, 1)]
        a, b, c, d = axes
        days_panel(a, gauges, series, styles)

        for k in ("cabra", "camels"):
            b.plot(ratio[k].q, ratio[k].other / ratio[k].q, **dots(k, zorder=3 if k == "camels" else 2))
        b.set_xscale("log")
        b.set_yscale("log")
        b.set_yticks([0.2, 0.5, 1, 2])
        b.yaxis.set_major_formatter(plain)
        b.xaxis.set_major_formatter(plain)
        b.set_xlabel(text["ana_discharge"], labelpad=1.5)
        b.set_ylabel(text["ratio"], labelpad=2)

        low = opts["stage_from_m"]
        for k, m in (("cabra", ratio["cabra"]), ("ana", ratio["cabra"].assign(other=ratio["cabra"].q))):
            m = m[m.stage_cm >= 100 * low]
            c.plot(m.stage_cm / 100, m.other, **dots(k, ms=2))
        c.set_xlabel(text["stage"], labelpad=1.5)
        c.set_ylabel(text["discharge"], labelpad=2)
        c.xaxis.set_major_formatter(plain)
        c.set_ylim(0)

        d.vlines(peaks["cabra"].index, peaks["ana"].reindex(peaks["cabra"].index), peaks["cabra"], color=styles["cabra"]["color"], lw=0.6)
        d.plot(peaks["cabra"].index, peaks["cabra"], **dots("cabra", ms=2.6))
        d.plot(peaks["ana"].index, peaks["ana"], **dots("ana", ms=2.6))
        d.plot(peaks["camels"].index, peaks["camels"], **dots("camels", ms=4, mfc="none", mec=styles["camels"]["color"], mew=0.5))
        d.set_ylabel(text["yearly_max"], labelpad=2)
        d.set_ylim(0)
        for ax in (b, c, d):
            fs.style_axes(ax)
            ax.minorticks_off()
        titles = (text["days_title"], text["ratio_title"], text["stage_title"], text["max_title"])
        for ax, letter, t in zip(axes, "abcd", titles):
            fs.panel_title(ax, letter, t.format(gauge=shown["name"]))
        handles = [Line2D([], [], ls="", marker="o", ms=3.5, mfc=styles[k]["color"], mec="none") for k in styles]
        fig.legend(handles, [label[k] for k in styles], loc="lower center", bbox_to_anchor=(0.5, (0.27 if details else 0.03) / height),
                   ncol=len(styles), frameon=False, labelcolor=fs.INK, handletextpad=0.2, columnspacing=1.4, borderaxespad=0)
        if details:
            fig.text(0.0, 0.03 / height, f"Source: {cfg['details']['source']}\nRevised value of each day, else the raw one. b, c: common days; "
                     f"d: years with at least {opts['min_days']} days", color=fs.INK_MUTED, fontsize=fs.INFO_PT, ha="left", va="bottom")
        return fig

    name += lang_suffix()
    zoom = {k: d.q[window[0]:window[1]] for k, d in s.items()}
    top = zoom["cabra"].idxmax()
    collected, written = {}, []
    for details in passes(cfg):
        written += emit(draw(details), cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name, [cfg["paths"][k] for k in COLUMNS],
               {"table": table.astype({"first_day": str, "last_day": str}).to_dict("records"),
                "peaks": {k: peak_summary(peaks["ana"], peaks[k]) for k in ("camels", "cabra")},
                "zoom": {"first": f"{window[0]:%Y-%m-%d}", "last": f"{window[1]:%Y-%m-%d}", "peak_day": f"{top:%Y-%m-%d}",
                         "peak": {k: float(z[top]) for k, z in zoom.items()}, "mean": {k: float(z.mean()) for k, z in zoom.items()}}})


if __name__ == "__main__":
    main()
