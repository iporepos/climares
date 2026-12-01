"""
organize_mapbiomas.py
---------------------
Tidy MapBiomas land-cover rasters (one GeoTIFF per year) in the warehouse:

1. census: exact pixel count of every class code in every raster (all pixels, read
   block by block), cached as a CSV next to this script (``cache/``), so it runs once;
2. check: every code found in the data must be in the product's legend table
   (``mapbiomas_legends/*.csv``, transcribed from the official legend PDFs); codes
   missing from the legend are what show up as missing pixels in QGIS;
3. move each raster (and its ``.aux.xml``) from its source folder (T0) to T1 under the
   warehouse naming ``MAPBIOMAS_<COUNTRY>_LULC_C<NN>_<EXTENT>_<YEAR>.tif``; a product
   already in T1 (src = dest) is not moved;
4. write a QGIS ``.qml`` (paletted, class labels and official colours) next to each
   raster, replacing any existing one.

Dry run by default: prints the census summary, the legend check and the plan. Add
--apply to act. Moves stay on the same disk (renames); nothing is deleted.

Run::

    python organize_mapbiomas.py --config organize_mapbiomas.local.toml          # plan
    python organize_mapbiomas.py --config organize_mapbiomas.local.toml --apply  # act
"""

import argparse
import csv
import json
import re
import time
import tomllib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np
import rasterio
from rasterio.windows import Window

HERE = Path(__file__).resolve().parent
CENSUS_VERSION = 1  # bump when the census method changes (invalidates the cache)


# ---------------------------------------------------------------- census

def count_classes(path, rows=4096):
    """Exact count of every value in band 1 (nodata included, as its code)."""
    counts = {}
    with rasterio.open(path) as src:
        for r0 in range(0, src.height, rows):
            win = Window(0, r0, src.width, min(rows, src.height - r0))
            a = src.read(1, window=win)
            if a.dtype == np.uint8:
                bc = np.bincount(a.ravel(), minlength=256)
                vals = np.nonzero(bc)[0]
                for v in vals:
                    counts[int(v)] = counts.get(int(v), 0) + int(bc[v])
            else:
                vals, n = np.unique(a, return_counts=True)
                for v, c in zip(vals, n):
                    counts[int(v)] = counts.get(int(v), 0) + int(c)
    return counts


def stamp(path):
    st = path.stat()
    return {"size": st.st_size, "mtime": int(st.st_mtime)}


def census(product, files, cache_dir, jobs):
    """Class counts per file {name: {code: n}}, from the cache plus what is missing."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    table = cache_dir / f"mapbiomas_census_{product['id']}.csv"
    meta_path = table.with_suffix(".csv.meta.json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    if meta.get("version") != CENSUS_VERSION:
        meta = {"version": CENSUS_VERSION, "files": {}}
    rows = {}
    if table.exists() and meta["files"]:
        with open(table, newline="") as f:
            for r in csv.DictReader(f):
                rows.setdefault(r["file"], {})[int(r["code"])] = int(r["count"])
    # identify files by name; recount when size or time changed (moves keep both)
    todo = [p for p in files if meta["files"].get(p.name) != stamp(p) or p.name not in rows]
    if todo:
        print(f"census {product['id']}: counting {len(todo)} of {len(files)} rasters ...", flush=True)
        t0 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            futs = {pool.submit(count_classes, p): p for p in todo}
            for k, fut in enumerate(as_completed(futs), 1):
                p = futs[fut]
                rows[p.name] = fut.result()
                meta["files"][p.name] = stamp(p)
                print(f"  {k}/{len(todo)} {p.name} ({time.perf_counter() - t0:.0f} s)", flush=True)
                write_census(table, meta_path, rows, meta)  # checkpoint: resumable
    known = {p.name for p in files}
    return {k: v for k, v in rows.items() if k in known}


def write_census(table, meta_path, rows, meta):
    with open(table, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "code", "count"])
        for name in sorted(rows):
            for code in sorted(rows[name]):
                w.writerow([name, code, rows[name][code]])
    meta_path.write_text(json.dumps(meta, indent=1))


# ---------------------------------------------------------------- legend + QML

def read_legend(path):
    """Legend table: code, color, label (+ any extra columns, e.g. label_es)."""
    with open(path, newline="", encoding="utf-8") as f:  # lines starting with "#" are comments
        rows = [r for r in csv.DictReader(line for line in f if not line.startswith("#")) if r["code"].strip()]
    for r in rows:
        r["code"] = int(r["code"])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", r["color"].strip()):
            raise ValueError(f"{path.name}: bad colour {r['color']!r} for code {r['code']}")
        r["color"] = r["color"].strip().lower()
    codes = [r["code"] for r in rows]
    if len(codes) != len(set(codes)):
        raise ValueError(f"{path.name}: duplicate codes")
    return rows


QML = """<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.28" styleCategories="Symbology">
  <pipe>
    <provider>
      <resampling enabled="false" zoomedInResamplingMethod="nearestNeighbour" zoomedOutResamplingMethod="nearestNeighbour" maxOversampling="2"/>
    </provider>
    <rasterrenderer type="paletted" band="1" opacity="1" alphaBand="-1" nodataColor="">
      <rasterTransparency/>
      <minMaxOrigin>
        <limits>None</limits>
        <extent>WholeRaster</extent>
        <statAccuracy>Estimated</statAccuracy>
        <cumulativeCutLower>0.02</cumulativeCutLower>
        <cumulativeCutUpper>0.98</cumulativeCutUpper>
        <stdDevFactor>2</stdDevFactor>
      </minMaxOrigin>
      <colorPalette>
{entries}
      </colorPalette>
      <colorramp type="randomcolors" name="[source]"/>
    </rasterrenderer>
    <brightnesscontrast brightness="0" contrast="0" gamma="1"/>
    <huesaturation saturation="0" grayscaleMode="0" colorizeOn="0" colorizeRed="255" colorizeGreen="128" colorizeBlue="128" colorizeStrength="100" invertColors="0"/>
    <rasterresampler maxOversampling="2"/>
    <resamplingStage>resamplingFilter</resamplingStage>
  </pipe>
  <blendMode>0</blendMode>
</qgis>
"""


def qml_text(legend, present=None):
    """Paletted QML; with `present`, only the classes found in the data (legend order)."""
    entries = [f'        <paletteEntry value="{r["code"]}" color="{r["color"]}" alpha="255" '
               f'label={quoteattr(r["label"])}/>'
               for r in legend if present is None or r["code"] in present]
    return QML.format(entries="\n".join(entries))


# ---------------------------------------------------------------- main

def year_files(src_dir, pattern):
    """{year: path} of the rasters matching `pattern` ("..._{year}.tif")."""
    rx = re.compile("^" + re.escape(pattern).replace(r"\{year\}", r"(\d{4})") + "$")
    out = {}
    for p in sorted(src_dir.iterdir()) if src_dir.exists() else []:
        m = rx.match(p.name)
        if m:
            out[int(m.group(1))] = p
    return out


def main():
    parser = argparse.ArgumentParser(description="Organize MapBiomas rasters: census, move to T1, QML styles.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--apply", action="store_true", help="act (default: dry run)")
    parser.add_argument("--only", nargs="*", help="product ids to process (default: all)")
    args = parser.parse_args()
    cfg_path = Path(args.config).resolve()
    with open(cfg_path, "rb") as f:
        cfg = tomllib.load(f)
    root = Path(cfg["root"])
    cache_dir = (cfg_path.parent / cfg.get("cache_dir", "cache")).resolve()
    jobs = int(cfg.get("jobs", 6))
    problems = 0

    for prod in cfg["products"]:
        if args.only and prod["id"] not in args.only:
            continue
        print(f"\n=== {prod['id']}")
        src_dir, dest_dir = root / prod["src"], root / prod["dest"]
        found = year_files(src_dir, prod["pattern"])
        done = year_files(dest_dir, prod["name"]) if dest_dir != src_dir else {}
        # files still to move live in src; files already moved are taken from dest
        files = {**done, **found}
        if not files:
            print(f"  no rasters matching {prod['pattern']} in {src_dir}")
            continue
        years = sorted(files)
        print(f"  {len(files)} rasters, {years[0]}–{years[-1]}"
              + (f" (missing years: {sorted(set(range(years[0], years[-1] + 1)) - set(years))})"
                 if len(years) != years[-1] - years[0] + 1 else ""))

        counts = census(prod, [files[y] for y in years], cache_dir, jobs)
        legend = read_legend(cfg_path.parent / prod["legend"])
        legend_codes = {r["code"] for r in legend}
        nodata = set(prod.get("nodata", [0]))
        total = {}
        for c in counts.values():
            for code, n in c.items():
                total[code] = total.get(code, 0) + n
        valid = sum(n for code, n in total.items() if code not in nodata)
        present = {code for code in total if code not in nodata}
        print(f"  classes in the data ({len(present)}), share of valid pixels over all years:")
        by_code = {r["code"]: r for r in legend}
        for code in sorted(present, key=lambda c: -total[c]):
            years_with = sum(1 for c in counts.values() if c.get(code))
            lab = by_code[code]["label"] if code in by_code else "!! NOT IN LEGEND"
            print(f"    {code:>4}  {100 * total[code] / valid:8.4f} %  {years_with:>2}/{len(counts)} yrs  {lab}")
        missing = sorted(present - legend_codes)
        unused = sorted(legend_codes - present)
        if missing:
            problems += 1
            print(f"  !! codes in the data but not in the legend: {missing}")
        print(f"  legend classes absent from the data: {unused or 'none'}")

        # plan: move to T1 + QML per raster
        include = prod.get("qml_classes", "present")  # "present" or "all"
        qml = qml_text(legend, present if include == "present" else None)
        moves, styles = [], []
        for y in years:
            p = files[y]
            target = dest_dir / prod["name"].format(year=y)
            if p != target:
                moves.append((p, target))
            styles.append(target.with_suffix(".qml"))
        print(f"  plan: move {len(moves)} rasters to {prod['dest']}; write {len(styles)} QML "
              f"({len(present) if include == 'present' else len(legend)} classes)")
        for a, b in moves[:2]:
            print(f"    {a.name} -> {b.relative_to(root)}")
        if len(moves) > 2:
            print(f"    ... ({len(moves) - 2} more)")
        if not args.apply:
            continue
        if missing and not prod.get("allow_missing", False):
            print("  skipped: fix the legend first (or set allow_missing = true)")
            continue
        dest_dir.mkdir(parents=True, exist_ok=True)
        for a, b in moves:
            if b.exists():
                raise FileExistsError(b)
            a.rename(b)
            aux = a.with_name(a.name + ".aux.xml")
            if aux.exists():
                aux.rename(b.with_name(b.name + ".aux.xml"))
        for s in styles:
            s.write_text(qml, encoding="utf-8")
        print(f"  done: moved {len(moves)}, wrote {len(styles)} QML")

    print("\n" + ("dry run: nothing changed (add --apply)" if not args.apply else "applied"))
    if problems:
        print(f"{problems} product(s) with codes missing from the legend")


if __name__ == "__main__":
    main()
