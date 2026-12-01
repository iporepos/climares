"""
view_map.py
-----------
Render one raster map (GeoTIFF or NetCDF) as a single-column figure in the
house style (``figstyle.py``, spec: FIGURES.md).

The config (TOML, see ``config.example.toml``) sets the raster and its band/date,
the projection and frame, the basemap (Natural Earth), the study region, extra
vector layers, place labels, the colour scale and the details text.

Run::

    python view_map.py --config config.local.toml [--svg]

Writes ``<name>.jpg`` (details) and ``<name>_clean.jpg`` (clean) at 600 dpi, plus a
copy of the config, so every figure can be reproduced.
"""

import argparse
import datetime as dt
import re
import shutil
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib import font_manager
from rasterio.enums import Resampling
from rasterio.transform import from_bounds as transform_from_bounds
from rasterio.warp import reproject, transform_bounds, transform_geom
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import box, mapping, shape

import figstyle as fs

# Scale codes in warehouse file names: stored value x factor = physical value
SCALE_TOKENS = {"010": 0.1, "01C": 0.01, "001": 1.0}
# Study region outline: neutral grey (author's choice for climares, replacing the
# spec's green), darker than the country line; darker still over the veil
REGION_GREY = "#4d4d4d"
REGION_GREY_DARK = "#1f1f1f"
# Metric-compatible stand-ins when Arial is not installed
ARIAL_FALLBACKS = ["Liberation Sans", "Arimo", "Nimbus Sans"]


# CONFIG AND STYLE
# =======================================================================


def load_config(path):
    """Load the TOML config and expand ``{warehouse}`` in every string."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    root = cfg.get("paths", {}).get("warehouse", "")

    def expand(obj):
        if isinstance(obj, str):
            return obj.replace("{warehouse}", root)
        if isinstance(obj, list):
            return [expand(o) for o in obj]
        if isinstance(obj, dict):
            return {k: expand(v) for k, v in obj.items()}
        return obj

    cfg = expand(cfg)
    cfg["_config_path"] = path
    return cfg


def use_style(page):
    """House style; Arial replaced by a metric-compatible font if missing."""
    fs.use()
    fs.set_page(page.get("width_double_mm"), page.get("width_single_mm"))
    installed = {f.name for f in font_manager.fontManager.ttflist}
    if "Arial" not in installed:
        sub = next((f for f in ARIAL_FALLBACKS if f in installed), None)
        if sub:
            plt.rcParams.update({"font.family": sub, "mathtext.rm": sub, "mathtext.bf": f"{sub}:bold"})
            print(f"note   Arial not installed; using {sub} (same metrics)")


# RASTER
# =======================================================================


def resolve_scale(raster_cfg, path):
    """Scale factor: a number, or "auto" (from the file-name code)."""
    scale = raster_cfg.get("scale", "auto")
    if scale != "auto":
        return float(scale)
    for token in re.split(r"[_.]", Path(path).name):
        if token in SCALE_TOKENS:
            return SCALE_TOKENS[token]
    return 1.0


def netcdf_band_for_time(src, when):
    """1-based band of a GDAL-read NetCDF for a date string, and its time stamp."""
    tags = src.tags()
    values = tags.get("NETCDF_DIM_time_VALUES")
    units = tags.get("time#units", "")
    if not values or " since " not in units:
        raise ValueError("NetCDF has no readable time dimension; use `band` instead.")
    step, origin = units.split(" since ")
    origin = dt.datetime.fromisoformat(origin.strip()[:19])
    step_s = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}[step.strip()]
    times = [origin + dt.timedelta(seconds=float(v) * step_s) for v in values.strip("{}").split(",")]
    target = dt.datetime.fromisoformat(when)
    deltas = [abs((t - target).total_seconds()) for t in times]
    i = int(np.argmin(deltas))
    if deltas[i] > 86400:
        raise ValueError(f"No time step near {when} (closest: {times[i]:%Y-%m-%d}).")
    return i + 1, times[i]


def read_projected(raster_cfg, crs, extent, pixels):
    """
    Raster resampled onto a square grid of ``pixels`` x ``pixels`` covering ``extent``
    (x0, x1, y0, y1, in ``crs``), averaged to display resolution. Only the source
    window under the frame is read. Returns a masked array in physical units and info.
    """
    path = raster_cfg["path"]
    variable = raster_cfg.get("variable", "")
    source = f'NETCDF:"{path}":{variable}' if variable else path
    x0, x1, y0, y1 = extent
    dst_transform = transform_from_bounds(x0, y0, x1, y1, pixels, pixels)

    with rasterio.open(source) as src:
        band, when = int(raster_cfg.get("band", 1)), None
        if raster_cfg.get("time"):
            band, when = netcdf_band_for_time(src, raster_cfg["time"])
        src_crs = src.crs or "EPSG:4326"  # ERA5 NetCDF carries no CRS: lon/lat

        # source window under the frame, read at most ~2x the display resolution
        l, b, r, t = transform_bounds(crs, src_crs, x0, y0, x1, y1, densify_pts=64)
        sb = src.bounds
        l, b, r, t = max(l, sb.left), max(b, sb.bottom), min(r, sb.right), min(t, sb.top)
        if l >= r or b >= t:
            raise ValueError("The frame does not overlap the raster.")
        win = window_from_bounds(l, b, r, t, transform=src.transform).round_offsets().round_lengths()
        factor = max(1.0, max(win.width, win.height) / (2 * pixels))
        shape_r = (max(1, int(win.height / factor)), max(1, int(win.width / factor)))
        arr = src.read(band, window=win, out_shape=shape_r, masked=True,
                       resampling=Resampling.average if factor > 1 else Resampling.nearest)
        arr = np.ma.masked_invalid(arr.astype("float64")).filled(np.nan)
        win_transform = src.window_transform(win) * rasterio.Affine.scale(
            win.width / shape_r[1], win.height / shape_r[0])

        data = np.full((pixels, pixels), np.nan)
        reproject(arr, data, src_transform=win_transform, src_crs=src_crs, src_nodata=np.nan,
                  dst_transform=dst_transform, dst_crs=crs, dst_nodata=np.nan,
                  resampling=Resampling.average)
        data = data * src.scales[band - 1] + src.offsets[band - 1]
        scale = resolve_scale(raster_cfg, path)
        res = src.res
        n_source = int(np.isfinite(arr).sum() * factor**2)  # valid source cells in the window
    data = np.ma.masked_invalid(data * scale)
    info = {"band": band, "time": when, "scale": scale, "src_res": res, "n_source": n_source,
            "display_km": (x1 - x0) / pixels / 1000}
    return data, info


# COLOUR
# =======================================================================


def cmap_from_qml(qml_path, scale):
    """(cmap, norm or None, vmin, vmax) from a QGIS raster style; QML values are raw."""
    shader = ET.parse(qml_path).getroot().find(".//colorrampshader")
    if shader is None:
        raise ValueError(f"No colour ramp shader in {qml_path}")
    items = shader.findall("item")
    if items:
        values = [float(i.get("value")) * scale for i in items]
        colors = [mcolors.to_rgba(i.get("color"), alpha=int(i.get("alpha", 255)) / 255) for i in items]
    else:  # gradient ramp: color1 .. stops .. color2
        props = {o.get("name"): o.get("value") for o in shader.iter("Option")}
        props |= {p.get("k"): p.get("v") for p in shader.iter("prop")}

        def rgba(s):
            return tuple(int(x) / 255 for x in s.split(",")[:4])

        vmin = float(shader.get("minimumValue")) * scale
        vmax = float(shader.get("maximumValue")) * scale
        stops = [(0.0, rgba(props["color1"]))]
        for stop in filter(None, (props.get("stops") or "").split(":")):
            pos, col = stop.split(";")[:2]
            stops.append((float(pos), rgba(col)))
        stops.append((1.0, rgba(props["color2"])))
        values = [vmin + p * (vmax - vmin) for p, _ in stops]
        colors = [c for _, c in stops]
    vmin, vmax = values[0], values[-1]
    if shader.get("colorRampType", "INTERPOLATED") == "INTERPOLATED":
        pos = [(v - vmin) / (vmax - vmin) for v in values]
        return mcolors.LinearSegmentedColormap.from_list("qml", list(zip(pos, colors))), None, vmin, vmax
    cmap = mcolors.ListedColormap(colors[1:] if len(colors) > 1 else colors)
    return cmap, mcolors.BoundaryNorm(values, cmap.N), vmin, vmax


def named_cmap(name):
    """House scales by name, else any matplotlib colour map."""
    house = {
        "diverging_up_adverse": fs.diverging(True),     # high values red
        "diverging_down_adverse": fs.diverging(False),  # low values red
        "plasma_cut": fs.PLASMA,
        "squeezed": fs.squeezed(),
        "ordinal_blue": mcolors.LinearSegmentedColormap.from_list("ordinal_blue", fs.ORDINAL_BLUE),
    }
    return house[name] if name in house else plt.get_cmap(name)


def build_color(style, data, raster_path, scale):
    """cmap, norm and whether the scale is symmetric (signed tick labels)."""
    name = style.get("cmap", "viridis")
    norm, symmetric = None, style.get("symmetric", False)
    values = data.compressed()
    if name == "qml":
        cmap, norm, vmin, vmax = cmap_from_qml(
            style.get("qml") or str(Path(raster_path).with_suffix(".qml")), scale)
    else:
        cmap = named_cmap(name)
        if symmetric:  # spec: symmetric at the 95th percentile of |values|
            vmax = float(np.percentile(np.abs(values), 95)) if values.size else 1.0
            vmin = -vmax
        else:
            p_lo, p_hi = style.get("auto_percentiles", [2, 98])
            vmin, vmax = np.percentile(values, [p_lo, p_hi]) if values.size else (0.0, 1.0)
    vmin, vmax = style.get("vmin", vmin), style.get("vmax", vmax)
    if style.get("reverse", False):
        cmap = cmap.reversed()
    cmap = cmap.with_extremes(bad=(0, 0, 0, 0))
    if norm is None or "vmin" in style or "vmax" in style:
        norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
    return cmap, norm, symmetric


# VECTORS
# =======================================================================


def read_layer(cfg, crs, bbox_ll=None):
    """A vector layer (path, optional layer and pandas `where` query) in the map CRS."""
    gdf = gpd.read_file(cfg["path"], layer=cfg.get("layer") or None, bbox=bbox_ll)
    if cfg.get("where"):
        gdf = gdf.query(cfg["where"])
    return gdf.to_crs(crs)


def frame_extent(view, crs, region):
    """
    Square frame (x0, x1, y0, y1) in the map CRS around the region or the bbox, with
    `pad` margin (spec: regional maps on the region's bounding box, 4 %).
    """
    if view.get("frame", "region") == "region" and region is not None:
        x0, y0, x1, y1 = region.bounds
    else:
        lon0, lat0, lon1, lat1 = view["bbox"]
        x0, y0, x1, y1 = shape(transform_geom("EPSG:4326", crs, mapping(
            box(lon0, lat0, lon1, lat1).segmentize(0.5)))).bounds
    half = (1 + view.get("pad", 0.04)) * max(x1 - x0, y1 - y0) / 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - half, cx + half, cy - half, cy + half


def lonlat_box(extent, crs, margin=2.0):
    """Lon/lat box around the frame, for reading and clipping vectors."""
    x0, x1, y0, y1 = extent
    l, b, r, t = transform_bounds(crs, "EPSG:4326", x0, y0, x1, y1, densify_pts=64)
    return (max(l - margin, -180), max(b - margin, -90), min(r + margin, 180), min(t + margin, 90))


# FIGURE
# =======================================================================


def build_figure(cfg, data, info, base, region, extent, details):
    view, style = cfg.get("view", {}), cfg.get("style", {})
    crs = view["crs"]
    fig, ax = fs.fig_single_map(details, below_clean_in=0.55)

    fs.draw_base(ax, base)
    cmap, norm, symmetric = build_color(style, data, cfg["raster"]["path"], info["scale"])
    x0, x1, y0, y1 = extent
    ax.imshow(data, extent=(x0, x1, y0, y1), cmap=cmap, norm=norm, interpolation="nearest",
              origin="upper", zorder=2)

    base["extent"] = extent  # draw_top sets the frame to base["extent"]
    veil = view.get("veil", False) and region is not None
    if veil:
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        fs.veil_outside(ax, region, crs, alpha=0.9)
    rcfg = cfg.get("region", {})
    region_color = rcfg.get("color_veil", REGION_GREY_DARK) if veil else rcfg.get("color", REGION_GREY)
    fs.draw_top(ax, base, region, region_color=region_color)
    fs.unit_borders(ax, base)

    for lay in cfg.get("layers", []):
        g = read_layer(lay, crs, lonlat_box(extent, crs))
        kw = dict(color=lay.get("color", fs.INK_MUTED), zorder=lay.get("zorder", 2.55))
        kinds = g.geom_type.str
        if kinds.contains("Point").any():
            g.plot(ax=ax, markersize=lay.get("markersize", 3), marker=lay.get("marker", "o"), **kw)
        elif kinds.contains("Polygon").any():  # polygons as outlines
            g.boundary.plot(ax=ax, linewidth=lay.get("linewidth", 0.4), **kw)
        else:
            g.plot(ax=ax, linewidth=lay.get("linewidth", 0.4), **kw)

    for p in cfg.get("places", []):
        px, py = shape(transform_geom("EPSG:4326", crs, {"type": "Point", "coordinates": (p["lon"], p["lat"])})).coords[0]
        ax.plot(px, py, marker="o", ms=1.6, color=fs.INK, mec="white", mew=0.2, ls="none", zorder=10)
        ax.annotate(p["text"], (px, py), xytext=tuple(p.get("offset", [2.5, 1.5])),
                    textcoords="offset points", fontsize=fs.INFO_PT, color=fs.INK,
                    ha=p.get("ha", "left"), va="bottom", path_effects=fs.halo(1.2), zorder=10)

    # colour bar under the panel; extend arrows where data exceed the limits
    values = data.compressed()
    extend = "neither"
    if values.size:
        lo, hi = values.min() < norm.vmin, values.max() > norm.vmax
        extend = "both" if lo and hi else "min" if lo else "max" if hi else "neither"
    if symmetric:
        extend = "both"
    cb = fs.colorbar(ax, cmap, norm, title=cfg.get("colorbar", {}).get("title"), extend=extend,
                     formatter=fs.SIGNED if symmetric else fs.PLAIN)
    cb.ax.xaxis.set_major_locator(plt.MaxNLocator(5 if not symmetric else 4, symmetric=symmetric,
                                                  steps=[1, 2, 2.5, 5, 10]))

    ax.set_xlabel("")  # geopandas names the CRS axes; the graticule labels say it all
    ax.set_ylabel("")
    fs.frame_ticks(ax, crs, step=view.get("graticule_step", 5))
    key = [("Study region", region_color, 0.7)] if region is not None else []
    key.append(("Country", fs.HOME_LINE, fs.BORDER_PT))
    fs.boundary_key(ax, key)
    fs.panel_title(ax, cfg.get("figure", {}).get("letter", ""), cfg.get("figure", {}).get("title", ""))

    if details:
        d = cfg.get("details", {})
        lines = [f"Source: {d['source']}" if d.get("source") else None,
                 f"Statistic: {d['statistic']}" if d.get("statistic") else None,
                 f"Period: {d['period']}" if d.get("period") else None]
        when = f", {info['time']:%Y-%m-%d}" if info["time"] else ""
        lines.append(f"Grid: {abs(info['src_res'][0]):.4g}° source, shown on "
                     f"{info['display_km']:.1f} km cells{when}; n = {info['n_source']:,} source cells")
        lines.append(f"File: {Path(cfg['raster']['path']).name}")
        fs.info(ax, "\n".join(x for x in lines if x), x=0.0, offset_pt=-30)
    return fig


def main():
    parser = argparse.ArgumentParser(description="Render one raster map in the house style.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--svg", action="store_true", help="also export SVG")
    args = parser.parse_args()

    cfg = load_config(args.config)
    use_style(cfg.get("page", {}))
    view, bcfg = cfg.get("view", {}), cfg["basemap"]
    crs = view["crs"]

    region = None
    if cfg.get("region", {}).get("path"):
        region = read_layer(cfg["region"], crs).union_all()
    extent = frame_extent(view, crs, region)
    clip = lonlat_box(extent, crs, margin=5.0)

    home = read_layer({"path": bcfg["file_units"], "layer": bcfg.get("units_layer"),
                       "where": f"adm0_a3 == '{bcfg['home_iso3']}'"}, crs)
    base = fs.load_base(home, Path(bcfg["file_countries"]), Path(bcfg["file_rivers"]),
                        Path(bcfg["file_lakes"]), Path(bcfg["file_land"]), crs=crs,
                        home_iso3=bcfg["home_iso3"], clip=clip)

    data, info = read_projected(cfg["raster"], crs, extent, view.get("pixels", 900))

    out = cfg.get("output", {})
    out_dir = Path(out.get("dir", "outputs"))
    if not out_dir.is_absolute():
        out_dir = cfg["_config_path"].parent / out_dir
    name = out.get("name") or Path(cfg["raster"]["path"]).stem
    for details in (True, False):
        fig = build_figure(cfg, data, info, base, region, extent, details)
        print(*fs.save(fig, fs.clean_name(out_dir / name, details), svg=args.svg), sep="\n")
        plt.close(fig)
    shutil.copyfile(cfg["_config_path"], out_dir / f"{name}.config.toml")

    v = data.compressed()
    when = f" time={info['time']:%Y-%m-%d}" if info["time"] else ""
    print(f"raster band={info['band']}{when} scale={info['scale']} display={info['display_km']:.1f} km")
    if v.size:
        print(f"values min={v.min():.4g} p50={np.median(v):.4g} max={v.max():.4g} n={v.size:,}")


if __name__ == "__main__":
    main()
