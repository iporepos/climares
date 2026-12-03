"""
rsh_vi_normals.py
-----------------
Normals, z-scores and yearly means of an RSH 250 m vegetation index, recomputed from its
monthly maps, in the folder layout and file names of the warehouse product:

    MONTHLY          link to the warehouse folder (read only)
    MONTHLY_NORMALS  mean and standard deviation per calendar month over the baseline
    MONTHLY_ANOMALY-Z   100 (x - mean) / std
    ANNUAL           mean of the year's months; ANNUAL_NORMALS, ANNUAL_ANOMALY-Z from those

Why: the derived folders of RSH-MODIS-NDVI-250 V200 hold EVI, not NDVI (see MEMORY.md).
The population standard deviation (n) is used, as in the warehouse. `check = true` writes
nothing: it compares the result with the stored files (valid for EVI).

Run::

    python rsh_vi_normals.py --config rsh_vi_normals.local.toml
"""

import argparse
import re
import tomllib
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import rasterio

warnings.filterwarnings("ignore", category=RuntimeWarning)  # cells without data


def read(path):
    with rasterio.open(path) as src:
        a = src.read(1).astype("float32")
        if src.nodata is not None and np.isfinite(src.nodata):
            a[a == src.nodata] = np.nan
        return a, src.profile


def write(path, a, profile, kind):
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "z":  # int16, z x 100
        a = np.where(np.isfinite(a), np.clip(np.round(a * 100), -32766, 32766), 32767).astype("int16")
        prof = dict(profile, dtype="int16", nodata=32767, predictor=2)
    else:
        prof = dict(profile, dtype="float32", nodata=np.nan, predictor=3)
    prof.update(driver="GTiff", compress="deflate", tiled=True, blockxsize=512, blockysize=512)
    tmp = path.with_suffix(".part")
    with rasterio.open(tmp, "w", **prof) as dst:
        dst.write(a.astype(prof["dtype"]), 1)
    tmp.rename(path)


def compare(new, path, scale=1.0):
    old, _ = read(path)
    ok = np.isfinite(new) & np.isfinite(old)
    d = np.abs(new[ok] * scale - old[ok])
    print(f"check  {path.name}: p50 |diff| {np.median(d):.3g}, p99 {np.percentile(d, 99):.3g} (stored units), "
          f"cells with data in only one {np.mean(np.isfinite(new) != np.isfinite(old)):.2%}", flush=True)


def zscore(x, mean, std):
    return np.where(std > 0, (x - mean) / std, np.nan)


def month_task(args):
    """Normals and z-scores of one calendar month."""
    root, out, var, (y0, y1), mm, check = args
    files = {int(re.search(r"_(\d{4})-\d\d\.tif$", f.name)[1]): f for f in (root / "MONTHLY").glob(f"*_*-{mm:02d}.tif")}
    base = [read(files[y])[0] for y in range(y0, y1 + 1)]  # a missing baseline year stops here
    profile = read(files[y0])[1]
    base = np.stack(base)
    mean, std = np.nanmean(base, axis=0), np.nanstd(base, axis=0)
    del base
    p = f"{y0}U{y1}"
    names = {"MEAN": mean, "STD": std}
    for stat, a in names.items():
        f = f"MONTHLY_NORMALS/RSH_MODIS_{var}_{stat}-{mm:02d}_250_01C_{p}.tif"
        compare(a, root / f) if check else write(out / f, a, profile, "mean")
    for y, f in sorted(files.items()):
        name = f"MONTHLY_ANOMALY-Z/RSH_MODIS_{var}_ANM-Z-{p}_250_01C_{y}-{mm:02d}.tif"
        if check and y != y1:
            continue
        z = zscore(read(f)[0], mean, std)
        compare(z, root / name, 100) if check else write(out / name, z, profile, "z")
    return mm


def year_task(args):
    root, year = args
    months = [read(f)[0] for f in sorted((root / "MONTHLY").glob(f"*_{year}-??.tif"))]
    return year, np.nanmean(np.stack(months), axis=0)


def main():
    parser = argparse.ArgumentParser(description="Normals and z-scores of an RSH vegetation index.")
    parser.add_argument("--config", required=True, help="TOML config file")
    path = Path(parser.parse_args().config).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    root, out = Path(cfg["root"]), (path.parent / cfg["out"]).resolve()
    var, span, check, jobs = cfg["variable"], cfg["baseline"], cfg.get("check", False), cfg.get("jobs", 4)
    if not check:
        out.mkdir(parents=True, exist_ok=True)
        if not (out / "MONTHLY").exists():
            (out / "MONTHLY").symlink_to(root / "MONTHLY")
    with ProcessPoolExecutor(jobs) as pool:
        for mm in pool.map(month_task, [(root, out, var, span, m, check) for m in cfg.get("months", range(1, 13))]):
            print(f"month {mm:02d} done", flush=True)
        years = range(cfg["years"][0], cfg["years"][1] + 1)
        annual = dict(pool.map(year_task, [(root, y) for y in years]))
    profile = read(next((root / "MONTHLY").glob("*.tif")))[1]
    base = np.stack([annual[y] for y in range(span[0], span[1] + 1)])
    mean, std = np.nanmean(base, axis=0), np.nanstd(base, axis=0)
    p = f"{span[0]}U{span[1]}"
    for stat, a in (("MEAN", mean), ("STD", std)):
        f = f"ANNUAL_NORMALS/RSH_MODIS_{var}_{stat}_250_01C_{p}.tif"
        compare(a, root / f) if check else write(out / f, a, profile, "mean")
    for y, a in annual.items():
        if check and y != span[1]:
            continue
        f, g = f"ANNUAL/RSH_MODIS_{var}_MEAN_250_01C_{y}.tif", f"ANNUAL_ANOMALY-Z/RSH_MODIS_{var}_ANM-Z-{p}_250_01C_{y}.tif"
        z = zscore(a, mean, std)
        if check:
            compare(a, root / f)
            compare(z, root / g, 100)
        else:
            write(out / f, a, profile, "mean")
            write(out / g, z, profile, "z")
    print("done")


if __name__ == "__main__":
    main()
