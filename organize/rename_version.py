"""
rename_version.py
-----------------
Rename a warehouse product version in place: the VERSION folder and the version token in
the file names under it, e.g.::

    ZENODO/PLATA-LULC-MB/V001/T1/ASSETS/PLATA_LULC-MB_V001_2020.tif
 -> ZENODO/PLATA-LULC-MB/V100/T1/ASSETS/PLATA_LULC-MB_V100_2020.tif

* The token is replaced in file names only where it stands between separators
  (``_``, ``-`` or ``.`` before; ``_``, ``-`` or ``.`` after), so ``V0010`` or ``XV001``
  are left alone.
* Text files named in ``rewrite`` (e.g. ``manifest.csv``) get every renamed file name
  inside them updated (exact old names standing as whole fields, not
  inside paths), written to ``.part`` and swapped in.
* Renames stay on the same disk: nothing is copied or deleted, data bytes and file
  times are untouched.
* The run is refused if the new version folder exists next to the old one, or if a
  renamed file would land on an existing name. An interrupted run can be run again: it
  picks up from the new folder.

Dry run by default (plan only); add --apply to rename.

Run::

    python rename_version.py --config rename_version.local.toml [--apply]
"""

import argparse
import os
import re
import sys
import tomllib
from pathlib import Path


def load_config(path):
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_dir"] = path.parent
    return cfg


def token_re(old):
    return re.compile(r"(?<=[_.\-])" + re.escape(old) + r"(?=[_.\-])")


def plan_files(folder, rx, new):
    """(old path, new path) for every file under folder whose name holds the token."""
    pairs = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and rx.search(p.name):
            pairs.append((p, p.with_name(rx.sub(new, p.name))))
    return pairs


def rewrite_text(path, names, apply):
    """Replace exact old file names by new ones inside a text file. Returns the count."""
    text = path.read_text(encoding="utf-8")
    olds = sorted(names, key=len, reverse=True)
    # whole fields only (a source path ending in the same name is left alone)
    rx = re.compile(r'(?<![^\s,;"\'])(' + "|".join(re.escape(o) for o in olds)
                    + r')(?![^\s,;"\'])', re.M)
    out, n = rx.subn(lambda m: names[m.group(1)], text)
    if n and apply:
        part = path.with_name(path.name + ".part")
        part.write_text(out, encoding="utf-8")
        os.replace(part, path)
    return n


def main():
    ap = argparse.ArgumentParser(description="Rename a warehouse product version in place.")
    ap.add_argument("--config", required=True, help="TOML config file")
    ap.add_argument("--apply", action="store_true", help="rename (default: dry run, plan only)")
    args = ap.parse_args()
    cfg = load_config(args.config)
    root = Path(cfg["warehouse_root"])
    if not root.is_dir():
        raise SystemExit(f"warehouse_root not found (disk mounted?): {root}")
    old, new = cfg["old"], cfg["new"]
    if not re.fullmatch(r"[A-Za-z0-9]+", old) or not re.fullmatch(r"[A-Za-z0-9]+", new):
        raise SystemExit("old and new must be plain version names (letters and digits)")
    product = root / cfg["product"]
    src, dst = product / old, product / new
    rewrite = cfg.get("rewrite", ["manifest.csv"])
    rx = token_re(old)
    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"[{mode}] {product}: {old} -> {new}")

    # 1. version folder
    if src.is_dir() and dst.exists():
        raise SystemExit(f"both {old} and {new} exist under {product}: resolve by hand")
    if src.is_dir():
        print(f"  folder  {src.relative_to(root)} -> {dst.relative_to(root)}")
        work = src
    elif dst.is_dir():
        print(f"  folder  already {dst.relative_to(root)} (resuming)")
        work = dst
    else:
        raise SystemExit(f"neither {old} nor {new} found under {product}")

    # 2. file names (planned in the current folder, mapped to the renamed one)
    pairs = plan_files(work, rx, new)
    clash = [b for a, b in pairs if b.exists()]
    if clash:
        raise SystemExit(f"{len(clash)} target name(s) exist already, e.g. {clash[0]}")
    names = {a.name: b.name for a, b in pairs}
    left = [p for p in work.rglob("*") if p.is_file() and old in p.name and p.name not in names]
    print(f"  files   {len(pairs)} to rename, e.g.")
    for a, b in pairs[:3]:
        print(f"          {a.name} -> {b.name}")
    if left:
        print(f"  note    {len(left)} name(s) hold '{old}' without separators, kept: "
              f"{left[0].name}")

    # 3. text files that list the names
    texts = [p for p in sorted(work.rglob("*")) if p.is_file() and p.name in rewrite]
    for t in texts:
        n = rewrite_text(t, names, False) if names else 0
        print(f"  rewrite {t.relative_to(work)}: {n} name(s)")

    if not args.apply:
        print("\nDry run: nothing changed. Add --apply to rename.")
        return

    for t in texts:
        if names:
            rewrite_text(t, names, True)
    for a, b in pairs:
        os.rename(a, b)
    if work == src:
        os.rename(src, dst)
    # check
    remaining = [p for p in dst.rglob("*") if p.is_file() and rx.search(p.name)]
    if remaining:
        print(f"  WARNING: {len(remaining)} name(s) still hold the token, e.g. {remaining[0]}")
        sys.exit(1)
    print(f"\nDone: {len(pairs)} file(s) renamed, folder now {dst.relative_to(root)}.")


if __name__ == "__main__":
    main()
