"""
plata_lulc.py
-------------
Land use and land cover of the Plata basin, one map per year, assembled from the
MapBiomas national products (Brazil, Argentina, Paraguay, Uruguay, Bolivia).

All MapBiomas products share one 30 m geographic grid (EPSG:4326, 0.00026949°), so
the merge copies pixels: no resampling. For every year:

* the output grid is the common grid cropped to the basin bounds; pixels outside the
  basin polygon are 0 (nodata);
* inside, each pixel takes the first source in the priority order ([[sources]] order
  in the config) that has data there (code > 0). Borders between national products
  overlap a little; the priority decides them;
* class codes are kept as each source has them: the shared pan-MapBiomas codes. One
  band only: the meaning of each code (label, colour, index membership) comes from the
  harmonized class table (``classes`` in the config, e.g. ``mapbiomas_classes.csv``).

Outputs per year, in output.dir: ``<name>.tif`` (uint8, single band, tiled, zstd by
default, overviews), ``<name>.qml`` (QGIS style: codes present, colours and labels of
the class table), and ``<name>.meta.json`` (sources and their files, priority, exact
pixel counts and areas in km² by source and class: the source of each pixel is known
while merging, it is just not stored in the raster). ``plata_lulc_areas.csv`` gathers
the areas of all years.

A year is rebuilt only when its sources, the polygon, the config or this script
changed (fingerprint in its .meta.json), or with --force.

Run::

    python plata_lulc.py --config config.local.toml [--years 2020 2023] [--force]
"""

import argparse
import csv
import hashlib
import json
import math
import re
import time
import tomllib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from xml.sax.saxutils import quoteattr

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely.geometry import box

VERSION = 2  # bump when the merge rules change (forces a rebuild)
R_AUTHALIC = 6_371_007.181  # m, sphere of equal area to the WGS84 ellipsoid
SCRIPT = Path(__file__).resolve()


# ---------------------------------------------------------------- inputs

def load_config(path):
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_dir"] = path.parent
    return cfg


def rel(cfg, p):
    p = Path(p)
    return p if p.is_absolute() else (cfg["_dir"] / p).resolve()


def source_file(cfg, src, year):
    root = Path(cfg["warehouse_root"])
    return root / src["dir"] / src["pattern"].format(year=year)


def read_classes(path):
    """Harmonized class table (CSV, '#' comment lines): code -> {color, label, label_pt}."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    return {int(r["code"]): {"color": r["color"].strip().lower(), "label": r["label"].strip(),
                             "label_pt": r.get("label_pt", "").strip()}
            for r in rows if r["code"].strip()}


def stamp(path):
    st = Path(path).stat()
    return [st.st_size, int(st.st_mtime)]


def fingerprint(cfg, year, files):
    keep = {k: v for k, v in cfg.items() if not k.startswith("_") and k not in ("jobs",)}
    # speed settings do not change the pixels: no rebuild for them
    keep["output"] = {k: v for k, v in keep.get("output", {}).items() if k not in ("threads", "tile")}
    poly = rel(cfg, cfg["area"]["polygon"])
    # only what reaches the outputs (codes, colours, labels): notes/status edits do not rebuild
    classes = read_classes(rel(cfg, cfg["classes"]))
    payload = {
        "classes": classes,
        "version": VERSION, "config": keep, "year": year,
        "sources": {k: [str(p), stamp(p)] for k, p in files.items()},
        "polygon": [str(poly), stamp(poly)],
        "script": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


# ---------------------------------------------------------------- grid

def output_grid(cfg, files):
    """Common grid cropped to the basin: (transform, width, height, offsets per source)."""
    poly = gpd.read_file(rel(cfg, cfg["area"]["polygon"])).to_crs("EPSG:4326")
    geom = poly.union_all()
    metas = {}
    for sid, p in files.items():
        with rasterio.open(p) as r:
            if r.crs.to_epsg() != 4326:
                raise ValueError(f"{p.name}: CRS {r.crs} (expected EPSG:4326)")
            metas[sid] = (r.transform, r.width, r.height, r.dtypes[0])
    t0 = next(iter(metas.values()))[0]
    res = t0.a
    for sid, (t, *_ ) in metas.items():  # every source on the same grid (integer offsets)
        if abs(t.a - res) > 1e-12 or abs(t.e + res) > 1e-12:
            raise ValueError(f"{sid}: pixel size differs from the other sources")
        for d in ((t.c - t0.c) / res, (t.f - t0.f) / res):
            if abs(d - round(d)) > 1e-3:
                raise ValueError(f"{sid}: grid not aligned with the other sources ({d:.4f} px)")
    x0, y0, x1, y1 = geom.bounds
    c0 = math.floor((x0 - t0.c) / res)
    c1 = math.ceil((x1 - t0.c) / res)
    r0 = math.floor((t0.f - y1) / res)
    r1 = math.ceil((t0.f - y0) / res)
    transform = Affine(res, 0, t0.c + c0 * res, 0, -res, t0.f - r0 * res)
    offsets = {sid: (round((transform.c - t.c) / res), round((t.f - transform.f) / res), w, h, dt)
               for sid, (t, w, h, dt) in metas.items()}  # output (0, 0) in source pixels
    return geom, transform, c1 - c0, r1 - r0, offsets


def row_areas_km2(transform, row0, n):
    """Area of one pixel (km²) for each of n rows starting at row0 (sphere of equal area)."""
    res = transform.a
    top = transform.f - (row0 + np.arange(n)) * res
    bot = top - res
    return (R_AUTHALIC ** 2 * math.radians(res)
            * np.abs(np.sin(np.radians(top)) - np.sin(np.radians(bot)))) / 1e6


# ---------------------------------------------------------------- merge one year

def compression(cfg):
    """GeoTIFF creation options and overview settings from [output] (zstd 19 by default)."""
    o = cfg.get("output", {})
    method = o.get("compress", "zstd").lower()
    level = int(o.get("level", 19 if method == "zstd" else 9))
    threads = str(o.get("threads", "ALL_CPUS"))
    create = {"compress": method, "num_threads": threads}
    env = {"COMPRESS_OVERVIEW": method.upper(), "GDAL_NUM_THREADS": threads}
    if method == "zstd":
        create["zstd_level"] = level
        env["ZSTD_LEVEL_OVERVIEW"] = level
    elif method == "deflate":
        create["zlevel"] = level
        env["ZLEVEL_OVERVIEW"] = level
    elif method == "lzma":
        create["lzma_preset"] = level
    return {"create": create, "overview_env": env, "label": f"{method} {level}"}


def build_year(cfg, year, files, out_tif, fp):
    t_start = time.perf_counter()
    sources = [s for s in cfg["sources"] if s["id"] in files]
    geom, transform, width, height, offsets = output_grid(cfg, files)
    tile = int(cfg.get("output", {}).get("tile", 4096))
    comp = compression(cfg)
    profile = dict(driver="GTiff", width=width, height=height, count=1, dtype="uint8",
                   crs="EPSG:4326", transform=transform, nodata=0, tiled=True,
                   blockxsize=512, blockysize=512, BIGTIFF="YES", **comp["create"])
    tmp = out_tif.with_suffix(".tmp.tif")
    counts = {}  # (source id, code) -> [pixels, km2]
    handles = {s["id"]: rasterio.open(files[s["id"]]) for s in sources}
    try:
        with rasterio.open(tmp, "w", **profile) as dst:
            dst.set_band_description(1, "class (MapBiomas code, see the class table)")
            for row in range(0, height, tile):
                h = min(tile, height - row)
                areas = row_areas_km2(transform, row, h)[:, None]
                for col in range(0, width, tile):
                    w = min(tile, width - col)
                    win = Window(col, row, w, h)
                    t_win = rasterio.windows.transform(win, transform)
                    tb = rasterio.windows.bounds(win, transform)
                    part = geom.intersection(box(*tb))
                    if part.is_empty:
                        continue
                    inside = ~geometry_mask([part], (h, w), t_win)
                    cls = np.zeros((h, w), np.uint8)
                    srcb = np.zeros((h, w), np.uint8)
                    for k, s in enumerate(sources, 1):
                        ox, oy, sw, sh, _ = offsets[s["id"]]
                        # source window for this tile, clipped to the source extent
                        c0, r0 = ox + col, oy + row
                        cc0, rr0 = max(c0, 0), max(r0, 0)
                        cc1, rr1 = min(c0 + w, sw), min(r0 + h, sh)
                        if cc1 <= cc0 or rr1 <= rr0:
                            continue
                        need = (cls == 0) & inside
                        sub = need[rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
                        if not sub.any():
                            continue
                        a = handles[s["id"]].read(1, window=Window(cc0, rr0, cc1 - cc0, rr1 - rr0))
                        if a.dtype != np.uint8:
                            if a.max(initial=0) > 255 or a.min(initial=0) < 0:
                                raise ValueError(f"{s['id']} {year}: codes outside 0–255")
                            a = a.astype(np.uint8)
                        take = sub & (a > 0)
                        ys, xs = np.nonzero(take)
                        cls[ys + rr0 - r0, xs + cc0 - c0] = a[ys, xs]
                        srcb[ys + rr0 - r0, xs + cc0 - c0] = k
                    dst.write(cls, 1, window=win)
                    # exact pixel counts and areas by source and class
                    m = cls > 0
                    if m.any():
                        key = srcb[m].astype(np.int32) * 256 + cls[m]
                        ar = np.broadcast_to(areas, (h, w))[m]
                        uk, inv = np.unique(key, return_inverse=True)
                        npx = np.bincount(inv)
                        akm = np.bincount(inv, weights=ar)
                        for kk, n, a_ in zip(uk, npx, akm):
                            sid = sources[kk // 256 - 1]["id"]
                            c = counts.setdefault(f"{sid}:{kk % 256}", [0, 0.0])
                            c[0] += int(n)
                            c[1] += float(a_)
                    # pixels of the basin no source covers
                    gap = inside & ~m
                    if gap.any():
                        c = counts.setdefault("none:0", [0, 0.0])
                        c[0] += int(gap.sum())
                        c[1] += float(np.broadcast_to(areas, (h, w))[gap].sum())
        how = cfg.get("output", {}).get("overviews", "mode")
        if how != "none":
            with rasterio.Env(**comp["overview_env"]), rasterio.open(tmp, "r+") as dst:
                factors = [2 ** i for i in range(1, 12) if max(width, height) / 2 ** i >= 256]
                dst.build_overviews(factors, getattr(Resampling, how))
                dst.update_tags(ns="rio_overview", resampling=how)
    finally:
        for hnd in handles.values():
            hnd.close()
    tmp.replace(out_tif)
    return {"year": year, "fingerprint": fp, "counts": counts,
            "grid": {"width": width, "height": height, "transform": list(transform)[:6]},
            "seconds": round(time.perf_counter() - t_start)}


# ---------------------------------------------------------------- styles + tables

QML = """<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.28" styleCategories="Symbology">
  <pipe>
    <rasterrenderer type="paletted" band="1" opacity="1" alphaBand="-1" nodataColor="">
      <rasterTransparency/>
      <colorPalette>
{entries}
      </colorPalette>
    </rasterrenderer>
    <brightnesscontrast brightness="0" contrast="0" gamma="1"/>
    <huesaturation saturation="0" grayscaleMode="0" colorizeOn="0" invertColors="0"/>
    <rasterresampler maxOversampling="2"/>
  </pipe>
  <blendMode>0</blendMode>
</qgis>
"""


def present_legend(table, codes):
    """code -> (colour, label) of the codes present, from the class table."""
    out = {}
    for code in sorted(codes):
        row = table.get(code)
        if row is None:
            print(f"  warning: code {code} is not in the class table")
            out[code] = ("#000000", f"{code}: not in the class table")
        else:
            out[code] = (row["color"], row["label"])
    return out


def write_qml(path, legend):
    entries = [f'        <paletteEntry value="{c}" color="{col}" alpha="255" label={quoteattr(lab)}/>'
               for c, (col, lab) in legend.items()]
    path.write_text(QML.format(entries="\n".join(entries)), encoding="utf-8")


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="Plata basin land use / land cover from MapBiomas national maps.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--years", nargs=2, type=int, metavar=("FIRST", "LAST"), help="override the year range")
    parser.add_argument("--force", action="store_true", help="rebuild every year")
    args = parser.parse_args()
    cfg = load_config(args.config)
    first, last = args.years or cfg["years"]
    out_dir = rel(cfg, cfg["output"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    name = cfg["output"].get("name", "PLATA_LULC_MAPBIOMAS_{year}")
    allow = cfg.get("allow_missing_sources", False)
    table = read_classes(rel(cfg, cfg["classes"]))

    plan = []
    for year in range(first, last + 1):
        files = {s["id"]: source_file(cfg, s, year) for s in cfg["sources"]}
        missing = [k for k, p in files.items() if not p.exists()]
        if missing and not allow:
            print(f"{year}: skipped, no source file for {', '.join(missing)}")
            continue
        files = {k: p for k, p in files.items() if p.exists()}
        out_tif = out_dir / (name.format(year=year) + ".tif")
        meta_path = out_tif.with_suffix(".meta.json")
        fp = fingerprint(cfg, year, files)
        if not args.force and out_tif.exists() and meta_path.exists() \
                and json.loads(meta_path.read_text()).get("fingerprint") == fp:
            print(f"{year}: up to date")
            continue
        plan.append((year, files, out_tif, fp))

    jobs = int(cfg.get("jobs", 4))
    if plan:
        print(f"building {len(plan)} year(s) with {jobs} worker(s) ...", flush=True)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futs = {pool.submit(build_year, cfg, y, f, o, fp): (y, f, o) for y, f, o, fp in plan}
        for fut in as_completed(futs):
            year, files, out_tif = futs[fut]
            res = fut.result()
            codes = {int(k.split(":")[1]) for k in res["counts"] if not k.startswith("none:")}
            legend = present_legend(table, codes)
            write_qml(out_tif.with_suffix(".qml"), legend)
            meta = {
                "product": "Plata basin land use and land cover (MapBiomas national maps merged)",
                "year": year, "fingerprint": res["fingerprint"], "version": VERSION,
                "bands": {"1": "class (MapBiomas code, see the class table)"},
                "class_table": str(rel(cfg, cfg["classes"])),
                "compression": compression(cfg)["label"],
                "sources": [{"id": s["id"], "priority": k, "name": s.get("name", s["id"]),
                             "file": str(files[s["id"]]) if s["id"] in files else None}
                            for k, s in enumerate(cfg["sources"], 1)],
                "rule": "first source in this order with a code > 0; outside the basin polygon = 0",
                "polygon": str(rel(cfg, cfg["area"]["polygon"])),
                "grid": res["grid"],
                "classes": {str(c): {"color": col, "label": lab} for c, (col, lab) in legend.items()},
                "counts": {k: {"pixels": v[0], "km2": round(v[1], 3)} for k, v in sorted(res["counts"].items())},
            }
            out_tif.with_suffix(".meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
            print(f"{year}: {out_tif.name} ({res['seconds']} s, {out_tif.stat().st_size / 1e9:.2f} GB)", flush=True)
    if plan:
        print(f"done in {time.perf_counter() - t0:.0f} s")

    # areas of every year built so far
    rows = []
    for mp in sorted(out_dir.glob(name.format(year="*") + ".meta.json")):
        m = json.loads(mp.read_text())
        for key, v in m["counts"].items():
            sid, code = key.split(":")
            lab = m["classes"].get(code, {}).get("label", "no source (gap)" if sid == "none" else "")
            rows.append([m["year"], sid, int(code), lab, v["pixels"], v["km2"]])
    if rows:
        table = out_dir / "plata_lulc_areas.csv"
        with open(table, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["year", "source", "code", "label", "pixels", "km2"])
            w.writerows(sorted(rows))
        print(f"areas: {table}")


if __name__ == "__main__":
    main()
