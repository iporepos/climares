"""
lulc_index_run.py
-----------------
LULC index rasters (fraction of each cell covered by a group of classes: natural cover,
agriculture, forest, silviculture, urban) for a region mapped by MapBiomas, e.g. the
yearly Plata basin maps of ``plata-lulc/``, in the format of the BRAZIL-LULC-MB-INDEX
product.

The computation itself is done by the external ``lulc_index.py`` (the lulc-index
project), given by path in the config. This tool:

* builds that script's JSON spec from the config and the harmonized class table:
  each index's class list is the set of codes flagged 1 in the table column of the
  same name, so class lists are never typed by hand;
* writes the spec next to the outputs (``<spec_id>.spec.json``) and runs the script on
  it, with this interpreter;
* checks that every expected output exists (the script logs failures but exits 0) and
  records the run in ``<spec_id>.run.json``: spec, script hash, source file stamps.

Rebuild rule: each year is recorded with its source file stamp, the spec fingerprint and
the script hash. A year whose record differs (or has none) is recomputed; missing
outputs are added; ``--force`` recomputes every year in range.

Each region has its own grid (that of its source rasters): no snapping to the Brazil
product's grid.

Run::

    python lulc_index_run.py --config plata.local.toml [--years 2020 2023] [--force] [--dry-run]
"""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path

SCRIPT = Path(__file__).resolve()


def load_config(path):
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_dir"] = path.parent
    return cfg


def rel(cfg, p):
    p = Path(p)
    return p if p.is_absolute() else (cfg["_dir"] / p).resolve()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp(path):
    st = Path(path).stat()
    return [st.st_size, int(st.st_mtime)]


def read_table(path):
    """Class table rows (CSV with '#' comment lines)."""
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(line for line in f if not line.startswith("#"))
                if r["code"].strip()]


def index_classes(rows, alias, table_path):
    if alias not in rows[0]:
        raise SystemExit(f"index {alias}: no column '{alias}' in {table_path}")
    codes = sorted(int(r["code"]) for r in rows if r[alias].strip() == "1")
    if not codes:
        raise SystemExit(f"index {alias}: no class flagged in {table_path}")
    return codes


def build_spec(cfg, years, table_path, rows):
    src, out = cfg["source"], cfg["output"]
    indices = {}
    for alias, idx in cfg["indices"].items():
        entry = {"name": idx["name"], "classes": index_classes(rows, alias, table_path)}
        if idx.get("qml"):
            q = rel(cfg, idx["qml"])
            if not q.exists():
                raise SystemExit(f"index {alias}: style not found: {q}")
            entry["qml"] = str(q)
        indices[alias] = entry
    spec = {
        "meta": {
            "spec_id": cfg["spec_id"],
            "description": cfg.get("description", ""),
            "source_legend": f"{table_path.name} (sha256 {sha256(table_path)[:12]})",
            "notes": cfg.get("notes", ""),
            "generated_by": f"{SCRIPT.name} from {cfg['_config_name']}",
        },
        # no "years" list: lulc_index.py --overwrite hides files listed that way (it patches
        # Path.exists); it discovers the files by pattern and is called with --year instead
        "source": {"dir": str(rel(cfg, src["dir"])), "pattern": src["pattern"],
                   "nodata": int(src.get("nodata", 0)),
                   "crs": src.get("crs", "EPSG:4326")},
        "output": {"dir": str(rel(cfg, out["dir"])), "naming": out["naming"],
                   "dtype": out.get("dtype", "uint8"),
                   "scale_factor": out.get("scale_factor", 100),
                   "nodata": out.get("nodata", 255), "crs": src.get("crs", "EPSG:4326")},
        "resolutions": dict(cfg["resolutions"]),
        "indices": indices,
    }
    proc = cfg.get("processing")
    if proc:
        spec["processing"] = {"tile_size": int(proc.get("tile_size", 100)),
                              "workers": int(proc.get("workers", 1))}
    return spec


def expected_outputs(spec, year):
    out = spec["output"]
    return [Path(out["dir"]) / out["naming"].format(
                spec_id=spec["meta"]["spec_id"], alias=a, year=year, resolution=r)
            for a in spec["indices"] for r in spec["resolutions"]]


def run_script(python, script, spec_path, extra, dry):
    cmd = [python, str(script), "-s", str(spec_path), *extra]
    print("$ " + " ".join(cmd[1:]), flush=True)
    if not dry:
        subprocess.run(cmd, check=True)


def main():
    parser = argparse.ArgumentParser(description="LULC index rasters via the external lulc_index.py.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--years", nargs=2, type=int, metavar=("FIRST", "LAST"), help="override the year range")
    parser.add_argument("--force", action="store_true", help="recompute every output")
    parser.add_argument("--dry-run", action="store_true", help="write the spec, print the commands, compute nothing")
    args = parser.parse_args()
    cfg = load_config(args.config)
    cfg["_config_name"] = Path(args.config).name

    script = rel(cfg, cfg["lulc_index_script"])
    if not script.exists():
        raise SystemExit(f"lulc_index_script not found: {script}")
    python = cfg.get("python") or sys.executable
    table_path = rel(cfg, cfg["classes"])
    rows = read_table(table_path)

    first, last = args.years or cfg["years"]
    src_dir = rel(cfg, cfg["source"]["dir"])
    files = {}
    for y in range(first, last + 1):
        p = src_dir / cfg["source"]["pattern"].format(year=y)
        if p.exists():
            files[y] = p
        else:
            print(f"{y}: skipped, no source file {p.name}")
    if not files:
        raise SystemExit("no source file for any year")
    years = sorted(files)

    spec = build_spec(cfg, years, table_path, rows)
    out_dir = Path(spec["output"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    spec_path = out_dir / f"{cfg['spec_id']}.spec.json"
    spec_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for alias, idx in spec["indices"].items():
        print(f"{alias}: {idx['name']}: classes {idx['classes']}")

    # per-year record: [source stamp, spec fingerprint, script hash]
    run_path = out_dir / f"{cfg['spec_id']}.run.json"
    last_run = json.loads(run_path.read_text()) if run_path.exists() else {}
    spec_core = {k: v for k, v in spec.items() if k not in ("source", "meta")}
    spec_core["source"] = dict(spec["source"])
    spec_core["meta"] = {k: v for k, v in spec["meta"].items() if k != "generated_by"}
    fp = hashlib.sha256(json.dumps(spec_core, sort_keys=True).encode()).hexdigest()
    script_sha = sha256(script)
    record = {str(y): [stamp(p), fp, script_sha] for y, p in files.items()}
    old = last_run.get("years", {})
    stale = [y for y in years if args.force or old.get(str(y)) != record[str(y)]]

    # one call per year: stale years with outputs are overwritten, missing outputs added
    for y in years:
        have = [p.exists() for p in expected_outputs(spec, y)]
        if y in stale and any(have):
            print(f"{y}: source, spec or script changed (or not recorded), recomputing", flush=True)
            run_script(python, script, spec_path, ["--year", str(y), "--overwrite"], args.dry_run)
        elif not all(have):
            run_script(python, script, spec_path, ["--year", str(y)], args.dry_run)
    if args.dry_run:
        print(f"dry run: spec written to {spec_path}")
        return

    missing = [p for y in years for p in expected_outputs(spec, y) if not p.exists()]
    if missing:
        for p in missing[:10]:
            print(f"missing: {p.name}")
        raise SystemExit(f"{len(missing)} expected output(s) missing; run not recorded")

    run_path.write_text(json.dumps({
        "spec_id": cfg["spec_id"], "updated": datetime.now().isoformat(timespec="seconds"),
        "fingerprint": fp, "lulc_index_script": str(script), "script_sha256": script_sha,
        "class_table": str(table_path), "class_table_sha256": sha256(table_path),
        "years": dict(sorted((old | record).items())),
    }, indent=1) + "\n", encoding="utf-8")
    print(f"done: {len(years) * len(spec['indices']) * len(spec['resolutions'])} output(s) in {out_dir}")


if __name__ == "__main__":
    main()
