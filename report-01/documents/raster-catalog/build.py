"""
build.py
--------
Builds the raster catalog, figures and PDF, into the local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--only figures|pdf] [--match TEXT] [--jobs N]

The pages are in raster-catalog.tex, the figures in raster-catalog.toml: areas x products x periods. Steps:

  derived  rasters that the warehouse does not hold ([derived]) -> <outputs>/derived/
  areas    polygons that no source file holds (union of layers, or the footprint of a raster)
           -> <outputs>/areas/<alias>.gpkg
  configs  every [[sets]] entry of raster-catalog.toml becomes one config per figure -> <outputs>/configs/
  figures  built with the report's rebuild_all.py (only what changed) -> <outputs>/figures/<area>/
  pdf      previews + list of the figures (latex/body.tex) + raster-catalog.tex -> <outputs>/raster-catalog.pdf

Set kinds: "panels" (compare_maps.py), "normals" (normals_grid.py), "story" (series_story.py),
"index_series" (index_series.py). Figures whose input files do not exist are left out and listed
(<outputs>/skipped.txt). Failed figures stop nothing; they are left out of the PDF and listed.
"""

import copy
import hashlib
import json
import math
import re
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import document as doc  # noqa: E402
from document import REPORT, fill  # noqa: E402

sys.path.insert(0, str(REPORT))  # compare_maps, view_map
# in building order: configs that fill the series caches first (normals reuse what the stories computed)
SCRIPTS = {"story": "series_story.py", "index_series": "index_series.py", "panels": "compare_maps.py",
           "normals": "normals_grid.py"}


def toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(type(v))


def to_toml(cfg):
    """Top-level keys as tables (or arrays of tables), everything below them inline."""
    out = []
    for key, val in cfg.items():
        if key == "products":
            for pid, p in val.items():
                out += [f"[products.{pid}]"] + [f"{k} = {toml_value(v)}" for k, v in p.items()] + [""]
        elif isinstance(val, list):
            for item in val:
                out += [f"[[{key}]]"] + [f"{k} = {toml_value(v)}" for k, v in item.items()] + [""]
        else:
            out += [f"[{key}]"] + [f"{k} = {toml_value(v)}" for k, v in val.items()] + [""]
    return "\n".join(out)


def en(v):
    return v.get("en", "") if isinstance(v, dict) else v


# DERIVED RASTERS, AREAS
# =======================================================================


def build_derived(cfg, out, jobs):
    """Run the script of each [derived] entry whose settings or code changed since its last run."""
    for name, d in cfg.get("derived", {}).items():
        d = dict(d)
        script = REPORT / d.pop("script")
        text = "".join(f"{k} = {toml_value(v)}\n" for k, v in d.items())
        done = out / "derived" / f"{name}.done"
        stamp = hashlib.sha256(text.encode() + script.read_bytes()).hexdigest()
        if done.exists() and done.read_text() == stamp and Path(d["out"]).exists():
            print(f"derived {name} (up to date)")
            continue
        done.parent.mkdir(parents=True, exist_ok=True)
        config = done.with_suffix(".toml")
        config.write_text(text + f"jobs = {jobs}\n", encoding="utf-8")
        print(f"derived {name}: {script.name}", flush=True)
        subprocess.run([sys.executable, str(script), "--config", str(config)], check=True)
        done.write_text(stamp)


def build_areas(cfg, out):
    """Derived polygons: `union` = layers to merge, or `footprint` = cells with data of a raster."""
    import geopandas as gpd
    import pandas as pd
    import rasterio
    from rasterio.features import shapes
    from shapely.geometry import shape

    (out / "areas").mkdir(parents=True, exist_ok=True)
    for aid, a in cfg["areas"].items():
        path = out / "areas" / f"{a['alias']}.gpkg"
        if a.get("union"):
            parts = []
            for lay in a["union"]:
                g = gpd.read_file(lay["path"], layer=lay.get("layer") or None)
                parts.append((g.query(lay["where"]) if lay.get("where") else g)[["geometry"]].to_crs(cfg["view"]["crs"]))
            merged = pd.concat(parts).make_valid().buffer(200).union_all().buffer(-200)  # close slivers (200 m)
            geom = gpd.GeoSeries([merged], crs=cfg["view"]["crs"]).to_crs(4326).iloc[0]
        elif a.get("footprint"):
            with rasterio.open(a["footprint"]) as src:
                mask = src.read_masks(1) > 0
                geom = gpd.GeoSeries([shape(s) for s, v in shapes(mask.astype("uint8"), mask=mask,
                                                                  transform=src.transform) if v == 1])
            geom = geom[geom.area > 0.01].union_all().simplify(0.02).buffer(0)
        else:
            continue
        new = gpd.GeoDataFrame({"name": [en(a["name"])]}, geometry=[geom], crs=4326)
        path.unlink(missing_ok=True)
        new.to_file(path)
        print(f"area   {aid}: {new.to_crs(cfg['view']['crs']).area.iloc[0] / 1e6:,.0f} km² -> {path.name}")


# CONFIGS
# =======================================================================


class Skip(Exception):
    """A figure whose input files do not exist."""


def base_config(cfg, a, out):
    """Page, view, basemap, region and layers shared by every figure of an area."""
    view = {**cfg["view"], **a.get("view", {}), "aoi_alias": a["alias"], "aoi_name": a["name"]}
    region = {}
    if a.get("union") or a.get("footprint"):
        region = {"path": str(out / "areas" / f"{a['alias']}.gpkg")}
    elif a.get("region"):
        region = dict(a["region"])
    region = {"path": "", **region, "color": "#4d4d4d", "color_veil": "#1f1f1f"}
    return {"figure": {"date_format": "iso"}, "paths": dict(cfg["paths"]), "page": dict(cfg["page"]),
            "view": view, "basemap": {**cfg["basemap"], **a.get("basemap", {})}, "region": region,
            "layers": a.get("layers", []), "places": a.get("places", [])}


def needed_aggregate(path, base, max_cells, cache={}):
    """Smallest k whose k x k blocks keep the cells under the frame within max_cells."""
    import rasterio
    from rasterio.warp import transform_bounds
    from view_map import frame_extent, read_layer

    alias = base["view"]["aoi_alias"]
    if alias not in cache:
        crs = base["view"]["crs"]
        region = read_layer(base["region"], crs).union_all() if base["region"]["path"] else None
        x0, x1, y0, y1 = frame_extent(base["view"], crs, region)
        cache[alias] = (crs, x0, y0, x1, y1)
    crs, x0, y0, x1, y1 = cache[alias]
    with rasterio.open(path) as src:
        l, b, r, t = transform_bounds(crs, src.crs or "EPSG:4326", x0, y0, x1, y1, densify_pts=64)
        sb = src.bounds
        w = (min(r, sb.right) - max(l, sb.left)) / src.res[0]
        h = (min(t, sb.top) - max(b, sb.bottom)) / src.res[1]
    return max(1, math.ceil(math.sqrt(max(w * h, 1) / max_cells)))


def check_inputs(prod, period, kind):
    from compare_maps import panel_inputs
    try:
        return panel_inputs(prod, period, kind, True)[0]
    except FileNotFoundError as e:
        raise Skip(str(e).replace("\n", " "))


def panels_config(base, s, products, period, pid):
    panels = fill(copy.deepcopy(s["panels"]), {"<PERIOD>": period, "<PRODUCT>": pid})
    used = {p["product"]: products[p["product"]] for p in panels}
    paths = []
    for p in panels:
        paths.append(check_inputs(used[p["product"]], p["period"], p.get("kind", "value")))
        if p.get("kind") == "change":
            check_inputs(used[p["product"]], p["baseline"], "value")
    c = copy.deepcopy(base)
    c["view"]["aggregate"] = max(needed_aggregate(f, base, c["view"]["max_cells"])
                                 for f in paths if f.suffix != ".nc") if any(f.suffix != ".nc" for f in paths) else 1
    return {**c, "products": used, "panels": panels}


def monthly_config(base, s, prod, pid, kind, alias, cache_dir):
    """normals_grid / series_story configs: [product], [style], cached series."""
    prod = copy.deepcopy(prod)
    style = prod.pop("style")
    c = copy.deepcopy(base)
    c.pop("places")
    c["figure"] = {"date_format": "iso"}
    first = check_inputs(prod, s.get("probe", "2020-07"), "value")
    c["view"]["aggregate"] = 1 if first.suffix == ".nc" else needed_aggregate(first, base, c["view"]["max_cells"])
    c["product"] = prod
    c["grid"] = {"mean_decimals": prod.get("mean_decimals", 2)}
    c["series"] = {"file": str(cache_dir / f"CAT-{pid}_series_{alias}.csv"), "rebuild": "auto", "jobs": 4}
    c["style"] = style
    if kind == "normals":
        c["series"]["show"] = True
        c["histogram"] = {"bins": 40, "file": str(cache_dir / f"CAT-{pid}_normals_hist_{alias}.csv"), "rebuild": "auto"}
    else:
        prod["anomaly_series_file"] = str(cache_dir / f"CAT-{pid}-anomaly_series_{alias}.csv")
        c["story"] = dict(s["story"])
        c["rows"] = [{"kind": "value"}, {"kind": "anomaly"}]
    return c


def index_config(base, s, products, alias, name, cache_dir):
    c = copy.deepcopy(base)
    c.pop("places")
    idx = []
    for pid in s["products"]:
        p = products[pid]
        idx.append({"id": pid, "name": p["name"], "color": p["line_color"],
                    "path": str(Path(p["root"]) / p["files"]["value"])})
    c["view"]["aggregate"] = needed_aggregate(idx[0]["path"].format(year=s["years"][1]), base, c["view"]["max_cells"])
    c["figure"] = {"title": fill(s["figure_title"], {"<AREA>": en(name)}), "ylabel": s["ylabel"], "ymax": 100}
    c["series"] = {"years": s["years"], "file": str(cache_dir / f"CAT-index_series_{alias}.csv")}
    c["indices"] = idx
    c["details"] = {"source": products[s["products"][0]]["source"], "statistic": "area-weighted mean of the cell values"}
    return c


def expand(cfg, out, cache_dir):
    """One config per figure; returns the manifest (catalog order) and the figures left out."""
    cdir = out / "configs"
    cdir.mkdir(parents=True, exist_ok=True)
    for old in cdir.glob("*.toml"):
        old.unlink()
    manifest, skipped, names = [], [], set()
    for aid, a in cfg["areas"].items():
        base = base_config(cfg, a, out)
        tokens = {f"<{k}>": v for k, v in a.get("vars", {}).items()}
        products = fill(copy.deepcopy(cfg["products"]), tokens)
        for s in cfg["sets"]:
            if aid not in s["areas"]:
                continue
            pids = [""] if s["kind"] == "index_series" else s.get("products", [""])
            for pid in pids:
                for period in s.get("periods", [""]):
                    name = "_".join(x for x in (s["id"], pid, period) if x)
                    try:
                        if s["kind"] == "panels":
                            c = panels_config(base, s, products, period, pid)
                        elif s["kind"] in ("normals", "story"):
                            c = monthly_config(base, s, products[pid], pid, s["kind"], a["alias"], cache_dir)
                        else:
                            c = index_config(base, s, products, a["alias"], a["name"], cache_dir)
                    except Skip as e:
                        skipped.append(f"{a['alias']} {name}: {e}")
                        continue
                    c["output"] = {"dir": str(out / "figures" / a["alias"]), "name": name, **cfg["output"]}
                    stem = f"{a['alias']}_{name}"
                    if stem in names:
                        raise ValueError(f"two figures named {stem}: give their sets different ids")
                    names.add(stem)
                    (cdir / f"{stem}.toml").write_text(to_toml({k: v for k, v in c.items() if v != []}), encoding="utf-8")
                    manifest.append({"area": en(a["name"]), "set": s["title"], "config": f"{stem}.toml",
                                     "script": SCRIPTS[s["kind"]], "dir": a["alias"],
                                     "stem": name + ("_value-anomaly" if s["kind"] == "story" else "") + f"_{a['alias']}"})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    (out / "skipped.txt").write_text("\n".join(skipped) + "\n")
    print(f"configs: {len(manifest)} figures, {len(skipped)} left out (skipped.txt)")
    order = list(SCRIPTS.values())
    runs = sorted(((m["script"], m["config"]) for m in manifest), key=lambda r: order.index(r[0]))
    doc.write_runs(cdir, runs)
    return runs


# PDF
# =======================================================================


def tex_escape(s):
    return re.sub(r"([_&%#$])", r"\\\1", s)


def build_pdf(cfg, opts, out):
    """Previews of the figures and the list of the figures by area and set, then raster-catalog.tex."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    ldir = out / "latex"
    (ldir / "img").mkdir(parents=True, exist_ok=True)
    px, q = opts["preview_px"], opts["preview_quality"]
    order = cfg["catalog"]["order"]
    unknown = [k for k in order if k not in cfg["areas"]]
    if unknown:
        raise SystemExit(f"[catalog] order: no such area: {', '.join(unknown)}")
    keys = order + [k for k in cfg["areas"] if k not in order]
    rank = {cfg["areas"][k]["alias"]: i for i, k in enumerate(keys)}
    notes = {a["alias"]: tex_escape(en(a.get("note", ""))) for a in cfg["areas"].values()}
    body, area, sec, missing, n = ["% Written by build.py: do not edit"], None, None, [], 0
    for m in sorted(json.loads((out / "manifest.json").read_text()), key=lambda m: rank[m["dir"]]):
        src = out / "figures" / m["dir"] / f"{m['stem']}_clean.jpg"
        if not src.exists():
            missing.append(m["stem"])
            continue
        dst = ldir / "img" / f"{m['stem']}.jpg"
        if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
            with Image.open(src) as im:
                width_mm = im.width / im.info.get("dpi", (600, 600))[0] * 25.4
                w = round(px * width_mm / 170)  # same resolution for every figure
                dpi = w / width_mm * 25.4
                im.resize((w, round(im.height * w / im.width)), Image.LANCZOS).save(dst, quality=q, dpi=(dpi, dpi))
        if m["area"] != area:
            area, sec = m["area"], None
            body.append(f"\\clearpage\n\\section{{{tex_escape(area)}}}")
            if notes[m["dir"]]:
                body.append(notes[m["dir"]] + r"\par")
        if m["set"] != sec:
            sec = m["set"]
            body.append(f"\\subsection{{{tex_escape(sec)}}}")
        n += 1
        body.append(f"\\fig{{{m['stem']}}}{{{tex_escape(m['dir'] + '/' + m['stem'])}}}")
    (ldir / "body.tex").write_text("\n".join(body) + "\n", encoding="utf-8")
    doc.compile_tex(HERE / "raster-catalog.tex", out, ldir / "img", {"Signature": tex_escape(opts.get("signature", ""))})
    print(f"catalog: {n} figures")
    if missing:
        print(f"not built, left out ({len(missing)}): " + ", ".join(missing))


def main():
    args = doc.arguments(__doc__)
    build, out = doc.load(args.config)
    paths, opts = build["paths"], build["output"]
    with open(HERE / "raster-catalog.toml", "rb") as f:
        cfg = tomllib.load(f)
    cfg = fill(cfg, {"{outputs}": str(out), "{repo}": str(REPORT.parent), **{f"{{{k}}}": v for k, v in paths.items()}})
    cfg["paths"] = {"warehouse": paths["warehouse"]}
    jobs, ok = args.jobs or opts["jobs"], True
    if args.only != "pdf":
        build_derived(cfg, out, jobs)
        build_areas(cfg, out)
        runs = expand(cfg, out, Path(paths["cache"]))
        ok = doc.rebuild(out / "configs", runs, jobs, args.match)
    if args.only != "figures":
        build_pdf(cfg, opts, out)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
