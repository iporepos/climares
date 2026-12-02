"""
zenodo_package.py
-----------------
Package one dataset (a warehouse ASSETS folder) for a Zenodo deposit. Two layouts
(``[source] layout``):

    "index"  one sub-folder per index and resolution (<IDX>_<RES>, from the spec):
             one zip per folder, all years (LULC index products)
    "years"  a flat folder of yearly files (<...>_<YYYY>.<ext>): one zip per year
             (large yearly maps, e.g. 30 m LULC); every zip extracts into one shared folder

    <output.dir>/<deposit.id>/<deposit.version_dir>/
        upload/                     files to upload to Zenodo
            <zip per asset folder>  e.g. PLATA-LULC-MB-INDEX_NAT_01K_1985-2023.zip
            <spec>.spec.json        processing spec, local paths replaced by placeholders ("index")
            <classes>.csv           class table (published columns only)
            <extras>                files copied as is (e.g. a preview figure, [[extras]])
        zips_manifest.csv           zip, folder, years, files, size, md5, sha256
        description.html            Zenodo description (paste into the HTML editor)
        package.json                build record (inputs fingerprint per zip)

Zips are deterministic (sorted entries, time stamps from the source files, fixed
attributes): the same inputs give the same bytes. ``compress_level = 0`` stores files
uncompressed (for rasters already compressed). JSON files inside zips get the same
local-path cleaning as the spec (``sanitize_json``). Each zip is written as ``.part``,
re-read and checked (CRC of every entry, names and sizes), then renamed. A zip is
rebuilt only when its inputs (names, sizes, modification times) or the zip settings
change, or with ``--force``.

The description is rendered from an HTML template (``{{key}}`` placeholders): facts
come from the files (years, grid, extent, packages, class lists), prose from the
config's ``[description]``. Any ``TODO`` left in the result is reported.

The warehouse is only read.

Run::

    python zenodo_package.py --config <deposit>.local.toml [--force]
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import html
import io
import json
import re
import sys
import time
import tomllib
import zipfile
from pathlib import Path

import rasterio

YEAR_RE = re.compile(r"_(\d{4})(?:\.[A-Za-z0-9]+)+$")  # _1985.tif, _1985.meta.json


# ----------------------------------------------------------------------------- helpers
def resolve(base: Path, p: str) -> Path:
    q = Path(p).expanduser()
    return q if q.is_absolute() else (base / q).resolve()


def file_hashes(path: Path) -> tuple[str, str]:
    md5, sha = hashlib.md5(), hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            md5.update(chunk)
            sha.update(chunk)
    return md5.hexdigest(), sha.hexdigest()


def year_span(years: list[int]) -> str:
    return f"{min(years)}-{max(years)}"


def fmt_size(nbytes: int) -> str:
    mb = nbytes / 1e6
    return f"{mb:.1f} MB" if mb < 1000 else f"{mb / 1000:.2f} GB"


# ----------------------------------------------------------------------------- inputs
def collect_folder(folder: Path, include: list[str]) -> list[Path]:
    files = [p for p in folder.iterdir() if p.is_file() and any(fnmatch.fnmatch(p.name, g) for g in include)]
    return sorted(files, key=lambda p: p.name)


def inputs_fingerprint(files: list[Path], settings: dict) -> str:
    h = hashlib.sha256(json.dumps(settings, sort_keys=True).encode())
    for p in files:
        st = p.stat()
        h.update(f"{p.name}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def raster_grid(path: Path) -> dict:
    with rasterio.open(path) as r:
        return {
            "crs": r.crs.to_string() if r.crs else "",
            "res": [round(v, 10) for v in r.res],
            "width": r.width,
            "height": r.height,
            "bounds": [round(v, 6) for v in r.bounds],
            "dtype": r.dtypes[0],
            "nodata": r.nodata,
            "compress": (r.profile.get("compress") or "none"),
            "bands": r.count,
        }


# ----------------------------------------------------------------------------- zips
def entry_bytes(p: Path, sanitize_json: bool) -> bytes | None:
    """Bytes to store for p when they differ from the file (cleaned JSON), else None."""
    if sanitize_json and p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        return (json.dumps(sanitize(data), indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    return None


def write_zip(dest: Path, folder_name: str, files: list[Path], level: int, sanitize_json: bool = True) -> None:
    """Deterministic zip: a folder entry, then the files in name order (level 0 = stored)."""
    method = zipfile.ZIP_STORED if level == 0 else zipfile.ZIP_DEFLATED
    part = dest.with_name(dest.name + ".part")
    want = {}
    with zipfile.ZipFile(part, "w", compression=method, compresslevel=level or None, allowZip64=True) as z:
        first = time.gmtime(min(p.stat().st_mtime for p in files))[:6]
        d = zipfile.ZipInfo(folder_name + "/", date_time=max(first, (1980, 1, 1, 0, 0, 0)))
        d.external_attr = (0o40755 << 16) | 0x10
        z.writestr(d, b"")
        for p in files:
            name = f"{folder_name}/{p.name}"
            info = zipfile.ZipInfo(name, date_time=max(time.gmtime(p.stat().st_mtime)[:6], (1980, 1, 1, 0, 0, 0)))
            info.compress_type = method
            info.external_attr = 0o100644 << 16
            data = entry_bytes(p, sanitize_json)
            if data is not None:
                z.writestr(info, data)
                want[name] = len(data)
                continue
            info.file_size = p.stat().st_size  # lets zipfile pick ZIP64 for large files up front
            with open(p, "rb") as src, z.open(info, "w", force_zip64=info.file_size > 2**31) as out:
                for chunk in iter(lambda: src.read(1 << 22), b""):
                    out.write(chunk)
            want[name] = p.stat().st_size
    # verify the copy read back
    with zipfile.ZipFile(part) as z:
        bad = z.testzip()
        if bad:
            raise RuntimeError(f"{part.name}: CRC error in {bad}")
        got = {i.filename: i.file_size for i in z.infolist() if not i.is_dir()}
    if got != want:
        raise RuntimeError(f"{part.name}: entries differ from the source files")
    part.replace(dest)


# ----------------------------------------------------------------------------- side files
def sanitize(obj):
    """Absolute local paths -> '/path/to/<name>' (no local layout in published files)."""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("/"):
        return "/path/to/" + Path(obj).name
    return obj


def read_classes(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(line for line in f if not line.lstrip().startswith("#")))


def write_classes(rows: list[dict], columns: list[str], dest: Path) -> None:
    missing = [c for c in columns if c not in rows[0]]
    if missing:
        raise SystemExit(f"class table lacks columns {missing}")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in sorted(rows, key=lambda r: int(r["code"])):
        w.writerow([r[c] for c in columns])
    dest.write_text(buf.getvalue(), encoding="utf-8")


# ----------------------------------------------------------------------------- description
def render(template: str, values: dict) -> str:
    def sub(m):
        key = m.group(1)
        if key not in values:
            raise SystemExit(f"template placeholder {{{{{key}}}}} has no value")
        return str(values[key])

    template = re.sub(r"<!--.*?-->\s*", "", template, flags=re.S)  # maintainer comments
    return re.sub(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", sub, template)


def html_list(items: list[str]) -> str:
    return "<ul>\n" + "\n".join(f"<li>{i}</li>" for i in items) + "\n</ul>"


def html_paragraphs(text: str | list[str]) -> str:
    """Config prose: a string (paragraphs split on blank lines) or a list of paragraphs."""
    paras = text if isinstance(text, list) else [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    return "\n".join(f"<p>{' '.join(p.split())}</p>" for p in paras)


def index_blocks(spec: dict, classes: list[dict], code_col: str, label_col: str) -> tuple[str, str]:
    by_code = {int(r["code"]): r for r in classes}
    blocks, in_any = [], set()
    for alias, idx in spec["indices"].items():
        codes = sorted(int(c) for c in idx["classes"])
        in_any.update(codes)
        unknown = [c for c in codes if c not in by_code]
        if unknown:
            raise SystemExit(f"index {alias}: codes {unknown} not in the class table")
        listed = "; ".join(f"{c} {html.escape(by_code[c][label_col])}" for c in codes)
        blocks.append(
            f"<p><strong>{alias} &ndash; {html.escape(idx['name'])}</strong> ({len(codes)} class{'es' if len(codes) > 1 else ''})</p>\n"
            f"<p>{listed}.</p>"
        )
    others = [r for c, r in sorted(by_code.items()) if c not in in_any and c != 0]
    rest = "; ".join(f"{int(r[code_col])} {html.escape(r[label_col])}" for r in others)
    return "\n".join(blocks), rest


# ----------------------------------------------------------------------------- groups
def groups_index(assets: Path, spec: dict, include: list[str]) -> list[dict]:
    """One group per <IDX>_<RES> folder of the spec: zip folder = the folder's name."""
    groups = []
    for alias in spec["indices"]:
        for res in spec["resolutions"]:
            name = f"{alias}_{res}"
            folder = assets / name
            files = collect_folder(folder, include)
            skipped = sorted(p.name for p in folder.iterdir() if p.is_file() and p not in files)
            groups.append({"key": name, "zip_folder": name, "folder": folder, "files": files,
                           "skipped": skipped, "alias": alias, "res": res})
    return groups


def groups_years(assets: Path, include: list[str], zip_folder: str) -> list[dict]:
    """One group per year of a flat folder; every zip extracts into `zip_folder`."""
    files = collect_folder(assets, include)
    by_year: dict[int, list[Path]] = {}
    for p in files:
        m = YEAR_RE.search(p.name)
        if m:
            by_year.setdefault(int(m.group(1)), []).append(p)
    skipped = sorted(p.name for p in assets.iterdir() if p.is_file() and not (p in files and YEAR_RE.search(p.name)))
    return [{"key": str(y), "zip_folder": zip_folder, "folder": assets, "files": fs, "year": y,
             "skipped": skipped if k == 0 else []}
            for k, (y, fs) in enumerate(sorted(by_year.items()))]


def check_rasters(groups: list[dict]) -> tuple[list[int], dict]:
    """Years of the tifs (equal in every group for "index"), and the one shared grid."""
    grid, years_ref = None, None
    all_years = set()
    for g in groups:
        tifs = [p for p in g["files"] if p.suffix.lower() == ".tif"]
        if not tifs:
            raise SystemExit(f"{g['key']}: no GeoTIFF")
        years = sorted(int(YEAR_RE.search(t.name).group(1)) for t in tifs)
        g["years"] = years
        if "alias" in g:
            if years_ref is None:
                years_ref = years
            elif years != years_ref:
                raise SystemExit(f"{g['key']}: years differ from {groups[0]['key']}")
        all_years.update(years)
        for t in tifs:
            if not t.with_suffix(".qml").exists():
                print(f"warning: {t.name}: no .qml style")
            gr = raster_grid(t)
            if grid is None:
                grid = gr
            elif gr != grid:
                raise SystemExit(f"{t.name}: grid differs from the first file ({gr} vs {grid})")
        if g["skipped"]:
            print(f"{g['key']}: left out {g['skipped']}")
    years = sorted(all_years)
    gaps = sorted(set(range(years[0], years[-1] + 1)) - set(years))
    if gaps:
        print(f"warning: missing years {gaps}")
    return years, grid


def present_classes(groups: list[dict]) -> list[int]:
    """Class codes listed by the yearly .meta.json files ("classes"), all years."""
    codes = set()
    for g in groups:
        for p in g["files"]:
            if p.name.endswith(".meta.json"):
                codes.update(int(c) for c in json.loads(p.read_text(encoding="utf-8")).get("classes", {}))
    return sorted(codes)


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="Package a warehouse dataset for a Zenodo deposit.")
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--force", action="store_true", help="rebuild every zip")
    args = ap.parse_args()

    cfg_path = args.config.resolve()
    base = cfg_path.parent
    cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    dep, src, out, desc = cfg["deposit"], cfg["source"], cfg["output"], cfg["description"]
    layout = src.get("layout", "index")
    if layout not in ("index", "years"):
        raise SystemExit(f"[source] layout must be 'index' or 'years', got {layout!r}")

    assets = resolve(base, src["assets"])
    spec_path = assets / src["spec"] if src.get("spec") else None
    spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path else None
    if layout == "index" and spec is None:
        raise SystemExit("layout 'index' needs [source] spec")
    include = src.get("include", ["*.tif", "*.qml"])
    level = int(out.get("compress_level", 6))
    sanitize_json = bool(src.get("sanitize_json", True))

    dest = resolve(base, out["dir"]) / dep["id"] / dep["version_dir"]
    upload = dest / "upload"
    upload.mkdir(parents=True, exist_ok=True)
    record_path = dest / "package.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    zips_rec = record.get("zips", {})

    groups = (groups_index(assets, spec, include) if layout == "index"
              else groups_years(assets, include, src["zip_folder"]))
    all_years, grid = check_rasters(groups)

    # ---- zips
    packages, manifest = [], []
    for g in groups:
        years, files = g["years"], g["files"]
        zname = dep["zip_name"].format(deposit=dep["id"], folder=g["key"], year=g.get("year", ""),
                                       start=years[0], end=years[-1])
        zpath = upload / zname
        fp = inputs_fingerprint(files, {"folder": g["zip_folder"], "level": level, "include": include,
                                        "sanitize_json": sanitize_json})
        old = zips_rec.get(zname, {})
        if not args.force and zpath.exists() and old.get("fingerprint") == fp and old.get("bytes") == zpath.stat().st_size:
            md5, sha = old["md5"], old["sha256"]
            print(f"{zname}: up to date")
        else:
            t0 = time.time()
            write_zip(zpath, g["zip_folder"], files, level, sanitize_json)
            md5, sha = file_hashes(zpath)
            print(f"{zname}: written ({fmt_size(zpath.stat().st_size)}, {time.time() - t0:.0f} s, verified)", flush=True)
        size = zpath.stat().st_size
        zips_rec[zname] = {"fingerprint": fp, "bytes": size, "md5": md5, "sha256": sha, "n_files": len(files)}
        packages.append(dict(g, zip=zname, size=size))
        manifest.append([zname, g["zip_folder"], year_span(years), len(years), len(files), f"{size / 1e6:.1f}", md5, sha])
    for stale in set(zips_rec) - {m[0] for m in manifest}:
        zips_rec.pop(stale)
        print(f"note: {stale} is no longer produced (delete it from upload/ by hand if present)")
    with open(dest / "zips_manifest.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["zip", "folder", "years", "n_years", "n_files", "size_mb", "md5", "sha256"])
        w.writerows(manifest)

    # ---- side files
    side = []
    if spec is not None:
        spec_out = upload / spec_path.name
        spec_out.write_text(json.dumps(sanitize(spec), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        side.append((spec_out.name, desc["spec_text"]))
    classes_cfg = cfg["classes"]
    class_rows = read_classes(resolve(base, classes_cfg["table"]))
    classes_out = upload / classes_cfg["name"]
    write_classes(class_rows, classes_cfg["columns"], classes_out)
    side.append((classes_out.name, desc["classes_text"]))
    for extra in cfg.get("extras", []):  # e.g. a preview figure or a table, copied as is
        src_file = resolve(base, extra["file"])
        if not src_file.exists():
            raise SystemExit(f"extra file not found: {src_file} (build it first)")
        dst_file = upload / extra.get("name", src_file.name)
        dst_file.write_bytes(src_file.read_bytes())
        side.append((dst_file.name, extra["text"]))

    # ---- description
    res_deg = grid["res"][0]
    west, south, east, north = grid["bounds"]
    label_col = classes_cfg.get("label", "label")
    values = {
        "summary": html_paragraphs(desc["summary"]),
        "area_text": html_paragraphs(desc["area"]),
        "source_text": html_paragraphs(desc["source"]),
        "notes_text": html_paragraphs(desc.get("notes", "")) if desc.get("notes") else "",
        "region": desc["region"],
        "start": all_years[0],
        "end": all_years[-1],
        "n_years": len(all_years),
        "crs": "WGS 84 (EPSG:4326)" if grid["crs"] == "EPSG:4326" else grid["crs"],
        "res_deg": f"{res_deg:.6g}",
        "res_km": f"{res_deg * 111.32:.1f}",
        "res_m": f"{res_deg * 111320:.0f}",
        "width": grid["width"],
        "height": grid["height"],
        "extent": f"{west:.4f}&deg; to {east:.4f}&deg; longitude, {south:.4f}&deg; to {north:.4f}&deg; latitude",
        "dtype": grid["dtype"],
        "compress": grid["compress"].upper(),
        "nodata": int(grid["nodata"]) if grid["nodata"] is not None else "none",
        "versions": "\n".join(f"<p><strong>{v['version']}</strong></p>\n{html_paragraphs(v['text'])}" for v in desc["versions"]),
        "sources": "\n".join(f"<p>{s}</p>" for s in desc["sources"]),
        "code_text": html_paragraphs(desc["code"]),
        "total_size": fmt_size(sum(p["size"] for p in packages)),
    }
    if layout == "index":
        index_html, no_index = index_blocks(spec, class_rows, "code", label_col)
        pkg_items = [f"<strong>{p['zip']}</strong> &ndash; {html.escape(spec['indices'][p['alias']]['name'])} "
                     f"({p['alias']}), {len(p['years'])} yearly maps (GeoTIFF + QGIS style), {fmt_size(p['size'])}"
                     for p in packages]
        values.update({
            "n_indices": len(spec["indices"]),
            "index_list": ", ".join(f"{html.escape(i['name'].lower())} ({a})" for a, i in spec["indices"].items()),
            "index_blocks": index_html,
            "no_index_classes": no_index,
            "scale": spec["output"]["scale_factor"],
            "spec_id": spec["meta"]["spec_id"],
            "naming": html.escape(spec["output"]["naming"].replace(".tif", "")),
        })
    else:
        by_code = {int(r["code"]): r for r in class_rows}
        codes = present_classes(groups)
        unknown = [c for c in codes if c not in by_code]
        if unknown:
            raise SystemExit(f"codes {unknown} in the maps are not in the class table")
        span_sizes = [p["size"] for p in packages]
        pkg_items = [f"<strong>{dep['zip_name'].format(deposit=dep['id'], folder='{year}', year='{year}', start='', end='')}"
                     f"</strong> &ndash; one archive per year, {all_years[0]} to {all_years[-1]} ({len(packages)} files, "
                     f"{fmt_size(min(span_sizes))} to {fmt_size(max(span_sizes))} each, {values['total_size']} in all), "
                     f"each with {desc['year_contents']}"]
        values.update({
            "n_classes": len(codes),
            "class_list": html_list([f"{c} &ndash; {html.escape(by_code[c][label_col])}" for c in codes]),
            "naming": html.escape(desc["naming"]),
            "zip_folder": html.escape(src["zip_folder"]),
        })
    pkg_items += [f"<strong>{n}</strong> &ndash; {t}" for n, t in side]
    values["packages"] = html_list(pkg_items)
    template = resolve(base, desc["template"]).read_text(encoding="utf-8")
    text = render(template, values)
    (dest / "description.html").write_text(text, encoding="utf-8")

    record.update({
        "deposit": dep["id"],
        "version": dep["version"],
        "layout": layout,
        "config": cfg_path.name,
        "spec_sha256": hashlib.sha256(spec_path.read_bytes()).hexdigest() if spec_path else "",
        "years": year_span(all_years),
        "grid": grid,
        "zips": dict(sorted(zips_rec.items())),
        "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    record_path.write_text(json.dumps(record, indent=1) + "\n")

    todos = [ln.strip() for ln in text.splitlines() if "TODO" in ln]
    print(f"\n{dep['id']} {dep['version']}: {len(packages)} zips ({values['total_size']}), {len(side)} side files -> {dest}")
    if todos:
        print(f"warning: description.html still has {len(todos)} TODO line(s):")
        for t in todos:
            print("   ", t[:140])


if __name__ == "__main__":
    sys.exit(main())
