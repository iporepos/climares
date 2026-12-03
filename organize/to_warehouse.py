"""
to_warehouse.py
---------------
Copy finished outputs or downloads (local disk) into the warehouse, verified, with a manifest.

Each ``[[transfers]]`` block of the config maps files under a local source folder to
warehouse paths with a pattern of tokens, e.g.::

    match = "{var}/MONTHLY/{file}.nc"
    dest  = "COPERNICUS/ERA5/V1/T1/ASSETS/SA/{var}/MONTHLY/{file}.nc"

``match`` is tested against each file's path relative to ``src``; ``{year}`` matches 4
digits, any other ``{token}`` one path segment (or part of one). ``dest`` (relative to
the warehouse root) reuses the tokens, so it can rename files and spread them into
sub-folders. ``src`` may also be a zip file: its members are then extracted straight into
the warehouse (tested against ``match`` by their path in the zip), and the zip stays.

For every file:

* copy to ``<dest>.part``, compare its SHA-256 (read back from the warehouse) with the
  source's, then rename into place: an interrupted run never leaves a half-written file
  under its final name;
* a destination that exists with the same content is skipped; one that differs is a
  conflict, reported and left alone unless the block has ``overwrite = true``;
* ``.aux.xml``, ``.tmp.tif``, ``.partial.tif`` and ``.part`` files are never copied;
* each destination folder gets a ``manifest.csv`` (file, bytes, sha256, source, copied
  time), updated in place, recording what went in.

A block whose source folder holds files still being written (``*.tmp.tif``,
``*.partial.tif``, ``*.part``) is refused. Nothing is ever deleted: the local outputs
stay; remove them by hand after checking.

Dry run by default (plan from names and sizes only); add --apply to copy.

Run::

    python to_warehouse.py --config to_warehouse.local.toml [--only era5] [--apply]
"""

import argparse
import csv
import datetime as dt
import hashlib
import os
import re
import shutil
import sys
import time
import tomllib
import zipfile
from pathlib import Path

NEVER = (".aux.xml", ".tmp.tif", ".partial.tif", ".part")
BUSY = ("*.tmp.tif", "*.partial.tif", "*.part")
MANIFEST = "manifest.csv"
FIELDS = ["file", "bytes", "sha256", "source", "copied_utc"]


def load_config(path):
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_dir"] = path.parent
    return cfg


def rel(cfg, p):
    p = Path(p).expanduser()
    return p if p.is_absolute() else (cfg["_dir"] / p).resolve()


def compile_match(match):
    """'{var}/MONTHLY/{file}.nc' -> regex with named groups."""
    out, pos = "", 0
    for m in re.finditer(r"\{(\w+)\}", match):
        out += re.escape(match[pos:m.start()])
        name = m.group(1)
        out += rf"(?P<{name}>\d{{4}})" if name == "year" else rf"(?P<{name}>[^/]+?)"
        pos = m.end()
    out += re.escape(match[pos:])
    return re.compile("^" + out + "$")


class Member:
    """A file inside a zip, with what the copy needs from a source path."""

    def __init__(self, archive, info):
        self.archive, self.info = archive, info
        self.name, self.size = Path(info.filename).name, info.file_size

    def __str__(self):
        return f"{self.archive}!{self.info.filename}"

    def open(self):
        return zipfile.ZipFile(self.archive).open(self.info)  # checks the CRC at the end of the read


def size(src):
    return src.size if isinstance(src, Member) else src.stat().st_size


def inside(p, src):
    """Path of a source file relative to its folder or zip."""
    return p.info.filename if isinstance(p, Member) else p.relative_to(src).as_posix()


def sha256(path, chunk=8 << 20):
    h = hashlib.sha256()
    with path.open() if isinstance(path, Member) else open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def plan_block(cfg, block, root):
    src = rel(cfg, block["src"])
    if src.is_file() and zipfile.is_zipfile(src):
        busy = []
        with zipfile.ZipFile(src) as z:
            files = [Member(src, i) for i in z.infolist() if not i.is_dir()]
    elif src.is_dir():
        busy = [p for pat in BUSY for p in src.rglob(pat)]
        files = [p for p in sorted(src.rglob("*")) if p.is_file()]
    else:
        raise SystemExit(f"[{block['id']}] source folder (or complete zip) not found: {src}")
    rx = compile_match(block["match"])
    pairs = []
    for p in files:
        if p.name.endswith(NEVER):
            continue
        m = rx.match(inside(p, src))
        if m:
            pairs.append((p, root / block["dest"].format(**m.groupdict())))
    return src, busy, pairs


def read_manifest(folder):
    path = folder / MANIFEST
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["file"]: r for r in csv.DictReader(f)}


def write_manifest(folder, rows):
    tmp = folder / (MANIFEST + ".part")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for name in sorted(rows):
            w.writerow(rows[name])
    os.replace(tmp, folder / MANIFEST)


def copy_verified(src, dst):
    """Copy src to dst through dst.part; returns the verified SHA-256."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    if isinstance(src, Member):  # hashed while it is extracted: unpacking twice is slow
        h = hashlib.sha256()
        with src.open() as f, open(part, "wb") as g:
            while b := f.read(8 << 20):
                h.update(b)
                g.write(b)
        want = h.hexdigest()
        stamp = time.mktime((*src.info.date_time, 0, 0, -1))
        os.utime(part, (stamp, stamp))
    else:
        want = sha256(src)
        shutil.copy2(src, part)
    got = sha256(part)
    if got != want or part.stat().st_size != size(src):
        part.unlink()
        raise RuntimeError(f"verification failed for {dst} (sha256 {got[:12]} != {want[:12]})")
    os.replace(part, dst)
    return want


def main():
    ap = argparse.ArgumentParser(description="Copy finished outputs into the warehouse, verified.")
    ap.add_argument("--config", required=True, help="TOML config file")
    ap.add_argument("--only", help="comma-separated block groups or ids, e.g. era5")
    ap.add_argument("--apply", action="store_true", help="copy (default: dry run, plan only)")
    args = ap.parse_args()
    cfg = load_config(args.config)
    root = rel(cfg, cfg["warehouse_root"])
    if not root.is_dir():
        raise SystemExit(f"warehouse_root not found (disk mounted?): {root}")
    only = {s.strip() for s in args.only.split(",")} if args.only else None
    blocks = [b for b in cfg["transfers"]
              if not only or b["id"] in only or b.get("group") in only]
    if not blocks:
        raise SystemExit("no transfer block selected")

    totals = {"copied": 0, "same": 0, "conflict": 0, "refused": 0, "bytes": 0}
    for block in blocks:
        src, busy, pairs = plan_block(cfg, block, root)
        overwrite = bool(block.get("overwrite", False))
        print(f"\n[{block['id']}] {src} -> {root / Path(block['dest']).parts[0]}/... "
              f"({len(pairs)} file(s), {human(sum(size(p) for p, _ in pairs))})")
        if busy:
            print(f"  REFUSED: {len(busy)} file(s) still being written in the source, e.g. "
                  f"{busy[0].relative_to(src)}; run again when the producing run has finished")
            totals["refused"] += 1
            continue
        if not pairs:
            print("  nothing matches the pattern")
            continue
        new = [(a, b) for a, b in pairs if not b.exists()]
        exist = [(a, b) for a, b in pairs if b.exists()]
        same_size = [(a, b) for a, b in exist if size(a) == b.stat().st_size]
        diff_size = [(a, b) for a, b in exist if size(a) != b.stat().st_size]
        print(f"  new {len(new)}, already there {len(exist)} (same size {len(same_size)}, "
              f"different size {len(diff_size)}){'; overwrite on' if overwrite else ''}")
        for a, b in pairs[:3]:
            print(f"    e.g. {inside(a, src)} -> {b.relative_to(root)}")
        if not args.apply:
            continue

        manifests = {}
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for k, (a, b) in enumerate(pairs, 1):
            rows = manifests.setdefault(b.parent, read_manifest(b.parent) if b.parent.exists() else {})
            if b.exists():
                sa = sha256(a)
                if size(a) == b.stat().st_size and sha256(b) == sa:
                    totals["same"] += 1
                    rows.setdefault(b.name, {"file": b.name, "bytes": size(a), "sha256": sa,
                                             "source": str(a), "copied_utc": now})
                    continue
                if not overwrite:
                    print(f"  CONFLICT (kept, differs): {b.relative_to(root)}")
                    totals["conflict"] += 1
                    continue
            digest = copy_verified(a, b)
            rows[b.name] = {"file": b.name, "bytes": size(a), "sha256": digest,
                            "source": str(a), "copied_utc": now}
            totals["copied"] += 1
            totals["bytes"] += size(a)
            if k % 100 == 0 or k == len(pairs):
                print(f"  {k}/{len(pairs)}", flush=True)
        for folder, rows in manifests.items():
            if rows:
                write_manifest(folder, rows)

    if args.apply:
        print(f"\ncopied {totals['copied']} ({human(totals['bytes'])}), identical {totals['same']}, "
              f"conflicts {totals['conflict']}, refused blocks {totals['refused']}")
    else:
        print("\ndry run: nothing copied (add --apply)")
    return 1 if totals["conflict"] or totals["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
