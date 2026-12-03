"""
build.py
--------
Builds the urban supply catalog, figures and PDF, into the local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--only figures|pdf] [--match TEXT] [--jobs N]

The figures are defined in urban-supply-catalog.toml (script report-01/urban_supply.py): intakes,
catchments and dependency maps of Brazil and the RSH, the scatter of the chosen cities, and one
figure for each city. The text is in urban-supply-catalog.tex; its numbers and the pages of the
cities are written from the results. Figures are rebuilt when their definition, the code or the
Atlas database change. The contributing areas and the dependency raster come from
methods/urban-dependency, run first with its own config ([paths] dependency).
"""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import document as doc  # noqa: E402

METHOD = doc.REPORT.parent / "methods" / "urban-dependency"
sys.path.insert(0, str(METHOD))
import urban_dependency  # noqa: E402

SCRIPT = "urban_supply.py"
MAPS = ("intakes", "catchments", "dependency", "cities")


def num(v, decimals=0):
    return f"{v:,.{decimals}f}".replace(",", "\\,")


def area(v):
    return num(v, 1 if v < 100 else 0)


def run_dependency(cfg, compute):
    """Run methods/urban-dependency with its own config (nothing to do when current); path of its raster."""
    config = Path(cfg["paths"]["dependency"])
    if compute:
        subprocess.run([sys.executable, str(METHOD / "urban_dependency.py"), "--config", str(config)], check=True)
    return urban_dependency.results(urban_dependency.load_config(config))[0]


def write_configs(cfg, out, supply):
    """One config per figure, from the shared definition."""
    tokens = {"{warehouse}": cfg["paths"]["warehouse"], "{supply}": str(supply.with_suffix("")), "{figures}": str(out / "figures")}
    text = doc.fill((HERE / "urban-supply-catalog.toml").read_text(encoding="utf-8"), tokens)
    base = tomllib.loads(text)
    db = Path(base["paths"]["atlas"]).stat()
    made = json.loads(supply.with_suffix(".meta.json").read_text(encoding="utf-8"))["fingerprint"]
    # a new database or dependency raster rebuilds the figures
    text = f"# database: {db.st_size} bytes, modified {int(db.st_mtime)}; dependency: {made}\n" + text
    configs = out / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    for old in configs.glob("*.toml"):
        old.unlink()
    runs = []
    for content, code in [(m, "") for m in MAPS] + [("city", c["code"]) for c in base["cities"]]:
        t = text
        for a, b in (('content = "intakes"', f'content = "{content}"'), ('city = ""', f'city = "{code}"'),
                     ('name = "urban-supply"', f'name = "{content}"')):
            if t.count(f"\n{a}\n") != 1:
                raise SystemExit(f"urban-supply-catalog.toml: expected one line {a}")
            t = t.replace(f"\n{a}\n", f"\n{b}\n")
        name = "_".join(x for x in (content, code) if x) + ".toml"
        (configs / name).write_text(t, encoding="utf-8")
        runs.append((SCRIPT, name))
    doc.write_runs(configs, runs)
    return runs, base


def build_pdf(cfg, out, base):
    figures, alias, ldir = out / "figures", base["view"]["aoi_alias"], out / "latex"
    meta = {m: json.loads((figures / f"{m}_{alias}.meta.json").read_text(encoding="utf-8"))["public"] for m in MAPS}
    cities = meta["cities"]["cities"]
    ldir.mkdir(parents=True, exist_ok=True)
    (ldir / "table.tex").write_text("".join(
        f"{c['number']} & \\hyperref[city:{c['code']}]{{{c['name']} ({c['state']})}} & {num(c['population'])} & {area(c['area_km2'])} & "
        f"{num(c['m2_per_inhabitant'])} & {c['intakes']} & {100 * c['share_lower']:.0f} \\\\\n" for c in cities) + "\\bottomrule\n", encoding="utf-8")
    pages = []
    for c in cities:
        f = next(figures.glob(f"city_{c['code']}_*_{alias}_clean.jpg"))
        pages.append(f"\\cityfigure{{{c['name']} ({c['state']})}}{{{c['code']}}}{{{f.name}}}{{{num(c['population'])}}}"
                     f"{{{area(c['area_km2'])}}}{{{num(c['m2_per_inhabitant'])}}}{{{c['intakes']}}}\n")
    (ldir / "cities.tex").write_text("".join(pages), encoding="utf-8")
    i, a = meta["intakes"], meta["catchments"]
    values = {"Signature": cfg["output"].get("signature", ""), "Alias": alias, "Year": base["figure"]["year"],
              "Intakes": num(i["intakes"]), "IntakesRegion": num(i["intakes_region"]), "People": num(i["people"] / 1e6, 1),
              "PeopleRegion": num(i["people_region"] / 1e6, 1), "Median": num(a["median_km2"]), "MedianRegion": num(a["median_km2_region"]),
              "Municipalities": num(meta["cities"]["municipalities"]), "MunicipalitiesRegion": num(meta["cities"]["municipalities_region"])}
    doc.compile_tex(HERE / "urban-supply-catalog.tex", out, figures, values)


def main():
    args = doc.arguments(__doc__)
    cfg, out = doc.load(args.config)
    supply = run_dependency(cfg, args.only != "pdf")
    runs, base = write_configs(cfg, out, supply)
    if args.only != "pdf" and not doc.rebuild(out / "configs", runs, args.jobs or cfg["output"]["jobs"], args.match):
        raise SystemExit("some figures failed")
    if args.only != "figures":
        build_pdf(cfg, out, base)


if __name__ == "__main__":
    main()
