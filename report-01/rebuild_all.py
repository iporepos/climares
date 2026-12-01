"""
rebuild_all.py
--------------
Rebuild every report-01 output from scratch: delete the output folders listed in the
config, then run each listed (script, config) pair in order with the project venv's
Python. Stops at the first failure.

Run::

    python rebuild_all.py --config rebuild_all.local.toml
"""

import argparse
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="Rebuild all report-01 outputs.")
    parser.add_argument("--config", required=True, help="TOML config file")
    args = parser.parse_args()
    file_config = Path(args.config).resolve()
    with open(file_config, "rb") as f:
        cfg = tomllib.load(f)
    base = file_config.parent

    for folder in cfg.get("clean", []):
        target = (base / folder).resolve()
        if HERE not in target.parents:  # never delete outside report-01
            raise ValueError(f"Refusing to delete {target}: not inside {HERE}")
        if target.exists():
            shutil.rmtree(target)
            print(f"clean  {target.relative_to(HERE)}")

    runs = cfg.get("runs", [])
    t_all = time.perf_counter()
    for k, run in enumerate(runs, 1):
        script, config = base / run["script"], base / run["config"]
        print(f"[{k}/{len(runs)}] {script.name} --config {config.name}", flush=True)
        t = time.perf_counter()
        done = subprocess.run([sys.executable, str(script), "--config", str(config)], cwd=base)
        if done.returncode != 0:
            sys.exit(f"failed: {script.name} --config {config.name}")
        print(f"        ok ({time.perf_counter() - t:.0f} s)")
    print(f"rebuilt {len(runs)} run(s) in {time.perf_counter() - t_all:.0f} s")


if __name__ == "__main__":
    main()
