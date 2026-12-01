"""
organize_naturalearth.py
------------------------
Tidy the Natural Earth folder of the warehouse:

1. extract every zip in ``<scale>/<version>/SRC/`` into ``<scale>/<version>/T0/ASSETS/<group>/``
   (group from the zip name: cultural, physical, else raster; an existing group folder is
   reused whatever its case), flat: a single wrapper folder inside the zip is stripped;
   skipping junk members (__MACOSX/, ._*, .DS_Store) and files already there with the
   same content;
2. verify each zip against what is in T0 (size, or size + CRC32);
3. delete the zip when every member verified (``delete_zips``): T0 then holds the data;
4. remove clutter matching ``remove_patterns`` anywhere under the root.

Dry run by default: prints what it would do and the space it would free. Add --apply
to act. Read the plan first: deletions cannot be undone.

Run::

    python organize_naturalearth.py --config organize_naturalearth.local.toml          # plan
    python organize_naturalearth.py --config organize_naturalearth.local.toml --apply  # act
"""

import argparse
import fnmatch
import shutil
import tomllib
import zipfile
import zlib
from pathlib import Path

JUNK = ("__MACOSX/", ".DS_Store", "._")


def is_junk(member):
    name = member.rstrip("/").split("/")[-1]
    return member.startswith("__MACOSX/") or "/__MACOSX/" in member or name == ".DS_Store" \
        or name.startswith("._")


def group_dir(assets, zip_name, groups):
    """T0/ASSETS/<group>: group from the zip name; reuse an existing folder of any case."""
    stem = zip_name.lower()
    group = next((g for key, g in groups.items() if key in stem), groups.get("*", "raster"))
    if assets.exists():
        for d in assets.iterdir():
            if d.is_dir() and d.name.lower() == group.lower():
                return d
    return assets / group


def crc32(path, chunk=1 << 20):
    c = 0
    with open(path, "rb") as f:
        while block := f.read(chunk):
            c = zlib.crc32(block, c)
    return c & 0xFFFFFFFF


def same(info, target, verify):
    if not target.exists() or target.stat().st_size != info.file_size:
        return False
    return verify != "crc" or crc32(target) == info.CRC


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def main():
    parser = argparse.ArgumentParser(description="Extract Natural Earth zips to T0, verify, tidy.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--apply", action="store_true", help="act (default: dry run, plan only)")
    args = parser.parse_args()
    with open(args.config, "rb") as f:
        cfg = tomllib.load(f)
    root = Path(cfg["root"])
    verify = cfg.get("verify", "size")
    groups = cfg.get("groups", {"cultural": "cultural", "physical": "physical", "*": "raster"})
    act = "" if args.apply else "[dry run] "
    freed, extracted, problems = 0, 0, []

    for zpath in sorted(root.glob(cfg.get("zip_glob", "*/*/SRC/*.zip"))):
        version_dir = zpath.parent.parent
        target = group_dir(version_dir / "T0" / "ASSETS", zpath.name, groups)
        with zipfile.ZipFile(zpath) as zf:
            members = [i for i in zf.infolist() if not i.is_dir() and not is_junk(i.filename)]
            # a zip that wraps everything in one folder (10m_cultural/, HYP_HR/) is extracted
            # flat, like the rest: strip that folder from the member paths
            # (loose files at the zip root, e.g. VERSION, README.md, stay as they are)
            tops = {i.filename.split("/")[0] for i in members if "/" in i.filename}
            wrap = len(tops) == 1
            rel = {i.filename: (i.filename.split("/", 1)[1] if wrap and "/" in i.filename else i.filename)
                   for i in members}
            todo = [i for i in members if not same(i, target / rel[i.filename], verify)]
            print(f"\n{zpath.relative_to(root)} -> {target.relative_to(root)}: "
                  f"{len(members)} files, {len(todo)} to extract")
            if wrap:
                print(f"  (wrapper folder {next(iter(tops))}/ stripped)")
            for info in todo:
                dest = target / rel[info.filename]
                extracted += info.file_size
                if args.apply:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
            # verify (after extraction when applying; in a dry run, files still to extract fail)
            bad = [i.filename for i in members if not same(i, target / rel[i.filename], verify)]
        if bad and args.apply:
            problems.append(f"{zpath.name}: {len(bad)} files do not match (first: {bad[0]}); zip kept")
            print(f"  ! {len(bad)} files do not match; zip kept")
            continue
        if cfg.get("delete_zips", True):
            note = "" if not bad else " (after extraction)"
            print(f"  {act}delete {zpath.name} ({human(zpath.stat().st_size)}){note}")
            freed += zpath.stat().st_size
            if args.apply:
                zpath.unlink()

    patterns = cfg.get("remove_patterns", [".DS_Store", "._*", "__MACOSX"])
    print(f"\nClutter matching {patterns}:")
    for path in sorted(root.rglob("*")):
        if not path.exists() or not any(fnmatch.fnmatch(path.name, p) for p in patterns):
            continue
        size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() \
            else path.stat().st_size
        print(f"  {act}remove {path.relative_to(root)} ({human(size)})")
        freed += size
        if args.apply:
            shutil.rmtree(path) if path.is_dir() else path.unlink()

    print(f"\n{act}extracted {human(extracted)}; freed {human(freed)}")
    for p in problems:
        print("PROBLEM:", p)
    if not args.apply:
        print("Nothing changed. Re-run with --apply to act.")


if __name__ == "__main__":
    main()
