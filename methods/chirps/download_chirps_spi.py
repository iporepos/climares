"""
Direct (non-GEE) download of CHC SPI (Standardized Precipitation Index)
products derived from CHIRPS v3, config-driven.

Downloads pre-computed SPI GeoTIFFs from CHC's pentad-accumulation SPI
archive (https://data.chc.ucsb.edu/products/SPI/CHIRPS3/). Each file is
already a fully computed SPI map for a given accumulation window (in
pentads) ending at a given pentad-of-year — unlike raw CHIRPS
precipitation, there is nothing to sum or re-derive here.

Because CHIRPS pentads are calendar-month-anchored (5 fixed 5-day
pentads plus a 6th variable-length pentad absorbing the rest of the
month), the pentad-of-year marking the END of any calendar month is
always `month * 6` (June -> p36, December -> p72, ...), regardless of
which accumulation window you're pulling. So:

    accum=6   (SPI-1, ~1 month)  -> monthly SPI-1 maps
    accum=12  (SPI-2, ~2 months) -> monthly SPI-2 maps
    accum=18  (SPI-3, ~3 months) -> monthly SPI-3 maps

each retrieved at pentad = month * 6, one file per requested month —
no other pentad numbers are downloaded, since those mark mid-month
accumulation windows, not calendar-month SPI.

Final-only SPI is served from .../<accum>_pentad/; if a given (year,
pentad, accum) isn't out yet as Final (recent months), this script
falls back to .../<accum>_pentad/prelim/SPI_..._PRELIM.tif and also
grabs the companion *_PRELIM_data_used.txt provenance file.

Cross-platform: pathlib + requests, with optional rasterio /vsicurl/
windowed read for bbox clipping (skips the full ~66MB global download
when you only need a region).

Usage
-----
python chirps_spi_download.py --config myconfig.json

Example myconfig.json
----------------------
{
  "year": [2023, 2024, 2025],
  "month": "all",
  "accum": [6, 12, 18],
  "output_dir": "C:/data/chirps_spi",
  "flat_layout": false,
  "bbox": null,
  "overwrite": false,
  "timeout": 60,
  "allow_prelim": true,
  "optimize": false,
  "scale_factor": 100,
  "style": null,
  "prefix": "SPI{spi_n}",
  "base_url": "https://data.chc.ucsb.edu/products/SPI/CHIRPS3/{accum:02d}_pentad/SPI_{accum:02d}PentAccum_{year}_p{pentad:02d}.tif",
  "prelim_base_url": "https://data.chc.ucsb.edu/products/SPI/CHIRPS3/{accum:02d}_pentad/prelim/SPI_{accum:02d}PentAccum_{year}_p{pentad:02d}_PRELIM.tif",
  "prelim_provenance_url": "https://data.chc.ucsb.edu/products/SPI/CHIRPS3/{accum:02d}_pentad/prelim/SPI_{accum:02d}PentAccum_{year}_p{pentad:02d}_PRELIM_data_used.txt"
}

Config keys
-----------
year                    int, or list[int] — required.
month                   int, list[int], or "all" (all 12 months) — required.
accum                   int, or list[int] — pentad accumulation window(s)
                        to pull. 6/12/18 correspond to SPI-1/SPI-2/SPI-3.
                        Required.
output_dir              str — root data folder; required. Files land
                        under <output_dir>/SPI/<accum>_pentad/<year>/.
flat_layout             bool — if true, all files for a given accum sit
                        directly under <accum>_pentad/ (no year
                        subfolder); filenames already carry the year so
                        this is collision-free. Default false.
base_url                str — {accum}/{year}/{pentad} placeholders;
                        required.
prelim_base_url         str — same placeholders, used when the Final
                        file isn't out yet. Required if allow_prelim.
prelim_provenance_url   str — companion *_data_used.txt template.
                        Required if allow_prelim.
allow_prelim            bool — fall back to the prelim product (and
                        fetch its provenance sidecar) when Final 404s.
                        Default true.
bbox                    [xmin, xmax, ymin, ymax] in WGS84, or null for
                        the full global grid.
overwrite               bool — re-fetch/re-write even if output exists.
                        Default false.
timeout                 int, seconds — HTTP timeout for full-file
                        downloads. Default 60.
optimize                bool — pack output as signed int16 (SPI is a
                        signed z-score, so no shift is needed, unlike
                        packing non-negative precipitation into
                        uint16). Default false.
scale_factor            number — multiplier applied before packing into
                        signed int16 (e.g. 1000 keeps 3 decimals; SPI
                        rarely exceeds +/-6, so even scale_factor=1000
                        stays at +/-6000, well inside the +/-32767
                        int16 range). Default 100.
style                   str, or null — .qml path copied as a sidecar
                        for every downloaded file. Ignored if
                        null/absent; warns if the path doesn't exist.
prefix                  str, or null — local output filename prefix,
                        naming the SPI variant. Supports {accum},
                        {spi_n} (accum // 6, e.g. 1/2/3 for
                        accum=6/12/18), {year}, {month}, {pentad}
                        placeholders — e.g. "SPI{spi_n}" yields
                        "SPI1_2025-06.tif". The "_YYYY-MM" monthly
                        suffix is always appended regardless of prefix;
                        if prefix is null, the filename is just
                        "_YYYY-MM.tif" (plus "_PRELIM"/provenance tags
                        where applicable). Does not affect the source
                        URL, only the local filename. Default null.
"""

import argparse
import json
import shutil
import warnings
from pathlib import Path

import numpy as np
import requests
from tqdm import tqdm

try:
    import rasterio
    from rasterio.windows import from_bounds
    from rasterio.errors import RasterioIOError

    HAVE_RASTERIO = True
except ImportError:
    HAVE_RASTERIO = False

    class RasterioIOError(Exception):
        pass


REQUIRED_KEYS = {"year", "month", "accum", "output_dir", "base_url"}
NODATA_INT16 = -32768  # sentinel; valid packed range is -32767..32767
SPI_DIRNAME = "SPI"


def load_config(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        config = json.load(f)

    missing = REQUIRED_KEYS - config.keys()
    if missing:
        raise ValueError(f"Config is missing required key(s): {sorted(missing)}")

    config.setdefault("flat_layout", False)
    config.setdefault("bbox", None)
    config.setdefault("overwrite", False)
    config.setdefault("timeout", 60)
    config.setdefault("allow_prelim", True)
    config.setdefault("prelim_base_url", None)
    config.setdefault("prelim_provenance_url", None)
    config.setdefault("optimize", False)
    config.setdefault("scale_factor", 100)
    config.setdefault("style", None)
    config.setdefault("prefix", None)

    if config["allow_prelim"] and not (
        config["prelim_base_url"] and config["prelim_provenance_url"]
    ):
        raise ValueError(
            "allow_prelim=true requires both prelim_base_url and prelim_provenance_url"
        )

    return config


def _resolve_list(value, cast=int) -> list:
    if isinstance(value, list):
        return [cast(v) for v in value]
    return [cast(value)]


def _resolve_months(month) -> list[int]:
    if isinstance(month, str) and month.strip().lower() == "all":
        return list(range(1, 13))
    return _resolve_list(month)


def _month_end_pentad(month: int) -> int:
    """Pentad-of-year marking the end of a calendar month.

    CHIRPS pentads are calendar-month-anchored (5 fixed 5-day pentads
    plus a 6th variable-length pentad absorbing the rest of the month),
    so every month contributes exactly 6 pentads regardless of its
    length, and this holds for every accumulation window (6/12/18/...):
    the accumulation just reaches further back, the end-of-month pentad
    number doesn't change.
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1-12, got {month}")
    return month * 6


def _accum_dir(root: Path, accum: int, year: int, flat_layout: bool) -> Path:
    base = root / SPI_DIRNAME / f"{accum:02d}_pentad"
    if flat_layout:
        return base
    return base / str(year)


def download_spi_batch(config: dict) -> list[Path]:
    years = _resolve_list(config["year"])
    months = _resolve_months(config["month"])
    accums = _resolve_list(config["accum"])
    combos = [(y, m, a) for y in years for m in months for a in accums]

    written = []
    for year, month, accum in tqdm(combos, desc="year-month-accum", unit="file"):
        result = _download_one(year, month, accum, config)
        if result is not None:
            written.append(result)

    return written


def _download_one(year: int, month: int, accum: int, config: dict) -> Path | None:
    bbox = config["bbox"]
    overwrite = config["overwrite"]
    timeout = config["timeout"]
    allow_prelim = config["allow_prelim"]
    optimize = config["optimize"]
    scale_factor = config["scale_factor"]
    style = config["style"]
    flat_layout = config["flat_layout"]

    pentad = _month_end_pentad(month)
    spi_n = accum // 6
    fmt = {"accum": accum, "year": year, "pentad": pentad, "month": month, "spi_n": spi_n}
    prefix = config["prefix"]

    root = Path(config["output_dir"])
    output_dir = _accum_dir(root, accum, year, flat_layout)
    output_dir.mkdir(parents=True, exist_ok=True)

    final_url = config["base_url"].format(**fmt)
    final_path = output_dir / _local_filename(prefix, fmt, year, month)

    if not overwrite and final_path.exists():
        _apply_style_sidecar(style, final_path)
        return final_path

    if _try_download(final_url, final_path, bbox, timeout, optimize, scale_factor):
        _apply_style_sidecar(style, final_path)
        return final_path

    if not allow_prelim:
        warnings.warn(f"Final SPI not found and allow_prelim=false: {final_url}")
        return None

    prelim_url = config["prelim_base_url"].format(**fmt)
    prelim_path = output_dir / _local_filename(prefix, fmt, year, month, prelim=True)

    if not overwrite and prelim_path.exists():
        _apply_style_sidecar(style, prelim_path)
        return prelim_path

    if not _try_download(prelim_url, prelim_path, bbox, timeout, optimize, scale_factor):
        warnings.warn(
            f"Neither Final nor Prelim SPI found for {year}-{month:02d} "
            f"accum={accum}: {final_url}"
        )
        return None

    provenance_url = config["prelim_provenance_url"].format(**fmt)
    provenance_path = output_dir / _local_filename(
        prefix, fmt, year, month, prelim=True, tag="data_used", ext="txt"
    )
    if overwrite or not provenance_path.exists():
        try:
            _download_whole_file(provenance_url, provenance_path, timeout)
        except requests.HTTPError:
            warnings.warn(f"Prelim data_used.txt not found: {provenance_url}")

    _apply_style_sidecar(style, prelim_path)
    return prelim_path


def _local_filename(
    prefix_template: str | None,
    fmt: dict,
    year: int,
    month: int,
    prelim: bool = False,
    tag: str | None = None,
    ext: str = "tif",
) -> str:
    """Build the on-disk filename: <prefix><suffix>[_PRELIM][_tag].<ext>.

    The prefix names the SPI variant (e.g. "SPI1"/"SPI2"/"SPI3" via a
    template like "SPI{spi_n}", or any literal string) and is optional.
    The "_YYYY-MM" monthly suffix is always enforced regardless of
    whether a prefix is set — if prefix is None/empty, the filename
    just starts with the bare "_YYYY-MM" suffix.
    """
    prefix_part = prefix_template.format(**fmt) if prefix_template else ""
    name = f"{prefix_part}_{year:04d}-{month:02d}"
    if prelim:
        name += "_PRELIM"
    if tag:
        name += f"_{tag}"
    return f"{name}.{ext}"


def _try_download(url, out_path, bbox, timeout, optimize, scale_factor) -> bool:
    """Returns True on success, False if the file doesn't exist yet (404)."""
    needs_processing = optimize or bbox is not None
    try:
        if needs_processing:
            if not HAVE_RASTERIO:
                raise RuntimeError(
                    "optimize=true or bbox set requires rasterio, which is not "
                    "installed (pip install rasterio)"
                )
            _download_processed(url, out_path, bbox, optimize, scale_factor)
        else:
            _download_whole_file(url, out_path, timeout)
        return True
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return False
        raise
    except RasterioIOError:
        return False


def _download_whole_file(url: str, out_path: Path, timeout: int) -> None:
    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)


def _download_processed(url, out_path, bbox, optimize, scale_factor) -> None:
    """Read the source raster (windowed if bbox is set, full otherwise),
    then optionally pack it to int16. This is the only path that ever
    applies `optimize` — a plain streamed download (no bbox, no
    optimize) never touches pixel values, so it can't downcast dtype.
    """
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
        src_nodata = src.nodata
    profile.update(height=data.shape[0], width=data.shape[1], transform=transform)

    if optimize:
        packed, packed_profile = _to_int16(
            data, src_nodata, scale_factor, profile, source=url
        )
        _write_array(packed, packed_profile, out_path, scale_factor)
    else:
        _write_array(data, profile, out_path)


def _write_array(data: np.ndarray, profile: dict, out_path: Path, scale_factor=None) -> None:
    with rasterio.open(out_path, "w", **profile) as dst:
        dst.write(data, 1)
        if scale_factor is not None:
            dst.update_tags(
                1,
                SCALE_FACTOR=str(scale_factor),
                UNITS=f"SPI z-score * {scale_factor} (divide by scale_factor to recover z-score)",
            )


def _to_int16(
    data: np.ndarray,
    src_nodata: float | None,
    scale_factor: float,
    profile: dict,
    source: str = "",
) -> tuple[np.ndarray, dict]:
    """Pack a signed SPI z-score field into int16 via a plain scale.

    SPI is signed and roughly in [-6, 6] at the extreme, so no shift is
    needed (unlike packing non-negative precipitation into uint16):
    scale_factor=1000 tops out around +/-6000, well inside the int16
    range of -32767..32767. NODATA_INT16 (-32768) is reserved as the
    sentinel and excluded from the valid packed range.
    """
    data = data.astype("float64")

    nodata_mask = np.isnan(data)
    if src_nodata is not None:
        nodata_mask |= data == src_nodata

    scaled = np.round(data * scale_factor)

    floor, ceiling = NODATA_INT16 + 1, -(NODATA_INT16 + 1)  # -32767..32767
    overflow_mask = (~nodata_mask) & ((scaled > ceiling) | (scaled < floor))
    if overflow_mask.any():
        n = int(overflow_mask.sum())
        max_abs = np.abs(data[overflow_mask]).max()
        warnings.warn(
            f"{source}: {n} pixel(s) exceed the int16 range after scaling "
            f"(max |value| {max_abs:.2f} > {ceiling / scale_factor:.2f} ceiling). "
            "Clipped rather than allowed to wrap silently."
        )

    scaled = np.clip(scaled, floor, ceiling)
    scaled[nodata_mask] = NODATA_INT16
    packed = scaled.astype("int16")

    profile.update(dtype="int16", nodata=NODATA_INT16)
    return packed, profile


def _apply_style_sidecar(style, out_path: Path) -> None:
    if not style:
        return

    style_path = Path(style)
    if not style_path.is_file():
        warnings.warn(f"style '{style_path}' not found — skipping sidecar for {out_path.name}.")
        return

    shutil.copyfile(style_path, out_path.with_suffix(".qml"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Download CHC SPI (CHIRPS3-based) GeoTIFFs.")
    parser.add_argument("--config", required=True, help="Path to JSON config file.")
    args = parser.parse_args()

    config = load_config(args.config)
    files = download_spi_batch(config)
    n_years = len(_resolve_list(config["year"]))
    n_months = len(_resolve_months(config["month"]))
    n_accums = len(_resolve_list(config["accum"]))
    print(
        f"Wrote {len(files)} files across {n_years} year(s) x {n_months} month(s) x "
        f"{n_accums} accumulation window(s) under {Path(config['output_dir']).resolve()}"
    )


if __name__ == "__main__":
    main()