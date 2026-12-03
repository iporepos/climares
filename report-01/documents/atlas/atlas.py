"""
atlas.py
--------
Builder shared by the Atlas Águas documents (atlas-capitals/, atlas-rs/): runs the checks and the
maps of atlas-aguas/municipio_checks.py for the cities of the document, then writes the summary
table and the pages of each city, and compiles its report.tex.

Tracked sources: cities.toml and report.tex of each document; here checks.toml (limits of the
checks, options of the maps), atlas.sty (page style) and reading.tex (how to read the pages).
"""

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import document as doc  # noqa: E402

TOOL = doc.REPORT.parent / "atlas-aguas" / "municipio_checks.py"
SOURCES = {"surface": "surface", "surface_groundwater": "both", "groundwater": "groundwater"}


def tex(v):
    """Text safe for LaTeX; empty for missing values."""
    if not isinstance(v, str):
        return ""
    special = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(special.get(c, "\\" + c if c in "&%$#_{}" else c) for c in v)


def num(v, decimals=0):
    return "--" if pd.isna(v) else f"{v:,.{decimals}f}".replace(",", "\\,")


def area(v):
    """Area in km2: one decimal below 100."""
    return num(v, 1 if v < 100 else 0)


def map_files(folder, code):
    files = sorted(folder.glob(f"{code}_*.jpeg"), key=lambda p: p.stem.endswith("_ZOOM"))
    if len(files) != 2:
        raise SystemExit(f"maps of {code}: expected a full and a zoom view, found {len(files)}")
    return files


def summary(cities):
    rows = []
    for c in cities.itertuples():
        rows.append(" & ".join([str(c.rank), rf"\hyperref[city:{c.municipio_code}]{{{tex(c.municipio_name)} ({c.unidade_alias})}}",
                                num(c.population_urban / 1000), SOURCES.get(c.source_mix, tex(c.source_mix)), num(c.surface_percent), str(c.n_surface),
                                num(c.n_intakes_groundwater), area(c.provisioning_km2), num(c.m2_per_inhabitant),
                                num(c.n_flags) if c.n_flags else "--"]) + r" \\")
    return "\n".join(rows) + "\n"


def city_pages(c, shares, intakes, maps):
    """Facts, flags, supply shares and surface intakes of one city, then its two maps."""
    out = [rf"\city{{{tex(c.municipio_name)} ({c.unidade_alias})}}{{{c.municipio_code}}}",
           rf"\facts{{{num(c.population_urban)}}}{{{num(c.demand_ls)}}}{{{num(c.supply_coverage, 1)}}}"
           rf"{{{area(c.provisioning_km2)}}}{{{num(c.m2_per_inhabitant)}}}{{{tex(c.operator_name)}}}",
           r"\heading{Flags}"]
    flags = c.flags.split("; ") if isinstance(c.flags, str) else []
    out += [r"\begin{itemize}", *(rf"\item {tex(f[0].upper() + f[1:])}" for f in flags), r"\end{itemize}"] if flags else ["None."]
    out += [r"\heading{Supply shares}", r"\begin{sharestable}"]
    for s in shares.itertuples():
        out.append(" & ".join([tex(s.system_name), tex(s.source_name) or "--", "surface" if s.intake_type == "Superficial" else "groundwater",
                               num(s.covered_percent, 1), str(s.n_intakes_same_type)]) + r" \\")
    out += [r"\end{sharestable}", r"\heading{Surface intakes}"]
    if len(intakes):
        out.append(r"\begin{intakestable}")
        for i in intakes.itertuples():
            name = tex(i.intake_tradename if i.intake_tradename != "ND" else None) or tex(i.intake_name)
            out.append(" & ".join([name + (r" \emph{(minor)}" if i.minor else ""), tex(i.intake_name), tex(i.waterbody_name) or "--",
                                   area(i.catchment_area_km2), "by hand" if str(i.catchment_source).startswith("manual") else "automatic",
                                   area(i.reservoir_upland_km2)]) + r" \\")
        out.append(r"\end{intakestable}")
    else:
        out.append("None: groundwater only.")
    return "\n".join(out + [rf"\mappage{{{m.name}}}" for m in maps]) + "\n"


def build(folder, description):
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--only", choices=["figures", "pdf"], help="one step (pdf: uses the tables and maps already built)")
    args = parser.parse_args()
    cfg, out = doc.load(args.config)
    opts = cfg["output"]

    # config of the tool: cities of this document + shared checks and map options
    tokens = {f"{{{k}}}": v for k, v in cfg["paths"].items()} | {"{outputs}": str(out), "{python}": opts["atlas_python"],
                                                                "{map_author}": opts["map_author"]}
    text = doc.fill((folder / "cities.toml").read_text(encoding="utf-8") + "\n" + (HERE / "checks.toml").read_text(encoding="utf-8"), tokens)
    checks = tomllib.loads(text)
    if args.only != "pdf":
        config = out / "configs" / "checks.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(text, encoding="utf-8")
        for step in ("tables", "maps"):
            subprocess.run([sys.executable, str(TOOL), "--config", str(config), "--only", step], check=True)

    if args.only != "figures":
        cities, shares, intakes = (pd.read_csv(out / f"{n}.csv", encoding="utf-8-sig", dtype={"municipio_code": str})
                                   for n in ("cities", "shares", "intakes"))
        ldir = out / "latex"
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / "summary.tex").write_text(summary(cities), encoding="utf-8")
        (ldir / "cities.tex").write_text("\n".join(
            city_pages(c, shares[shares.municipio_code == c.municipio_code], intakes[intakes.municipio_code == c.municipio_code],
                       map_files(out / "maps", c.municipio_code)) for c in cities.itertuples()), encoding="utf-8")
        values = {"Signature": tex(opts.get("signature", "")), "Cities": len(cities), "Flagged": int((cities.n_flags > 0).sum()),
                  "Population": num(cities.population_urban.sum() / 1e6, 1), "Year": checks["cities"]["year"]}
        # limits of the checks, as \valLimit<Name>
        for k, v in checks["limits"].items():
            if not isinstance(v, list):
                name = re.sub(r"\d", "", "".join(w.capitalize() for w in k.split("_")))
                values[f"Limit{name}"] = num(v) if v >= 1000 else f"{v:g}"
        doc.compile_tex(folder / "report.tex", out, out / "maps", values, name=folder.name, inputs=HERE)
        print(f"{len(cities)} cities, {values['Flagged']} with flags")
