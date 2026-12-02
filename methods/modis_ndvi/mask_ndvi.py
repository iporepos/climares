"""
Mask NDVI rasters to land-only and optimize file size.

- Uses a vector land mask (shapefile, gpkg, geojson, etc.)
- Crops output to the vector's bounding box (snapped to the NDVI grid)
- Burns geometries on the fly to match each NDVI grid
- Sets non-land pixels to nodata
- Optionally renames output files via string replacement
- Optionally produces an additional 8-bit version (scale 100, Int8)
- Compresses with DEFLATE/ZSTD + PREDICTOR + tiling

Dependencies:
    rasterio, fiona, shapely, numpy

    Recommended to run under a virtual environment to avoid conflicts
    between pip-installed packages and system-level GDAL bindings:

        python3 -m venv venv
        source venv/bin/activate
        pip install rasterio fiona shapely numpy

    A conda environment with GDAL/rasterio already configured works too.

Usage:
    python mask_ndvi.py --config config.json

JSON configuration structure:
{
    "ndvi_dir": "/path/to/input/tifs",
    "output_dir": "/path/to/output",
    "landmask_vector": "/path/to/land.gpkg",
    "landmask_layer": "land_no_polar",
    "nodata": 32767,
    "glob_pattern": "*.tif",
    "filename_replace": {
        "old": "_01K_01K",
        "new": "_01K_10K"
    },
    "sidecar_ext": [".qml"],
    "reclassify_nodata": [-3000],
    "8bit": true,
    "8bit_only": false,
    "qml_style": "/path/to/style_16bit.qml",
    "qml_style_8bit": "/path/to/style_8bit.qml",
    "compress": "deflate",
    "predictor": 2,
    "tiled": true,
    "blockxsize": 256,
    "blockysize": 256
}

Parameters:
    ndvi_dir          : str   — Directory containing input NDVI GeoTIFFs.
    output_dir        : str   — Directory for masked/cropped output files.
    landmask_vector   : str   — Path to a vector file (shp, gpkg, geojson, etc.)
                                defining land areas. Geometries must be in the
                                same CRS as the NDVI rasters.
    landmask_layer    : str   — Optional. Layer name to read from a multi-layer
                                file (e.g. GeoPackage). If omitted, the first
                                (default) layer is used. Ignored for single-layer
                                formats like shapefiles.
    nodata            : int   — Nodata value to assign to non-land pixels.
                                Must be outside the valid NDVI range.
                                Default: 32767
    glob_pattern      : str   — Glob pattern to select input files.
                                Default: "*.tif"
    filename_replace  : obj   — Optional. String replacement applied to output
                                filenames (both .tif and sidecar files). Keys:
                                  "old" : str — substring to find
                                  "new" : str — substring to replace with
                                Omit or set to null to keep original names.
    sidecar_ext       : list  — Optional. List of sidecar file extensions to
                                copy alongside each raster, renaming them with
                                the same filename_replace rule. Example:
                                  [".qml", ".xml", ".clr"]
                                Default: [".qml"]
    reclassify_nodata : list  — Optional. List of pixel values in the source
                                raster that should be treated as nodata and
                                reclassified to the output nodata value. Useful
                                when the source uses undeclared fill values
                                (e.g. -3000). Example:
                                  [-3000, -28672]
                                Omit or set to null to skip reclassification.
    8bit              : bool  — Optional. If true, produces an additional 8-bit
                                (Int8) version of each raster alongside the 16-bit
                                output. The source scale (10000) is rescaled to
                                100, giving a valid range of -100 to 100. Nodata
                                is set to 127 (Int8 upper cap). The 8-bit filename
                                replaces the second namespace from the right:
                                  _01K_10K_ -> _01K_01C_
                                where "01C" denotes scale factor 100 (centi).
                                Sidecar files are also copied for the 8-bit
                                version. Default: false
    8bit_only         : bool  — Optional. If true, only the 8-bit version is
                                kept. The 16-bit raster is still produced as an
                                intermediate but is removed after the 8-bit
                                conversion. Implies "8bit": true. Its sidecars
                                and QML style are also skipped.
                                Default: false
    qml_style         : str   — Optional. Path to a QML style file to use for
                                the 16-bit output. When set, this file is copied
                                as the .qml sidecar for each output raster,
                                taking precedence over any .qml copied from the
                                source via sidecar_ext. Other sidecar extensions
                                are still copied normally.
                                Omit or set to null to use source sidecars.
    qml_style_8bit    : str   — Optional. Path to a QML style file to use for
                                the 8-bit output. Only relevant when "8bit" is
                                true. If omitted, 8-bit files get no .qml unless
                                a source sidecar exists.
                                Omit or set to null to skip.
    compress          : str   — Compression algorithm: "deflate", "zstd", "lzw".
                                Default: "deflate"
    predictor         : int   — Compression predictor (2 = horizontal differencing
                                for integer data). Default: 2
    tiled             : bool  — Write tiled GeoTIFF. Default: true
    blockxsize        : int   — Tile width in pixels. Default: 256
    blockysize        : int   — Tile height in pixels. Default: 256
"""

import sys
import json
import shutil
import argparse
from pathlib import Path

import numpy as np
import fiona
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import shape


# --- Defaults ---
DEFAULTS = {
    "nodata": 32767,
    "glob_pattern": "*.tif",
    "landmask_layer": None,
    "filename_replace": None,
    "sidecar_ext": [".qml"],
    "reclassify_nodata": None,
    "8bit": False,
    "8bit_only": False,
    "qml_style": None,
    "qml_style_8bit": None,
    "compress": "deflate",
    "predictor": 2,
    "tiled": True,
    "blockxsize": 256,
    "blockysize": 256,
}


def load_config(config_path: str) -> dict:
    """Load and validate the JSON configuration file."""
    path = Path(config_path)
    if not path.exists():
        print(f"ERROR: Config file not found: {path}")
        sys.exit(1)

    with open(path) as f:
        cfg = json.load(f)

    # required keys
    for key in ("ndvi_dir", "output_dir", "landmask_vector"):
        if key not in cfg:
            print(f"ERROR: Missing required config key: '{key}'")
            sys.exit(1)

    # apply defaults
    for key, val in DEFAULTS.items():
        cfg.setdefault(key, val)

    # resolve paths
    cfg["ndvi_dir"] = Path(cfg["ndvi_dir"])
    cfg["output_dir"] = Path(cfg["output_dir"])
    cfg["landmask_vector"] = Path(cfg["landmask_vector"])
    if cfg.get("qml_style"):
        cfg["qml_style"] = Path(cfg["qml_style"])
    if cfg.get("qml_style_8bit"):
        cfg["qml_style_8bit"] = Path(cfg["qml_style_8bit"])

    # 8bit_only implies 8bit
    if cfg["8bit_only"]:
        cfg["8bit"] = True

    return cfg


def build_profile_update(cfg: dict) -> dict:
    """Build the rasterio profile update dict from config."""
    return {
        "driver": "GTiff",
        "dtype": "int16",
        "nodata": cfg["nodata"],
        "compress": cfg["compress"],
        "predictor": cfg["predictor"],
        "tiled": cfg["tiled"],
        "blockxsize": cfg["blockxsize"],
        "blockysize": cfg["blockysize"],
    }


def fix_filename(name: str, replace_cfg) -> str:
    """Apply optional string replacement to filename."""
    if replace_cfg and replace_cfg.get("old") and replace_cfg.get("new") is not None:
        return name.replace(replace_cfg["old"], replace_cfg["new"])
    return name


def copy_sidecars(tif_path: Path, output_dir: Path, replace_cfg, sidecar_exts: list,
                   skip_qml: bool = False):
    """Copy and rename sidecar files (.qml, .xml, etc.) alongside the output raster.

    If skip_qml is True, .qml files are skipped (a custom style takes precedence).
    """
    stem = tif_path.stem
    for ext in sidecar_exts:
        if skip_qml and ext.lower() == ".qml":
            continue
        sidecar = tif_path.with_suffix(ext)
        if sidecar.exists():
            out_name = fix_filename(stem + ext, replace_cfg)
            out_path = output_dir / out_name
            shutil.copy2(sidecar, out_path)
            print(f"    sidecar: {sidecar.name} -> {out_name}")


def apply_qml_style(qml_path: Path, tif_output_path: Path):
    """Copy a QML style file to match a raster output filename."""
    dst = tif_output_path.with_suffix(".qml")
    shutil.copy2(qml_path, dst)
    print(f"    style:   {qml_path.name} -> {dst.name}")


# --- 8-bit configuration ---
NODATA_8BIT = 127
SCALE_16BIT = 10000
SCALE_8BIT = 100


def name_8bit(name: str) -> str:
    """Convert a 16-bit filename to its 8-bit counterpart.

    Replaces the second namespace from the right:
        NASA_MODIS_NDVI_01K_10K_2000-08.tif
        -> NASA_MODIS_NDVI_01K_01C_2000-08.tif
    """
    return name.replace("_10K_", "_01C_")


def write_8bit(src_16bit_path: Path, output_path: Path, profile_update: dict,
               block_h: int):
    """
    Read the already-masked 16-bit raster and produce an 8-bit version.
    Rescales from 10000 to 100. Nodata (32767 in 16-bit) becomes 127.
    """
    with rasterio.open(src_16bit_path) as src:
        nodata_16 = src.nodata
        profile = src.profile.copy()
        profile.update({
            "dtype": "int8",
            "nodata": NODATA_8BIT,
            "compress": profile_update["compress"],
            "predictor": profile_update["predictor"],
            "tiled": profile_update["tiled"],
            "blockxsize": profile_update["blockxsize"],
            "blockysize": profile_update["blockysize"],
        })

        with rasterio.open(output_path, "w", **profile) as dst:
            for row_start in range(0, src.height, block_h):
                h = min(block_h, src.height - row_start)
                window = rasterio.windows.Window(0, row_start, src.width, h)

                data = src.read(1, window=window).astype(np.float32)

                # identify nodata pixels before rescaling
                is_nodata = data == nodata_16

                # rescale: 10000 -> 100
                data = np.round(data * (SCALE_8BIT / SCALE_16BIT)).astype(np.int8)

                # clamp valid range and restore nodata
                data = np.clip(data, -SCALE_8BIT, SCALE_8BIT)
                data[is_nodata] = NODATA_8BIT

                dst.write(data, 1, window=window)

    out_mb = output_path.stat().st_size / 1e6
    print(f"    8-bit: {output_path.name} ({out_mb:.1f} MB)")


def load_land_geometries(vector_path: Path, layer: str = None):
    """Load all geometries and total bounds from the vector land mask."""
    layer_label = f"{vector_path.name}:{layer}" if layer else vector_path.name
    print(f"Loading land geometries from {layer_label}...")

    # list available layers if it's a multi-layer format
    available = fiona.listlayers(vector_path)
    if layer and layer not in available:
        print(f"ERROR: Layer '{layer}' not found in {vector_path.name}")
        print(f"  Available layers: {available}")
        sys.exit(1)

    open_kwargs = {"layer": layer} if layer else {}
    geoms = []
    with fiona.open(vector_path, **open_kwargs) as src:
        vector_crs = src.crs
        total_bounds = src.bounds  # (minx, miny, maxx, maxy)
        print(f"  Using layer: '{src.name}'")
        for feature in src:
            geoms.append(shape(feature["geometry"]))
    print(f"  Loaded {len(geoms)} feature(s)")
    print(f"  Vector bounds: {total_bounds}")
    return geoms, total_bounds, vector_crs


def snap_window(src, bounds):
    """
    Compute a pixel-aligned read window from geographic bounds.
    Returns the window and the new (cropped) transform.
    """
    minx, miny, maxx, maxy = bounds

    # get the window in pixel space, round outward to include partial pixels
    win_float = window_from_bounds(minx, miny, maxx, maxy, src.transform)
    win = win_float.round_offsets().round_lengths(op="ceil")

    # clamp to raster dimensions
    row_off = max(0, win.row_off)
    col_off = max(0, win.col_off)
    row_end = min(src.height, win.row_off + win.height)
    col_end = min(src.width, win.col_off + win.width)
    win = rasterio.windows.Window(col_off, row_off, col_end - col_off, row_end - row_off)

    # compute the transform for the cropped window
    win_transform = src.window_transform(win)

    return win, win_transform


def mask_ndvi(ndvi_path: Path, land_geoms: list, crop_bounds: tuple,
              output_path: Path, profile_update: dict, block_h: int,
              reclassify_nodata: list = None):
    """
    Apply vector land mask to NDVI raster, crop to bounds,
    and write compressed output. Optionally reclassify source
    fill values to the output nodata.
    """
    nodata = profile_update["nodata"]
    reclass_vals = set(reclassify_nodata) if reclassify_nodata else set()

    with rasterio.open(ndvi_path) as src:
        # compute the crop window snapped to pixel grid
        crop_win, crop_transform = snap_window(src, crop_bounds)
        crop_height = crop_win.height
        crop_width = crop_win.width

        print(f"  Original: {src.height} x {src.width}")
        print(f"  Cropped:  {crop_height} x {crop_width}")

        # build land mask for the cropped extent only
        is_ocean = geometry_mask(
            geometries=land_geoms,
            out_shape=(crop_height, crop_width),
            transform=crop_transform,
            invert=False,  # True = outside geometries (ocean)
        )

        # update profile for cropped output
        profile = src.profile.copy()
        profile.update(profile_update)
        profile.update(
            height=crop_height,
            width=crop_width,
            transform=crop_transform,
        )

        with rasterio.open(output_path, "w", **profile) as dst:
            for row_start in range(0, crop_height, block_h):
                h = min(block_h, crop_height - row_start)
                read_window = rasterio.windows.Window(
                    crop_win.col_off,
                    crop_win.row_off + row_start,
                    crop_width,
                    h,
                )
                write_window = rasterio.windows.Window(0, row_start, crop_width, h)

                ndvi = src.read(1, window=read_window)
                ocean_block = is_ocean[row_start:row_start + h, :]

                # reclassify source fill values to nodata
                for val in reclass_vals:
                    ndvi = np.where(ndvi == val, nodata, ndvi)

                # mask ocean pixels
                ndvi = np.where(ocean_block, nodata, ndvi).astype(np.int16)
                dst.write(ndvi, 1, window=write_window)

    # report sizes
    in_mb = ndvi_path.stat().st_size / 1e6
    out_mb = output_path.stat().st_size / 1e6
    pct = (1 - out_mb / in_mb) * 100
    print(f"    {in_mb:.1f} MB -> {out_mb:.1f} MB  (-{pct:.0f}%)")


def main():
    parser = argparse.ArgumentParser(
        description="Mask NDVI rasters to land-only with vector mask, crop, and compress."
    )
    parser.add_argument(
        "--config", required=True,
        help="Path to JSON configuration file."
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    cfg["output_dir"].mkdir(parents=True, exist_ok=True)

    if not cfg["landmask_vector"].exists():
        print(f"ERROR: Land mask vector not found at {cfg['landmask_vector']}")
        sys.exit(1)

    land_geoms, crop_bounds, vector_crs = load_land_geometries(
        cfg["landmask_vector"], cfg.get("landmask_layer")
    )
    profile_update = build_profile_update(cfg)
    block_h = cfg["blockysize"]

    # find input files
    ndvi_files = sorted(cfg["ndvi_dir"].glob(cfg["glob_pattern"]))
    if not ndvi_files:
        print(f"No files matching '{cfg['glob_pattern']}' in {cfg['ndvi_dir']}")
        sys.exit(1)

    print(f"\nProcessing {len(ndvi_files)} file(s)...\n")

    for ndvi_path in ndvi_files:
        out_name = fix_filename(ndvi_path.name, cfg["filename_replace"])
        output_path = cfg["output_dir"] / out_name

        print(f"  {ndvi_path.name} -> {out_name}")
        try:
            mask_ndvi(ndvi_path, land_geoms, crop_bounds, output_path,
                      profile_update, block_h, cfg["reclassify_nodata"])

            # 16-bit sidecars (skip entirely if 8bit_only)
            if not cfg["8bit_only"]:
                has_custom_qml = cfg.get("qml_style") and cfg["qml_style"].exists()
                copy_sidecars(ndvi_path, cfg["output_dir"],
                              cfg["filename_replace"], cfg["sidecar_ext"],
                              skip_qml=has_custom_qml)
                if has_custom_qml:
                    apply_qml_style(cfg["qml_style"], output_path)

            # optional 8-bit version
            if cfg["8bit"]:
                out_name_8 = name_8bit(out_name)
                output_path_8 = cfg["output_dir"] / out_name_8
                write_8bit(output_path, output_path_8, profile_update, block_h)

                # 8-bit sidecars: custom qml_style_8bit takes precedence
                has_custom_qml_8 = cfg.get("qml_style_8bit") and cfg["qml_style_8bit"].exists()
                replace_8bit = {"old": "_10K_", "new": "_01C_"}
                copy_sidecars(ndvi_path, cfg["output_dir"],
                              replace_8bit, cfg["sidecar_ext"],
                              skip_qml=has_custom_qml_8)
                if has_custom_qml_8:
                    apply_qml_style(cfg["qml_style_8bit"], output_path_8)

                # remove 16-bit intermediate if 8bit_only
                if cfg["8bit_only"]:
                    output_path.unlink()
                    print(f"    removed 16-bit intermediate: {out_name}")

        except Exception as e:
            print(f"  FAILED: {ndvi_path.name} — {e}")

    print("\nDone.")


if __name__ == "__main__":
    main()