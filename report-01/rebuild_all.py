"""
rebuild_all.py
--------------
Keep every report-01 output current, rebuilding only what changed.

A run (script + config) is rebuilt when:
  - the content of its config, its script, or any local module the script imports
    (e.g. view_map.py, figstyle.py) changed since its last successful build; or
  - one of the figure files it wrote is missing; or
  - it never ran, or its last build failed.
Otherwise it is skipped. State is kept in <state> (see the config).

Not tracked: the warehouse data (read-only). After reprocessing a dataset, use --force.

Run::

    python rebuild_all.py --config rebuild_all.local.toml              # only what changed
    python rebuild_all.py --config rebuild_all.local.toml --only chirps  # these runs, if changed
    python rebuild_all.py --config rebuild_all.local.toml --only chirps --force  # these, always
    python rebuild_all.py --config rebuild_all.local.toml --force      # clean + rebuild all
    python rebuild_all.py --config rebuild_all.local.toml --jobs 4     # runs in parallel
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPORT_RE = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)
SAVED_RE = re.compile(r"^(/\S+\.(?:jpg|svg|png|pdf))\s*$", re.M)


def local_deps(script, seen=None):
    """The script and, recursively, the local modules (same folder) it imports."""
    seen = set() if seen is None else seen
    if script in seen or not script.exists():
        return seen
    seen.add(script)
    for a, b in IMPORT_RE.findall(script.read_text(encoding="utf-8")):
        mod = HERE / f"{(a or b).split('.')[0]}.py"
        if mod.exists():
            local_deps(mod, seen)
    return seen


def fingerprint(script, config):
    """Hash of the config and all local code the run depends on."""
    h = hashlib.sha256()
    for f in sorted(local_deps(script)) + [config]:
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def run_one(script, config, base):
    t = time.perf_counter()
    done = subprocess.run([sys.executable, str(script), "--config", str(config)], cwd=base,
                          capture_output=True, text=True)
    return done, time.perf_counter() - t


def main():
    parser = argparse.ArgumentParser(description="Rebuild report-01 outputs that are out of date.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--only", action="append", default=[],
                        help="only runs whose script or config name contains this text (repeatable)")
    parser.add_argument("--force", action="store_true",
                        help="rebuild regardless of changes; without --only, also clean the output folders")
    parser.add_argument("--jobs", type=int, help="runs in parallel (default: config `jobs`, else 1)")
    args = parser.parse_args()

    file_config = Path(args.config).resolve()
    with open(file_config, "rb") as f:
        cfg = tomllib.load(f)
    base = file_config.parent
    state_file = (base / cfg.get("state", "outputs/.rebuild_state.json")).resolve()
    jobs = max(1, args.jobs or int(cfg.get("jobs", 1)))

    if args.force and not args.only:  # full clean rebuild
        for folder in cfg.get("clean", []):
            target = (base / folder).resolve()
            if HERE not in target.parents:  # never delete outside report-01
                raise ValueError(f"Refusing to delete {target}: not inside {HERE}")
            if target.exists():
                shutil.rmtree(target)
                print(f"clean  {target.relative_to(HERE)}")
        state = {}
    else:
        state = json.loads(state_file.read_text()) if state_file.exists() else {}

    todo, skipped = [], 0
    for run in cfg.get("runs", []):
        script, config = (base / run["script"]).resolve(), (base / run["config"]).resolve()
        key = f"{script.name} --config {config.name}"
        if args.only and not any(s in script.name or s in config.name for s in args.only):
            continue
        fp = fingerprint(script, config)
        prev = state.get(key, {})
        outputs_ok = prev.get("outputs") and all(Path(p).exists() for p in prev["outputs"])
        if not args.force and prev.get("fingerprint") == fp and outputs_ok:
            skipped += 1
            print(f"skip   {key} (up to date)")
            continue
        todo.append((key, script, config, fp))

    t_all = time.perf_counter()
    failed = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [(key, fp, pool.submit(run_one, script, config, base)) for key, script, config, fp in todo]
        for k, (key, fp, fut) in enumerate(futures, 1):
            done, secs = fut.result()
            if done.returncode == 0:
                outputs = SAVED_RE.findall(done.stdout)
                state[key] = {"fingerprint": fp, "outputs": outputs,
                              "built": time.strftime("%Y-%m-%d %H:%M:%S")}
                print(f"[{k}/{len(todo)}] built  {key} ({secs:.0f} s, {len(outputs)} files)")
            else:
                state.pop(key, None)
                failed.append(key)
                print(f"[{k}/{len(todo)}] FAILED {key}\n{done.stdout[-1500:]}{done.stderr[-3000:]}")
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(json.dumps(state, indent=1))  # after each run: interruptions keep progress

    print(f"built {len(todo) - len(failed)}, skipped {skipped}, failed {len(failed)} "
          f"in {time.perf_counter() - t_all:.0f} s")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
