"""
document.py
-----------
Helpers shared by the documents (raster-catalog/, yaku/, atlas-*/): local config and path placeholders, figures
(through the report's rebuild_all.py, only what changed), LaTeX build.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1]  # figure scripts, rebuild_all.py


def arguments(doc):
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--only", choices=["figures", "pdf"], help="one step (pdf: uses the figures already built)")
    parser.add_argument("--match", default="", help="figures: only those whose name contains this text")
    parser.add_argument("--jobs", type=int, help="figures built in parallel (default: [output] jobs)")
    return parser.parse_args()


def load(path):
    """The build config, with the output folder and every [paths] entry made absolute."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["paths"] = {k: str((path.parent / v).resolve()) for k, v in cfg["paths"].items()}
    return cfg, (path.parent / cfg["output"]["dir"]).resolve()


def fill(obj, tokens):
    """Replace each key of tokens by its value in every string of obj."""
    if isinstance(obj, str):
        for k, v in tokens.items():
            obj = obj.replace(k, v)
        return obj
    if isinstance(obj, list):
        return [fill(o, tokens) for o in obj]
    if isinstance(obj, dict):
        return {k: fill(v, tokens) for k, v in obj.items()}
    return obj


def write_runs(configs, runs, lang="en"):
    """<configs>/runs.toml for rebuild_all.py; runs = (script name, config name) pairs."""
    text = [f'jobs = 1\nlangs = [{json.dumps(lang)}]\nstate = "../.state.json"\nclean = []\n']
    for script, config in runs:
        text.append(f"[[runs]]\nscript = {json.dumps(str(REPORT / script))}\nconfig = {json.dumps(config)}\n")
    (configs / "runs.toml").write_text("\n".join(text), encoding="utf-8")


def rebuild(configs, runs, jobs, match=""):
    """Run rebuild_all.py on the runs whose config name contains `match`, one script after the
    other (two scripts may fill the same cached series: never together). True when none failed."""
    ok = True
    for script in dict.fromkeys(s for s, _ in runs):
        names = [n for s, n in runs if s == script and match in n]
        if names:
            print(f"== {script}", flush=True)
            cmd = [sys.executable, str(REPORT / "rebuild_all.py"), "--config", str(configs / "runs.toml"),
                   "--jobs", str(jobs), *(x for n in names for x in ("--only", n))]
            ok &= subprocess.run(cmd, cwd=REPORT).returncode == 0
    return ok


def compile_tex(source, out, graphics, values=None, name=None, inputs=None):
    """Compile a tracked .tex in <out>/latex/, with values.tex (\\val<Name> macros, \\graphicspath).
    `inputs`: folder of further tracked files that it reads."""
    name, ldir = name or source.stem, out / "latex"
    ldir.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, ldir / f"{name}.tex")
    (ldir / "values.tex").write_text(
        "% Written by build.py: do not edit\n"
        + "".join(f"\\newcommand{{\\val{k}}}{{{v}}}\n" for k, v in (values or {}).items())
        + f"\\graphicspath{{{{{graphics.as_posix()}/}}}}\n", encoding="utf-8")
    env = {**os.environ, "TEXINPUTS": f"{inputs}:"} if inputs else None
    done = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"{name}.tex"],
                          cwd=ldir, env=env, capture_output=True, text=True, errors="replace")
    if done.returncode:
        print(done.stdout[-3000:])
        raise SystemExit("LaTeX failed")
    pdf = out / f"{name}.pdf"
    shutil.move(ldir / f"{name}.pdf", pdf)
    print(f"pdf: {pdf} ({pdf.stat().st_size / 1e6:.0f} MB)")
