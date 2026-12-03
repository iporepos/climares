"""
build.py
--------
Builds the in-situ catalog, figures and PDF, into the local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--only figures|pdf] [--match TEXT] [--jobs N]

The figures are defined in insitu-catalog.toml (script report-01/insitu.py). The text is in
insitu-catalog.tex; its numbers, tables included, are written from the results of the figures. The
comparison of the discharge databases is defined in discharge.toml (script discharge_compare.py), and the
rain maps of May 2024 in rain_grids.toml (script rain_grids.py).
Figures are rebuilt when their definition, the code or one of the databases change.
"""

import json
import sys
import tomllib
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import document as doc  # noqa: E402

FIGURES = ("weather", "rain", "stream", "catchments", "catchments_region", "check", "network")


def num(v, decimals=0):
    return f"{v:,.{decimals}f}".replace(",", "\\,")


def write_configs(cfg, out):
    """One config per figure, from the shared definition."""
    tokens = {"{warehouse}": cfg["paths"]["warehouse"], "{derived}": cfg["paths"]["derived"], "{figures}": str(out / "figures"),
              "{cache}": str(doc.REPORT / "cache")}

    def definition(name):
        text = doc.fill((HERE / name).read_text(encoding="utf-8"), tokens)
        base = tomllib.loads(text)
        stamps = {k: Path(p).stat() for k, p in base["paths"].items()}  # a new database rebuilds the figures
        return "".join(f"# {k}: {s.st_size} bytes, modified {int(s.st_mtime)}\n" for k, s in stamps.items()) + text, base

    text, base = definition("insitu-catalog.toml")
    configs = out / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    for old in configs.glob("*.toml"):
        old.unlink()
    for content in FIGURES:
        t = text
        for a, b in (('content = "weather"', f'content = "{content}"'), ('name = "insitu"', f'name = "{content}"')):
            if t.count(f"\n{a}\n") != 1:
                raise SystemExit(f"insitu-catalog.toml: expected one line {a}")
            t = t.replace(f"\n{a}\n", f"\n{b}\n")
        (configs / f"{content}.toml").write_text(t, encoding="utf-8")
    text = definition("discharge.toml")[0]
    (configs / "discharge.toml").write_text(text, encoding="utf-8")
    for a, b in (('content = "agreement"', 'content = "series"'), ('name = "discharge"', 'name = "discharge_series"')):
        if text.count(f"\n{a}\n") != 1:
            raise SystemExit(f"discharge.toml: expected one line {a}")
        text = text.replace(f"\n{a}\n", f"\n{b}\n")
    (configs / "discharge_series.toml").write_text(text, encoding="utf-8")
    text = definition("rain_grids.toml")[0]
    (configs / "rain_days.toml").write_text(text, encoding="utf-8")
    for a, b in (('content = "days"', 'content = "month"'), ('name = "rain_days"', 'name = "rain_month"')):
        if text.count(f"\n{a}\n") != 1:
            raise SystemExit(f"rain_grids.toml: expected one line {a}")
        text = text.replace(f"\n{a}\n", f"\n{b}\n")
    (configs / "rain_month.toml").write_text(text, encoding="utf-8")
    runs = [("insitu.py", f"{content}.toml") for content in FIGURES] + [
        ("discharge_compare.py", f"{n}.toml") for n in ("discharge", "discharge_series")] + [
        ("rain_grids.py", f"{n}.toml") for n in ("rain_days", "rain_month")]
    doc.write_runs(configs, runs)
    return runs, base


def discharge(figures, ldir):
    """Agreement table (discharge.tex) and the numbers of its section."""
    m = json.loads((figures / "discharge.meta.json").read_text(encoding="utf-8"))["public"]
    names = {"camels": "CAMELS-BR", "cabra": "CABra"}
    rows = [r for r in m["table"] if r["reference"] == "ana" and r["days"] == "all"]
    ldir.mkdir(parents=True, exist_ok=True)
    (ldir / "discharge.tex").write_text("".join(
        f"{r['gauge']} & {names[r['other']]} & {r['first_day'][:4]}--{r['last_day'][:4]} & {num(r['common_days'])} & {num(r['equal_pct'], 2)} & "
        f"{num(r['days_over_10_pct'])} & {num(r['volume_diff_pct'], 1).replace('-0.0', '0.0').replace('-', '$-$')} \\\\\n" for r in rows)
        + "\\bottomrule\n", encoding="utf-8")
    raw = [r for r in m["table"] if (r["reference"], r["other"], r["days"]) == ("ana", "camels", "raw")]
    cabra, peaks = next(r for r in rows if r["other"] == "cabra"), m["peaks"]["cabra"]
    top = peaks["largest"]
    zoom = json.loads((figures / "discharge_series.meta.json").read_text(encoding="utf-8"))["public"]["zoom"]
    day = date.fromisoformat(zoom["peak_day"])
    return {"ZoomDay": f"{day.day} {day:%B %Y}", "ZoomAna": num(zoom["peak"]["ana"]), "ZoomCabra": num(zoom["peak"]["cabra"]),
            "ZoomMean": num(100 * (zoom["mean"]["cabra"] / zoom["mean"]["ana"] - 1)), "CamelsRawDays": num(sum(r["common_days"] for r in raw)), "CabraEqual": num(cabra["equal_pct"]),
            "CabraVolume": num(cabra["volume_diff_pct"]), "PeakDiff": num(peaks["median_diff_pct"]),
            "PeakYears": f"{peaks['first']}--{peaks['last']}", "TopYear": str(top["year"]),
            "TopAna": num(top["reference"]), "TopCabra": num(top["other"])}


def rain_maps(figures):
    """Numbers of the rain maps: mean and largest cell of the Brazilian part of the region."""
    days, month = (json.loads((figures / f"{k}_RSH.meta.json").read_text(encoding="utf-8"))["public"]["panels"]
                   for k in ("rain_days", "rain_month"))
    top = max(days, key=lambda p: p["max"])
    day = date.fromisoformat(top["date"])
    values = {"DaysTotal": num(sum(p["mean"] for p in days)), "DaysMax": num(top["max"]), "DaysMaxDay": f"{day.day} {day:%B}"}
    s = month[0]
    values |= {"GaugesAna": num(s["stations"]["ana_rain"]), "GaugesInmet": num(s["stations"]["inmet_hourly"] + s["stations"]["inmet_daily"]),
               "GaugesMedian": num(s["median"]), "GaugesMax": num(s["max"])}
    for p in month[1:]:
        name = {"brdwgd_month": "Dwgd", "era5_month": "Era", "chirp_month": "Chirp"}[p["product"]]
        values |= {f"Month{name}": num(p["mean"]), f"Month{name}Max": num(p["max"])}
    return values


def build_pdf(cfg, out, base):
    figures, alias = out / "figures", base["view"]["aoi_alias"]
    m = {k: json.loads((figures / f"{k}_{alias}.meta.json").read_text(encoding="utf-8"))["public"] for k in FIGURES}
    values = {"Signature": cfg["output"].get("signature", ""), "Alias": alias}

    def both(name, c):
        values[name], values[f"{name}Region"] = num(c["all"]), num(c["region"])

    def total(kinds):
        return {k: sum(c[k] for c in kinds.values()) for k in ("all", "region")}

    weather, rain, stream, c = m["weather"]["kinds"], m["rain"], m["stream"], m["catchments"]
    both("Daily", weather["daily"])
    both("Hourly", weather["hourly"])
    both("Rain", total(rain["kinds"]))
    both("CamelsRain", rain["camels"])
    both("Stream", total(stream["kinds"]))
    for name, k in (("Both", "both"), ("Stage", "stage"), ("Flow", "flow")):
        both(f"Stream{name}", stream["kinds"][k])
        both(f"New{name}", c["new_gauge"][k])
    both("Cabra", stream["cabra"])
    both("Camels", stream["camels"])
    both("Published", c["published"])
    both("New", c["new"])
    for name, k in (("Ok", "ok"), ("Large", "large"), ("Small", "small"), ("Open", "open")):
        both(f"Check{name}", c["check"].get(k, {"all": 0, "region": 0}))
    values |= {"RainShared": num(rain["shared"]), "CabraShared": num(stream["cabra"]["shared"]), "CamelsShared": num(stream["camels"]["shared"]),
               "Network": num(stream["network"]["stream"]), "NoSeries": num(stream["network"]["without_series"]),
               "Quality": num(stream["network"]["quality"]), "CabraPolygons": num(c["published"]["cabra"]),
               "CamelsPolygons": num(c["published"]["camels"]), "BothPolygons": num(c["published"]["both"]),
               "Total": num(c["total"]), "Redone": num(c["redone"]), "Missing": num(c["gauges"]["all"] - c["total"]),
               "MedianPublished": num(c["median_km2"]["published"]), "MedianNew": num(c["median_km2"]["new"]),
               "TinyPublished": num(c["below_100_km2"]["published"]), "TinyNew": num(c["below_100_km2"]["new"]),
               "OkShare": num(100 * c["check"]["ok"]["all"] / c["new"]["all"])}
    peak = m["network"]["peak"]["country"]
    for name, k in (("Rain", "rain"), ("Stage", "stage"), ("Discharge", "discharge"), ("Hourly", "hourly"), ("Daily", "daily")):
        values |= {f"Peak{name}": num(peak[k]["stations"]), f"Peak{name}Year": str(peak[k]["year"])}
    values |= discharge(figures, out / "latex") | rain_maps(figures)
    doc.compile_tex(HERE / "insitu-catalog.tex", out, figures, values)


def main():
    args = doc.arguments(__doc__)
    cfg, out = doc.load(args.config)
    runs, base = write_configs(cfg, out)
    if args.only != "pdf" and not doc.rebuild(out / "configs", runs, args.jobs or cfg["output"]["jobs"], args.match):
        raise SystemExit("some figures failed")
    if args.only != "figures":
        build_pdf(cfg, out, base)


if __name__ == "__main__":
    main()
