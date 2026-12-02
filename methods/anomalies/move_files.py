"""
Move/rename raster outputs into the asset tree, copying a style (.qml) next to each.

Usage:
    python move_files.py --config move_files.json

Config:
    {
        "src_dir": "...", "dst_dir": "...",
        "prefix": "RSH_MODIS_EVI", "resol": "01K", "scale": "01C", "epoch": "2001U2021",
        "styles": {"default": "...qml", "relative": "...qml", "zscore": "...qml"},
        "folders": {
            "<src subfolder>": {"dst": "<dst subfolder>", "style": "<styles key>",
                                "assemble": "<assemble_* function name>"}
        }
    }
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

# Naming parameters, set from config by main()
PREFIX = RESOL = SCALE = EPOCH = ""

REQUIRED_KEYS = ["src_dir", "dst_dir", "prefix", "resol", "scale", "epoch", "styles", "folders"]

def assemble_annual(nm):
    yr = nm.split("_")[-1]
    stat = nm.split("_")[-2]
    new = f"{PREFIX}_{stat}_{RESOL}_{SCALE}_{yr}".upper()
    return new

def assemble_normal_annual(nm):
    stat = nm.split("_")[-1]

    new = f"{PREFIX}_{stat}_{RESOL}_{SCALE}_{EPOCH}".upper()
    return new

def assemble_normal_monthly(nm):
    stat = nm.split("_")[-1]
    mo = nm.split("_")[-2]
    new = f"{PREFIX}_{stat}-{mo}_{RESOL}_{SCALE}_{EPOCH}".upper()
    return new

def assemble_annual_anomaly_a(nm):
    yr = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-A-{EPOCH}_{RESOL}_{SCALE}_{yr}".upper()
    return new

def assemble_annual_anomaly_r(nm):
    yr = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-R-{EPOCH}_{RESOL}_{SCALE}_{yr}".upper()
    return new

def assemble_annual_anomaly_z(nm):
    yr = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-Z-{EPOCH}_{RESOL}_{SCALE}_{yr}".upper()
    return new


def assemble_monthly_anomaly_a(nm):
    yr = nm.split("_")[-2]
    mo = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-A-{EPOCH}_{RESOL}_{SCALE}_{yr}-{mo}".upper()
    return new

def assemble_monthly_anomaly_r(nm):
    yr = nm.split("_")[-2]
    mo = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-R-{EPOCH}_{RESOL}_{SCALE}_{yr}-{mo}".upper()
    return new

def assemble_monthly_anomaly_z(nm):
    yr = nm.split("_")[-2]
    mo = nm.split("_")[-1]
    new = f"{PREFIX}_ANM-Z-{EPOCH}_{RESOL}_{SCALE}_{yr}-{mo}".upper()
    return new


def main():
    global PREFIX, RESOL, SCALE, EPOCH

    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--config", required=True, help="Path to JSON config file")
    path = parser.parse_args().config
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    missing = [k for k in REQUIRED_KEYS if k not in cfg]
    if missing:
        sys.exit(f"Config {path} is missing required keys: {missing}")

    PREFIX, RESOL, SCALE, EPOCH = cfg["prefix"], cfg["resol"], cfg["scale"], cfg["epoch"]
    src_dir, dst_dir = Path(cfg["src_dir"]), Path(cfg["dst_dir"])

    for d, spec in cfg["folders"].items():
        assemble_func = globals().get(spec["assemble"])
        if assemble_func is None:
            sys.exit(f"Unknown assemble function: {spec['assemble']}")
        if spec["style"] not in cfg["styles"]:
            sys.exit(f"Unknown style key: {spec['style']}")
        style_file = Path(cfg["styles"][spec["style"]])

        src_folder = src_dir / d
        print(src_folder.is_dir())

        dst_folder = dst_dir / spec["dst"]
        print(dst_folder)
        dst_folder.mkdir(exist_ok=True, parents=True)
        print(dst_folder.is_dir())

        for f in sorted(src_folder.glob("*.tif")):
            print(f.stem, end="\t>>>\t")

            new_name = assemble_func(f.stem)
            print(new_name)

            shutil.move(f, dst_folder / f"{new_name}.tif")
            shutil.copy(style_file, dst_folder / f"{new_name}.qml")


if __name__ == "__main__":
    main()
