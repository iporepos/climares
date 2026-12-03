"""
build.py
--------
Builds the YAKU report, figures and PDF, into the local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--only figures|pdf] [--match TEXT] [--jobs N]

The text is in report.tex. Each figure has its definition in figures/<script>/<name>.toml, a
config of that report-01 script with placeholders for the local paths:
{warehouse}, {inputs}, {cache} ([paths] of the build config) and {figures} (<outputs>/figures).
Only figures whose definition or code changed are rebuilt.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import document as doc  # noqa: E402


def main():
    args = doc.arguments(__doc__)
    cfg, out = doc.load(args.config)
    figures, configs = out / "figures", out / "configs"
    if args.only != "pdf":
        configs.mkdir(parents=True, exist_ok=True)
        for old in configs.glob("*.toml"):
            old.unlink()
        tokens = {"{figures}": str(figures), **{f"{{{k}}}": v for k, v in cfg["paths"].items()}}
        runs = []
        for f in sorted((HERE / "figures").glob("*/*.toml")):
            name = f"{f.parent.name}_{f.name}"
            (configs / name).write_text(doc.fill(f.read_text(encoding="utf-8"), tokens), encoding="utf-8")
            runs.append((f"{f.parent.name}.py", name))
        doc.write_runs(configs, runs)
        if not doc.rebuild(configs, runs, args.jobs or cfg["output"]["jobs"], args.match):
            raise SystemExit("some figures failed")
    if args.only != "figures":
        doc.compile_tex(HERE / "report.tex", out, figures, name="yaku")


if __name__ == "__main__":
    main()
