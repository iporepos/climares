"""
month_anomaly.py
----------------
Two maps of one product for one month, side by side (double column, layout A1):

    a   the monthly value          b   its anomaly (default: z-score)

Files are found in the warehouse product folder by month:
``<root>/MONTHLY/*_<YYYY-MM>.tif`` and ``<root>/MONTHLY_ANOMALY-<K>/*_<YYYY-MM>.tif``.

Anomaly kinds (checked against the monthly normals):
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

import figstyle as fs
from view_map import BELOW_DETAILS_IN, draw_map_panel, load_config, load_map_context, log_values, output_dir, \
    read_source, use_style

ANOMALY = {
    "Z": {"title": "Z-score anomaly", "label": "z-score", "unit": None,
          "statistic": "z-score, (x − mean) / std"},
    "A": {"title": "Anomaly", "label": "anomaly", "unit": "product",
          "statistic": "absolute anomaly, x − mean"},
    "R": {"title": "Relative anomaly", "label": "relative anomaly", "unit": "%",
          "statistic": "relative anomaly, 100 (x − mean) / mean"},
}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def find_one(folder, month):
    """The single GeoTIFF in folder whose name ends with _<month>.tif."""
    hits = sorted(Path(folder).glob(f"*_{month}.tif"))
    if len(hits) != 1:
        raise FileNotFoundError(f"Expected one file for {month} in {folder}, found {len(hits)}.")
    return hits[0]


def normal_period(path):
    """'2001–2021' from a name like ..._ANM-Z-2001U2021_..."""
    m = re.search(r"ANM-[AZR]-(\d{4})U(\d{4})", Path(path).name)
    return f"{m.group(1)}–{m.group(2)}" if m else "unknown"


def main():
    parser = argparse.ArgumentParser(description="Monthly map and its anomaly, side by side.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--svg", action="store_true", help="also export SVG")
    args = parser.parse_args()

    cfg = load_config(args.config)
    use_style(cfg.get("page", {}))
    prod = cfg["product"]
    month, kind = prod["month"], prod.get("anomaly", "Z").upper()
    if kind not in ANOMALY:
        raise ValueError(f"anomaly must be one of {list(ANOMALY)}, got {kind!r}")
    spec = ANOMALY[kind]
    root = Path(prod["root"])
    path_month = find_one(root / "MONTHLY", month)
    path_anom = find_one(root / f"MONTHLY_ANOMALY-{kind}", month)
    year, mm = month.split("-")
    when = f"{MONTHS[int(mm) - 1]} {year}"
    period = normal_period(path_anom)
    unit = prod.get("unit", "")

    ctx = load_map_context(cfg)
    crs, _, extent, _ = ctx
    view = cfg.get("view", {})
    grid = (view.get("aggregate", 1), view.get("max_cells", 4_000_000))
    data_m, info_m = read_source({"path": str(path_month)}, crs, extent, *grid)
    data_a, info_a = read_source({"path": str(path_anom)}, crs, extent, *grid)

    # anomaly colours: diverging, blue = positive, red = negative (all products), symmetric
    acfg = dict(cfg.get("anomaly_style", {}))
    acfg.setdefault("cmap", "anomaly")
    acfg["symmetric"] = True
    # limits: explicit vmin/vmax win; else ±limit; z-scores default to ±3 so months compare
    limit = acfg.pop("limit", 3.0 if kind == "Z" else None)
    if limit and "vmin" not in acfg and "vmax" not in acfg:
        acfg["vmin"], acfg["vmax"] = -float(limit), float(limit)
    if kind == "Z" and (acfg.get("vmin"), acfg.get("vmax")) == (-3.0, 3.0):
        acfg.setdefault("ticks", [-3, -2, -1, 0, 1, 2, 3])  # z bar reads -3 to +3

    a_unit = unit if spec["unit"] == "product" else spec["unit"]
    source = prod.get("source", "")
    panels = [
        {"style": cfg.get("month_style", {}), "path": str(path_month), "letter": "a",
         "title": f"{prod['name']}, {when}",
         "colorbar_title": f"{prod['name']} ({unit})" if unit else prod["name"],
         "details": {"source": source, "statistic": prod.get("statistic", "monthly value"),
                     "period": when},
         "key": True},
        {"style": acfg, "path": str(path_anom), "letter": "b",
         "title": f"{spec['title']} vs {period} normal",
         "colorbar_title": f"{spec['label'].capitalize()}" + (f" ({a_unit})" if a_unit else ""),
         "details": {"source": source, "statistic": spec["statistic"],
                     "period": f"{when}; normal {period} ({MONTHS[int(mm) - 1]})"},
         "key": False},  # one key per figure: same lines in both maps
    ]
    for p in panels:  # optional title overrides from the config
        override = cfg.get("titles", {}).get(p["letter"])
        if override:
            p["title"] = override

    out_dir = output_dir(cfg)
    name = cfg.get("output", {}).get("name") or f"{path_month.stem}_vs_ANM-{kind}"
    for details in (True, False):
        fig, axes = fs.fig_two_maps(details, below_details_in=BELOW_DETAILS_IN, below_clean_in=0.55)
        for ax, data, info, panel in zip(axes, (data_m, data_a), (info_m, info_a), panels):
            draw_map_panel(ax, cfg, ctx, data, info, panel, details)
        print(*fs.save(fig, fs.clean_name(out_dir / name, details), svg=args.svg), sep="\n")
        plt.close(fig)
    shutil.copyfile(cfg["_config_path"], out_dir / f"{name}.config.toml")
    log_values("month", data_m, info_m, panels[0].get("_stats"))
    log_values(f"anomaly-{kind}", data_a, info_a, panels[1].get("_stats"))


if __name__ == "__main__":
    main()
