"""
Direct (non-GEE) download of CHIRPS v3 pentad precipitation, config-driven.
Supports a single year or a list of years, and a single month, a list of
months, or "all" for all 12. Optional post-download integer packing
(uint16 + scale factor), QGIS .qml style sidecars, and an optional monthly
total computed by summing the raw (pre-optimization) pentad values.

Cross-platform: pathlib + rasterio's /vsicurl/, no OS-specific tools.

Usage
-----
python chirps_pentad_download.py --config myconfig.json

Example myconfig.json
----------------------
{
  "year": [2023, 2024, 2025],
  "month": "all",
  "output_dir": "C:/data/chirps",
  "flat_layout": false,
  "bbox": null,
  "prefix": "chirps-v3.0.pentad",
  "overwrite": false,
  "timeout": 60,
  "optimize": true,
  "scale_factor": 1,
  "style": "C:/data/chirps/styles/pentad_precip.qml",
  "monthly": true,
  "style_monthly": "C:/data/chirps/styles/monthly_precip.qml",
  "prefix_monthly": null,
  "base_url": "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/pentad/global/tifs/chirps-v3.0.{year}.{month:02d}.{pentad}.tif"
}

Config keys
-----------
year            int, or list[int] — required.
month           int, list[int], or "all" (all 12 months) — required.
output_dir      str — root data folder; required. The script builds
                PENTADAL/ and MONTHLY/ subfolders under it itself.
flat_layout     bool — if true, all files for a product sit directly under
                its PENTADAL/ or MONTHLY/ folder (no year or year-month
                subfolders); filenames already carry the full date so this
                is collision-free. Default false (hierarchical).
base_url        str — {year}/{month:02d}/{pentad} placeholders; required.
bbox            [xmin, xmax, ymin, ymax] in WGS84, or null for full grid.
prefix          str — pentad output filename prefix. Default
                "chirps-v3.0.pentad".
overwrite       bool — re-fetch/re-write even if output exists. Default false.
timeout         int, seconds — HTTP timeout for full-file downloads. Default 60.
optimize        bool — pack output as uint16 with a scale factor. Default false.
scale_factor    number — multiplier applied before packing to uint16 (e.g.
                100 keeps 2 decimals; 1 rounds to whole mm). Default 100.
style           str, or null — .qml path copied as a per-pentad-file sidecar.
                Ignored (no-op) if null/absent; warns if the path doesn't exist.
monthly         bool — also write a monthly total, summed from the raw
                (pre-optimization) pentad values, so the monthly total is
                exact rather than reconstructed from packed integers.
                Default false.
style_monthly   str, or null — .qml sidecar for the monthly output.
                Ignored if null/absent.
prefix_monthly  str, or null — monthly output filename prefix. Falls back
                to `prefix` if null/absent.
"""

import argparse
import json
import shutil
import warnings
from pathlib import Path

import numpy as np
import rasterio
import requests
from rasterio.windows import from_bounds
from tqdm import tqdm

PENTADS = (1, 2, 3, 4, 5, 6)
REQUIRED_KEYS = {"year", "month", "output_dir", "base_url"}
NODATA_UINT16 = 65535  # ceiling sentinel; valid packed range is 0-65534
NODATA_FLOAT = -9999.0
PENTAD_DIRNAME = "PENTADAL"
MONTHLY_DIRNAME = "MONTHLY"


def load_config(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        config = json.load(f)

    missing = REQUIRED_KEYS - config.keys()
    if missing:
        raise ValueError(f"Config is missing required key(s): {sorted(missing)}")

    config.setdefault("flat_layout", False)
    config.setdefault("bbox", None)
    config.setdefault("prefix", "chirps-v3.0.pentad")
    config.setdefault("overwrite", False)
    config.setdefault("timeout", 60)
    config.setdefault("optimize", False)
    config.setdefault("scale_factor", 100)
    config.setdefault("style", None)
    config.setdefault("monthly", False)
    config.setdefault("style_monthly", None)
    config.setdefault("prefix_monthly", None)
    return config


def _resolve_years(year) -> list[int]:
    if isinstance(year, list):
        return [int(y) for y in year]
    return [int(year)]


def _resolve_months(month) -> list[int]:
    if isinstance(month, str) and month.strip().lower() == "all":
        return list(range(1, 13))
    if isinstance(month, list):
        return [int(m) for m in month]
    return [int(month)]


def _pentad_output_dir(root: Path, year: int, month: int, flat_layout: bool) -> Path:
    base = root / PENTAD_DIRNAME
    if flat_layout:
        return base
    return base / str(year) / f"{year}_{month:02d}"


def _monthly_output_dir(root: Path, year: int, flat_layout: bool) -> Path:
    base = root / MONTHLY_DIRNAME
    if flat_layout:
        return base
    return base / str(year)


def download_chirps_pentad_batch(config: dict) -> list[Path]:
    years = _resolve_years(config["year"])
    months = _resolve_months(config["month"])
    combos = [(y, m) for y in years for m in months]

    written = []
    for year, month in tqdm(combos, desc="year-month batch", unit="month"):
        written.extend(_download_one_month(year, month, config))

    return written


def _expected_pentad_paths(output_dir: Path, prefix: str, year: int, month: int) -> list[Path]:
    return [output_dir / f"{prefix}_{year}-{month:02d}-P{p}.tif" for p in PENTADS]


def _download_one_month(year: int, month: int, config: dict) -> list[Path]:
    bbox = config["bbox"]
    overwrite = config["overwrite"]
    timeout = config["timeout"]
    base_url = config["base_url"]
    optimize = config["optimize"]
    scale_factor = config["scale_factor"]
    style = config["style"]
    monthly = config["monthly"]
    style_monthly = config["style_monthly"]
    prefix_monthly = config["prefix_monthly"]
    flat_layout = config["flat_layout"]

    root = Path(config["output_dir"])
    fmt = {"year": year, "month": month}
    prefix = config["prefix"].format(**fmt)
    output_dir = _pentad_output_dir(root, year, month, flat_layout)
    output_dir.mkdir(parents=True, exist_ok=True)

    resolved_prefix_monthly = prefix_monthly or prefix
    monthly_dir = _monthly_output_dir(root, year, flat_layout) if monthly else None
    monthly_path = (
        monthly_dir / f"{resolved_prefix_monthly}_{year}-{month:02d}.tif" if monthly else None
    )

    # Full-month short-circuit: if everything this month would produce
    # already exists, skip the network entirely — including the raw reads
    # that "monthly" would otherwise force on every run.
    if not overwrite:
        pentad_paths = _expected_pentad_paths(output_dir, prefix, year, month)
        pentad_complete = all(p.exists() for p in pentad_paths)
        monthly_complete = (not monthly) or (monthly_path is not None and monthly_path.exists())

        if pentad_complete and monthly_complete:
            for p in pentad_paths:
                _apply_style_sidecar(style, p)
            if monthly:
                _apply_style_sidecar(style_monthly, monthly_path)
                return pentad_paths + [monthly_path]
            return pentad_paths

    if monthly:
        monthly_dir.mkdir(parents=True, exist_ok=True)

    written = []
    monthly_sum = None
    monthly_nodata_mask = None
    monthly_profile = None

    for pentad in tqdm(PENTADS, desc=f"pentad {year}-{month:02d}", unit="pentad", leave=False):
        out_path = output_dir / f"{prefix}_{year}-{month:02d}-P{pentad}.tif"
        pentad_exists = out_path.exists() and not overwrite
        need_write = not pentad_exists
        need_array = monthly or (need_write and (optimize or bbox is not None))

        url = base_url.format(year=year, month=month, pentad=pentad)

        data = profile = src_nodata = None
        if need_array:
            data, profile, src_nodata = _read_source_array(url, bbox)

        if need_write:
            if data is not None:
                if optimize:
                    packed, packed_profile = _to_uint16(
                        data, src_nodata, scale_factor, profile, source=url
                    )
                    _write_array(packed, packed_profile, out_path, scale_factor)
                else:
                    _write_array(data, profile, out_path)
            else:
                _download_whole_file(url, out_path, timeout)

        _apply_style_sidecar(style, out_path)
        written.append(out_path)

        if monthly:
            monthly_sum, monthly_nodata_mask = _accumulate(
                monthly_sum, monthly_nodata_mask, data, src_nodata
            )
            monthly_profile = profile

    if monthly:
        monthly_out_path = _write_monthly(
            monthly_sum,
            monthly_nodata_mask,
            monthly_profile,
            root,
            year,
            month,
            resolved_prefix_monthly,
            optimize,
            scale_factor,
            style_monthly,
            flat_layout,
        )
        written.append(monthly_out_path)

    return written


def _read_source_array(url: str, bbox: list[float] | None):
    with rasterio.open(f"/vsicurl/{url}") as src:
        if bbox is not None:
            xmin, xmax, ymin, ymax = bbox
            window = from_bounds(xmin, ymin, xmax, ymax, transform=src.transform)
            data = src.read(1, window=window)
            transform = src.window_transform(window)
        else:
            data = src.read(1)
            transform = src.transform
        profile = src.profile.copy()
        nodata = src.nodata
    profile.update(height=data.shape[0], width=data.shape[1], transform=transform)
    return data, profile, nodata


def _download_whole_file(url: str, out_path: Path, timeout: int) -> None:
    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)


def _write_array(data: np.ndarray, profile: dict, out_path: Path, scale_factor: float | None = None) -> None:
    with rasterio.open(out_path, "w", **profile) as dst:
        dst.write(data, 1)
        if scale_factor is not None:
            dst.update_tags(
                1,
                SCALE_FACTOR=str(scale_factor),
                UNITS=f"mm * {scale_factor} (divide by scale_factor to recover mm)",
            )


def _to_uint16(
    data: np.ndarray,
    src_nodata: float | None,
    scale_factor: float,
    profile: dict,
    source: str = "",
) -> tuple[np.ndarray, dict]:
    data = data.astype("float64")

    nodata_mask = np.isnan(data)
    if src_nodata is not None:
        nodata_mask |= data == src_nodata
    else:
        nodata_mask |= data < 0

    scaled = np.round(data * scale_factor)

    ceiling = NODATA_UINT16 - 1
    overflow_mask = (~nodata_mask) & (scaled > ceiling)
    if overflow_mask.any():
        n = int(overflow_mask.sum())
        max_val = data[overflow_mask].max()
        warnings.warn(
            f"{source}: {n} pixel(s) exceed the uint16 ceiling after scaling "
            f"(max {max_val:.1f} > {ceiling / scale_factor:.2f} ceiling). "
            "Clipped rather than allowed to wrap silently."
        )

    scaled = np.clip(scaled, 0, ceiling)
    scaled[nodata_mask] = NODATA_UINT16
    packed = scaled.astype("uint16")

    profile.update(dtype="uint16", nodata=NODATA_UINT16)
    return packed, profile


def _accumulate(monthly_sum, monthly_nodata_mask, data: np.ndarray, src_nodata: float | None):
    d = data.astype("float64")
    mask = np.isnan(d)
    if src_nodata is not None:
        mask |= d == src_nodata
    else:
        mask |= d < 0
    d_filled = np.where(mask, 0.0, d)

    if monthly_sum is None:
        return d_filled.copy(), mask.copy()

    monthly_sum = monthly_sum + d_filled
    monthly_nodata_mask = monthly_nodata_mask | mask
    return monthly_sum, monthly_nodata_mask


def _write_monthly(
    monthly_sum: np.ndarray,
    nodata_mask: np.ndarray,
    pentad_profile: dict,
    root: Path,
    year: int,
    month: int,
    prefix_monthly: str,
    optimize: bool,
    scale_factor: float,
    style_monthly: str | Path | None,
    flat_layout: bool,
) -> Path:
    monthly_dir = _monthly_output_dir(root, year, flat_layout)
    monthly_dir.mkdir(parents=True, exist_ok=True)
    out_path = monthly_dir / f"{prefix_monthly}_{year}-{month:02d}.tif"

    profile = pentad_profile.copy()
    raw = monthly_sum.copy()
    raw[nodata_mask] = NODATA_FLOAT
    profile.update(dtype="float32", nodata=NODATA_FLOAT)

    if optimize:
        packed, packed_profile = _to_uint16(
            raw, NODATA_FLOAT, scale_factor, profile, source=f"monthly {year}-{month:02d}"
        )
        _write_array(packed, packed_profile, out_path, scale_factor)
    else:
        _write_array(raw.astype("float32"), profile, out_path)

    _apply_style_sidecar(style_monthly, out_path)
    return out_path


def _apply_style_sidecar(style: str | Path | None, out_path: Path) -> None:
    if not style:
        return

    style_path = Path(style)
    if not style_path.is_file():
        warnings.warn(f"style '{style_path}' not found — skipping sidecar for {out_path.name}.")
        return

    shutil.copyfile(style_path, out_path.with_suffix(".qml"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Download CHIRPS v3 pentad GeoTIFFs.")
    parser.add_argument("--config", required=True, help="Path to JSON config file.")
    args = parser.parse_args()

    config = load_config(args.config)
    files = download_chirps_pentad_batch(config)
    n_years = len(_resolve_years(config["year"]))
    n_months = len(_resolve_months(config["month"]))
    print(f"Wrote {len(files)} files across {n_years} year(s) x {n_months} month(s) under {Path(config['output_dir']).resolve()}")


if __name__ == "__main__":
    main()