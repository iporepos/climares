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
import csv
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
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib import font_manager
from rasterio.warp import transform_bounds, transform_geom
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import box, mapping, shape

import figstyle as fs

# Scale codes in warehouse file names: stored value x factor = physical value
SCALE_TOKENS = {"010": 0.1, "01C": 0.01, "001": 1.0}
# Study region outline: neutral grey (author's choice for climares, replacing the
# spec's green), darker than the country line; darker still over the veil
REGION_GREY = "#4d4d4d"
REGION_GREY_DARK = "#1f1f1f"
REGION_LW = 0.7  # pt, as in figstyle.draw_top
# World maps: room outside the outline for tick labels (inches: left, bottom)
GLOBE_ROOM_IN = (0.26, 0.13)
# Veil over the map outside the region (on by default): opacity 0-1 (spec: 0.9)
VEIL_ALPHA = 0.75
# White backing behind the boundary key, only when data lie under it (no frame line)
KEY_BACKING_ALPHA = 0.85
# Colour bar under each map, fixed in inches: figstyle's fractions of an 80 mm map
# (top 9.2 % - 3.5 % below the frame, 3.5 % thick)
BAR_THICK_IN = 0.035 * 80 / 25.4
BAR_GAP_IN = (0.092 - 0.035) * 80 / 25.4
# White buffer each side of the region line (pt), so it reads over any data colour
REGION_BUFFER_PT = 0.6
# Details text: 1 mm more space under the colour bar than the spec's -30 pt, and the
# band under the map 1 mm taller to hold it
DETAILS_GAP_MM = 1.0
DETAILS_OFFSET_PT = -30 - DETAILS_GAP_MM * fs.PT_MM
BELOW_DETAILS_IN = 0.95 + DETAILS_GAP_MM * fs.MM
# White buffer (halo width, pt) around the region-mean tick label, so it reads over
# the regular tick labels next to it
MEAN_LABEL_BUFFER = 2.5

# Metric-compatible stand-ins when Arial is not installed
ARIAL_FALLBACKS = ["Liberation Sans", "Arimo", "Nimbus Sans"]


# CONFIG AND STYLE
# =======================================================================


def apply_overrides(cfg, sets):
    """
    Command-line overrides --set table.key=VALUE (VALUE in TOML syntax: "2024-03", 0.9,
    [0, 1], true; a bare word is taken as a string). Used by batch tools to vary one
    setting (e.g. product.period) without copying configs.
    """
    for item in sets or []:
        key, _, raw = item.partition("=")
        try:
            value = tomllib.loads(f"v = {raw}")["v"]
        except tomllib.TOMLDecodeError:
            value = raw
        node = cfg
        *parents, leaf = key.strip().split(".")
        for name in parents:
            node = node.setdefault(name, {})
        node[leaf] = value
    return cfg


def save_config_copy(cfg, dest):
    """Copy the config next to an output; command-line overrides are appended as comments."""
    shutil.copyfile(cfg["_config_path"], dest)
    if cfg.get("_overrides"):
        with open(dest, "a", encoding="utf-8") as f:
            f.write("\n# Command-line overrides applied to this output (--set):\n")
            f.writelines(f"#   {item}\n" for item in cfg["_overrides"])


def add_common_args(parser):
    """Options shared by the figure scripts."""
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--svg", action="store_true", help="also export SVG")
    parser.add_argument("--lang", help="figure language (i18n.toml): en (default), pt")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help='override a config value, e.g. product.period="2024-03" (repeatable)')


def load_config(path, sets=None):
    """Load the TOML config, apply --set overrides, and expand ``{warehouse}`` in every string."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    apply_overrides(cfg, sets)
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
    cfg["_overrides"] = list(sets or [])
    return cfg


# LANGUAGE (fixed texts in i18n.toml; config values as {en = "...", pt = "..."})
# =======================================================================

I18N_FILE = Path(__file__).resolve().parent / "i18n.toml"
LANG = "en"
I18N = {}


def set_lang(lang):
    """Load the dictionary, pick the language, and make the number formatters use its
    decimal separator (decimal comma in Portuguese)."""
    global LANG, I18N
    with open(I18N_FILE, "rb") as f:
        I18N = tomllib.load(f)
    if lang not in I18N:
        raise ValueError(f"Language {lang!r} not in {I18N_FILE.name} (has {sorted(I18N)})")
    LANG = lang
    import matplotlib.ticker as mticker
    fs.PLAIN = mticker.FuncFormatter(lambda v, _: dec(f"{v:g}"))
    fs.SIGNED = mticker.FuncFormatter(lambda v, _: "0" if v == 0 else dec(f"{v:+g}".replace("-", "\u2212")))


def t(key, **fields):
    """A fixed text in the current language (English if missing), with {fields} filled."""
    text = I18N.get(LANG, {}).get(key, I18N.get("en", {}).get(key, key))
    return text.format(**fields) if fields and isinstance(text, str) else text


def tr(value):
    """A config value in the current language: a {en = ..., pt = ...} table or a plain string."""
    if isinstance(value, dict):
        return value.get(LANG) or value.get("en") or next(iter(value.values()), "")
    return value if value is not None else ""


def dec(text):
    """Numbers in text with the language's decimal separator."""
    sep = t("decimal")
    return text.replace(".", sep) if sep != "." else text


def lang_suffix():
    """File-name suffix of the language: "" for English, "_pt" for Portuguese."""
    return "" if LANG == "en" else f"_{LANG}"


def graticule_fmt(v, kind):
    """10°S, 50°O: hemisphere letters of the current language."""
    if v == 0:
        hemi = ""
    elif kind == "lat":
        hemi = t("south") if v < 0 else t("north")
    else:
        hemi = t("west") if v < 0 else t("east")
    return f"{dec(f'{abs(v):g}')}°{hemi}"


def get_lang(args, cfg):
    """Language from --lang, else [figure] lang, else English."""
    return getattr(args, "lang", None) or cfg.get("figure", {}).get("lang", "en")


def use_style(page, lang="en"):
    """House style; Arial replaced by a metric-compatible font if missing; language."""
    set_lang(lang)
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


def resolve_scale(raster_cfg, path, band_tags=None):
    """
    Scale factor: a number, or "auto": the file-name code (_010_, _01C_, _001_), else
    the band tag SCALE_FACTOR (stored = physical x factor, e.g. CHIRPS SPI x 1000),
    else 1.
    """
    scale = raster_cfg.get("scale", "auto")
    if scale != "auto":
        return float(scale)
    for token in re.split(r"[_.]", Path(path).name):
        if token in SCALE_TOKENS:
            return SCALE_TOKENS[token]
    factor = (band_tags or {}).get("SCALE_FACTOR")
    if factor:
        return 1.0 / float(factor)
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


def read_source(raster_cfg, crs, extent, aggregate=1, max_cells=4_000_000, categorical=False):
    """
    Source cells under the frame, unchanged: no resampling. Returns the masked value
    array (rows x cols, physical units), the corner coordinates of every cell in the
    map CRS (X, Y with shape rows+1 x cols+1, for pcolormesh), and info.

    aggregate: k > 1 takes the mean of k x k source cells (cells with no valid value
    ignored), an explicit, reported choice. Without it, a window over max_cells stops
    with the factor that would fit.

    categorical: class codes, never averaged. aggregate = k reads the mode of k x k cells
    (GDAL mode resampling of a decimated read, which uses the file's overviews when it
    has them: fast on large class maps); values keep their codes (scale 1).
    """
    from pyproj import Transformer

    path = raster_cfg["path"]
    variable = raster_cfg.get("variable", "")
    source = f'NETCDF:"{path}":{variable}' if variable else path
    x0, x1, y0, y1 = extent
    k = int(aggregate)

    with rasterio.open(source) as src:
        band, when = int(raster_cfg.get("band", 1)), None
        if raster_cfg.get("time"):
            band, when = netcdf_band_for_time(src, raster_cfg["time"])
        src_crs = src.crs or "EPSG:4326"  # ERA5 NetCDF carries no CRS: lon/lat

        # whole source cells covering the frame
        l, b, r, t = transform_bounds(crs, src_crs, x0, y0, x1, y1, densify_pts=64)
        sb = src.bounds
        l, b, r, t = max(l, sb.left), max(b, sb.bottom), min(r, sb.right), min(t, sb.top)
        if l >= r or b >= t:
            raise ValueError("The frame does not overlap the raster.")
        win = window_from_bounds(l, b, r, t, transform=src.transform)
        win = win.round_offsets(op="floor").round_lengths(op="ceil")
        cells = win.width * win.height
        if k == 1 and cells > max_cells:
            need = int(np.ceil(np.sqrt(cells / max_cells)))
            raise ValueError(f"{cells:,} source cells under the frame (limit {max_cells:,}). "
                             f"Set [view] aggregate = {need} (or more) to draw {need}x{need} "
                             f"block means, or raise max_cells.")
        if categorical and k > 1:  # mode of k x k cells, through the overviews
            out_h, out_w = max(1, int(win.height) // k), max(1, int(win.width) // k)
            arr = src.read(band, window=win, out_shape=(out_h, out_w), masked=True,
                           resampling=rasterio.enums.Resampling.mode).astype("float64")
            transform = src.window_transform(win) * rasterio.Affine.scale(win.width / out_w, win.height / out_h)
        else:
            arr = src.read(band, window=win, masked=True).astype("float64")
            transform = src.window_transform(win)
        arr = np.ma.masked_invalid(arr).filled(np.nan)
        if not categorical:
            arr = arr * src.scales[band - 1] + src.offsets[band - 1]
        res = src.res
        band_tags = src.tags(band)

    if k > 1 and not categorical:  # block mean on the source grid; trailing partial blocks dropped
        h, w = (arr.shape[0] // k) * k, (arr.shape[1] // k) * k
        blocks = arr[:h, :w].reshape(h // k, k, w // k, k)
        with np.errstate(invalid="ignore"):
            arr = np.nanmean(blocks, axis=(1, 3))
        transform = transform * rasterio.Affine.scale(k, k)

    scale = 1.0 if categorical else resolve_scale(raster_cfg, path, band_tags)
    data = np.ma.masked_invalid(arr * scale)

    # cell corners: source coordinates -> map CRS
    rows, cols = data.shape
    cc, rr = np.meshgrid(np.arange(cols + 1), np.arange(rows + 1))
    xs, ys = rasterio.transform.xy(transform, rr, cc, offset="ul")
    xs, ys = np.asarray(xs).reshape(rr.shape), np.asarray(ys).reshape(rr.shape)
    if rasterio.crs.CRS.from_user_input(src_crs).is_geographic:
        # grids reaching past the antimeridian (e.g. to 180.04°E) would wrap to -180°
        # once projected, and draw slivers across the whole map: clamp to the globe
        xs, ys = np.clip(xs, -180, 180), np.clip(ys, -90, 90)
    X, Y = Transformer.from_crs(src_crs, crs, always_xy=True).transform(xs, ys)

    info = {"band": band, "time": when, "scale": scale, "src_res": res, "aggregate": k,
            "agg_method": "mode" if categorical else "mean",
            "n_source": int(data.count()), "X": X, "Y": Y}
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
        # author's rule for anomalies: blue = positive, red = negative, whatever the product
        "anomaly": fs.diverging(False),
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
    if style.get("cmap_range"):  # keep only [start, end] of the colour map (0-1 each side)
        a, b = (float(x) for x in style["cmap_range"])
        cmap = mcolors.LinearSegmentedColormap.from_list(
            f"{cmap.name}_{a:g}_{b:g}", cmap(np.linspace(a, b, 256)))
    if style.get("reverse", False):
        cmap = cmap.reversed()
    cmap = cmap.with_extremes(bad=(0, 0, 0, 0))
    if norm is None or "vmin" in style or "vmax" in style:
        if symmetric and vmin < 0 < vmax and not np.isclose(-vmin, vmax):
            norm = mcolors.TwoSlopeNorm(vcenter=0.0, vmin=vmin, vmax=vmax)  # grey stays at 0
        elif style.get("log", False):  # skewed counts (e.g. population); cells at 0 are left undrawn
            norm = mcolors.LogNorm(vmin=vmin, vmax=vmax)
        else:
            norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
    return cmap, norm, symmetric


# CATEGORICAL (class maps)
# =======================================================================

LEGEND_GAP_IN = 0.08  # map bottom (or graticule labels) to the legend's top
LEGEND_KW = dict(frameon=False, labelcolor=fs.INK, fontsize=fs.FONT_PT, title_fontsize=fs.FONT_PT,
                 handlelength=1.0, handleheight=0.9, handletextpad=0.4, columnspacing=1.0,
                 labelspacing=0.35, borderaxespad=0, borderpad=0)


def is_categorical(style):
    return (style or {}).get("kind", "continuous") == "categorical"


def load_classes(style, base_dir):
    """
    Classes of a categorical style, in table order: {code: (colour, label)}.
    style["classes"]: table (CSV, '#' lines skipped; relative to the config), code,
    color and label columns (label may be { en = "label", pt = "label_pt" }), and
    `exclude` (codes left undrawn, e.g. [27]).
    """
    spec = style["classes"]
    path = Path(spec["table"])
    path = path if path.is_absolute() else base_dir / path
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(line for line in f if not line.lstrip().startswith("#")))
    code_col, color_col = spec.get("code", "code"), spec.get("color", "color")
    label_col = tr(spec.get("label", "label"))
    exclude = {int(c) for c in spec.get("exclude", [])}
    return {int(r[code_col]): (r[color_col], r[label_col]) for r in rows if int(r[code_col]) not in exclude}


def class_index(data, classes):
    """
    Codes -> 0..n-1 positions in `classes` (masked elsewhere), the matching colour map
    and norm, and the codes present. Codes missing from the table are masked and reported.
    """
    codes = list(classes)
    values = np.ma.filled(data, -1).astype(np.int64)
    top = int(max(values.max(initial=0), max(codes))) + 1
    lut = np.full(top + 1, -1, dtype=np.int64)
    lut[codes] = np.arange(len(codes))
    idx = lut[np.clip(values, -1, top)]
    valid = ~np.ma.getmaskarray(data)
    unknown = sorted(set(np.unique(values[valid & (idx < 0)]).tolist()))
    if unknown:
        print(f"warning: codes {unknown} are not in the class table (or excluded): not drawn")
    present = [codes[i] for i in np.unique(idx[valid & (idx >= 0)])]
    cmap = mcolors.ListedColormap([classes[c][0] for c in codes]).with_extremes(bad=(0, 0, 0, 0))
    norm = mcolors.BoundaryNorm(np.arange(len(codes) + 1) - 0.5, len(codes))
    return np.ma.masked_less(idx, 0), cmap, norm, present


def class_handles(classes, present):
    """Legend swatches (filled squares; a hairline edge only for near-white classes)."""
    handles, labels = [], []
    for code in classes:
        if code not in present:
            continue
        color, label = classes[code]
        light = np.mean(mcolors.to_rgb(color)) > 0.92
        handles.append(plt.Rectangle((0, 0), 1, 1, facecolor=color, linewidth=0.25 if light else 0,
                                     edgecolor=fs.INK_MUTED if light else "none"))
        labels.append(label)
    return handles, labels


def legend_ncol(labels, width_in):
    """Columns that fit `width_in`: widest label + swatch + gaps per column."""
    em = fs.FONT_PT
    col_pt = (max(text_width_pt(lab, em) for lab in labels)
              + (LEGEND_KW["handlelength"] + LEGEND_KW["handletextpad"] + LEGEND_KW["columnspacing"]) * em)
    return max(1, min(len(labels), int((width_in * 72 + LEGEND_KW["columnspacing"] * em) // col_pt)))


def legend_height_in(handles, labels, title, width_in, ncol):
    """Height of the class legend as drawn (measured on a scratch figure)."""
    fig = plt.figure(figsize=(width_in, 8))
    lg = fig.legend(handles, labels, title=title, ncol=ncol, loc="upper center", **LEGEND_KW)
    fig.canvas.draw()
    h = lg.get_window_extent().height / fig.dpi
    plt.close(fig)
    return h


def wrap_label(label, max_pt):
    """Break a label between words so no line is wider than max_pt."""
    lines, line = [], ""
    for word in label.split():
        trial = f"{line} {word}".strip()
        if line and text_width_pt(trial, fs.FONT_PT) > max_pt:
            lines.append(line)
            line = word
        else:
            line = trial
    return "\n".join(lines + [line])


def class_legend_plan(classes, present, title, width_in, ncol=None, min_ncol=2):
    """
    Handles, labels, columns and height (in) of a class legend `width_in` wide. With
    automatic columns, long labels are wrapped onto two lines when that is what it takes
    to get `min_ncol` columns (e.g. a long class list under a single-column map).
    """
    handles, labels = class_handles(classes, present)
    if not ncol:
        ncol = legend_ncol(labels, width_in)
        want = min(int(min_ncol), len(labels))
        if ncol < want:
            em = fs.FONT_PT
            extra = (LEGEND_KW["handlelength"] + LEGEND_KW["handletextpad"] + LEGEND_KW["columnspacing"]) * em
            max_pt = (width_in * 72 + LEGEND_KW["columnspacing"] * em) / want - extra
            labels = [wrap_label(lab, max_pt) for lab in labels]
            ncol = want
    ncol = int(ncol)
    return {"handles": handles, "labels": labels, "title": title, "ncol": ncol,
            "height_in": legend_height_in(handles, labels, title, width_in, ncol)}


def draw_class_legend(fig, plan, axes, extra_in=0.0):
    """The class legend under the maps (one or several in a row): centred, no frame."""
    fh = fig.get_figheight()
    left = min(a.get_position().x0 for a in axes)
    right = max(a.get_position().x1 for a in axes)
    bottom = min(a.get_position().y0 for a in axes)
    lg = fig.legend(plan["handles"], plan["labels"], title=plan["title"], ncol=plan["ncol"],
                    loc="upper center", bbox_to_anchor=((left + right) / 2, bottom - (LEGEND_GAP_IN + extra_in) / fh),
                    **LEGEND_KW)
    lg.get_title().set_color(fs.INK)
    return lg


def legend_band_in(plan, details, room_bottom=0.0):
    """Below-map band for a class legend: gap + legend, then the details (details version)."""
    band = LEGEND_GAP_IN + room_bottom + plan["height_in"] + 0.08
    return band + (0.62 if details else 0.0)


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
    Frame (x0, x1, y0, y1) in the map CRS around the region or the bbox, with `pad`
    margin (spec: regional maps on the region's bounding box, 4 %). shape = "square"
    (default) centres a square on it; "bbox" keeps its own rectangle (e.g. global maps).
    """
    if view.get("frame", "region") == "region" and region is not None:
        x0, y0, x1, y1 = region.bounds
    else:
        lon0, lat0, lon1, lat1 = view["bbox"]
        x0, y0, x1, y1 = shape(transform_geom("EPSG:4326", crs, mapping(
            box(lon0, lat0, lon1, lat1).segmentize(0.5)))).bounds
    pad = 1 + view.get("pad", 0.04)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if view.get("shape", "square") == "bbox":
        hx, hy = pad * (x1 - x0) / 2, pad * (y1 - y0) / 2
        return cx - hx, cx + hx, cy - hy, cy + hy
    half = pad * max(x1 - x0, y1 - y0) / 2
    return cx - half, cx + half, cy - half, cy + half


def globe_outline(crs, lat0=-90.0, lat1=90.0, n=721):
    """The projection's outline (±180° meridians between lat0 and lat1, closed by those
    parallels), densified so curves stay smooth, as a polygon in the map CRS."""
    from shapely.geometry import Polygon
    from pyproj import Transformer
    lon = np.linspace(-180, 180, n)
    lat = np.linspace(lat0, lat1, n // 2)
    ring = ([(-180, v) for v in lat] + [(u, lat1) for u in lon] +
            [(180, v) for v in lat[::-1]] + [(u, lat0) for u in lon[::-1]])
    x, y = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(*zip(*ring))
    return Polygon(zip(x, y)).buffer(0)


def globe_frame(ax, crs, view):
    """
    Bound a world map by the projection's outline: clip everything to it, fill the
    ocean inside it (page white outside), draw it as the frame (0.5 pt grey), and mark
    meridians and parallels with inward ticks where they meet it (no grid lines).
    Meridians are marked on the bottom edge, parallels on the left and right edges;
    ticks inward, labels outside the outline (the whole world is the subject). Steps:
    [view] graticule_steps = [lon, lat] (default [60, 30]).
    """
    import matplotlib.patches as mpatches
    from matplotlib.path import Path as MPath
    from pyproj import Transformer
    lat0, lat1 = view.get("bbox", [-180, -90, 180, 90])[1::2]
    outline = globe_outline(crs, lat0, lat1)
    ring = np.asarray(outline.exterior.coords)
    patch = mpatches.PathPatch(MPath(ring), transform=ax.transData, facecolor="none", edgecolor="none")
    ax.add_patch(patch)
    for artist in ax.collections + ax.patches + ax.lines + ax.images:
        if artist is not patch:
            artist.set_clip_path(patch)
    ax.set_facecolor("white")  # outside the globe: page
    ax.add_patch(mpatches.PathPatch(MPath(ring), facecolor=fs.OCEAN, edgecolor="none", zorder=0.1,
                                    clip_path=patch))
    ax.add_patch(mpatches.PathPatch(MPath(ring), facecolor="none", edgecolor=fs.INK_MUTED,
                                    linewidth=0.5, zorder=9, clip_on=False))
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])

    fwd = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    lon_step, lat_step = view.get("graticule_steps", [60, 30])
    length = fs.TICK_MM * fs.PT_MM
    to_axes = ax.transLimits.transform
    kw = dict(xycoords="axes fraction", textcoords="offset points", fontsize=fs.GRATICULE_PT,
              color=fs.INK_MUTED, zorder=9, annotation_clip=False)
    tick = dict(arrowstyle="-", color=fs.INK_MUTED, lw=0.5, shrinkA=0, shrinkB=0)
    # whole world shown: ticks point into the outline (as on other maps), labels sit
    # outside it so they never cover data
    # meridians: ticks up from the bottom (south) edge, labels below it
    for lon in np.arange(-180 + lon_step, 180, lon_step):
        x, y = to_axes(fwd.transform(lon, lat0))
        ax.annotate("", (x, y), xytext=(0, length), arrowprops=tick, **kw)
        ax.annotate(graticule_fmt(lon, "lon"), (x, y), xytext=(0, -1.5), ha="center", va="top", **kw)
    # parallels: ticks into the left and right edges, labels left of the left edge
    for lat in np.arange(lat0 + lat_step, lat1, lat_step):
        for side, sign in ((-180, 1), (180, -1)):
            x, y = to_axes(fwd.transform(side, lat))
            ax.annotate("", (x, y), xytext=(sign * length, 0), arrowprops=tick, **kw)
            if side == -180:
                ax.annotate(graticule_fmt(lat, "lat"), (x, y), xytext=(-1.5, 0), ha="right",
                            va="center", **kw)


def frame_geom(view, crs, extent):
    """The area shown, as a polygon in the map CRS: the globe outline or the frame box."""
    if view.get("outline") == "globe":
        lat0, lat1 = view.get("bbox", [-180, -90, 180, 90])[1::2]
        return globe_outline(crs, lat0, lat1)
    x0, x1, y0, y1 = extent
    return box(x0, y0, x1, y1)


def bar_unit(label):
    """Colour-bar labels abbreviate per-month units: "mm/month" -> "mm/mo"."""
    return label.replace("/month", "/mo") if isinstance(label, str) else label


def tr_en(value):
    """English form of a config text (details are in English)."""
    if isinstance(value, dict):
        return value.get("en") or next(iter(value.values()), "")
    return value or ""


def outside_room(view):
    """Room (inches: left, bottom) outside the map for labels: world maps only."""
    return GLOBE_ROOM_IN if view.get("outline") == "globe" else (0.0, 0.0)


def frame_ratio(extent):
    """Height / width of the frame (1 for square maps)."""
    x0, x1, y0, y1 = extent
    return (y1 - y0) / (x1 - x0)


def fig_maps(n, details, ratio, below_details_in, below_clean_in, kind="double",
             title_in=0.2, margin_in=0.1, gap_in=None, room=(0.0, 0.0)):
    """
    n maps side by side, each `ratio` times as tall as wide (spec layouts A1/B1 with
    non-square maps). kind "single": one map over the single-column width; "double":
    n maps over the double-column width (n = 2: single-column-wide maps as in A1).
    """
    if kind == "single":
        width = fs.WIDTH_SINGLE_MM * fs.MM
        w = width - 2 * (margin_in / 2)
        xs = [margin_in / 2]
    else:
        width = fs.WIDTH_DOUBLE_MM * fs.MM
        if n == 2:  # A1: maps of the single-column width, the gap takes the rest
            w = fs.WIDTH_SINGLE_MM * fs.MM
            if 2 * w + 0.3 > width:
                w = (width - 0.3) / 2
            gap = width - 2 * w - 2 * margin_in
        else:
            gap = 0.12 if gap_in is None else gap_in
            w = (width - 2 * margin_in - (n - 1) * gap) / n
        xs = [margin_in + k * (w + gap) for k in range(n)]
    # room outside each map for labels (world maps: left, bottom); taken from the map width
    left, bottom = room
    w -= left
    xs = [x + left for x in xs]
    h = w * ratio
    below = (below_details_in if details else below_clean_in) + bottom
    height = title_in + h + below
    fig = plt.figure(figsize=(width, height))
    axes = [fig.add_axes([x / width, below / height, w / width, h / height]) for x in xs]
    return fig, axes


def fig_stacked(n, details, ratio, below_details_in, below_clean_in, title_in=0.2, margin_in=0.05,
                room=(0.0, 0.0)):
    """
    n maps stacked in one column (single-column width, e.g. for social media): each
    panel = title band + map (`ratio` tall) + its band below (colour bar, details), so
    every panel crops on its own. Returns fig and axes, top to bottom.
    """
    width = fs.WIDTH_SINGLE_MM * fs.MM
    left, bottom = room
    w = width - 2 * margin_in - left
    h = w * ratio
    below = (below_details_in if details else below_clean_in) + bottom
    block = title_in + h + below
    height = n * block
    fig = plt.figure(figsize=(width, height))
    axes = []
    for k in range(n):
        y = height - k * block - title_in - h
        axes.append(fig.add_axes([(margin_in + left) / width, y / height, w / width, h / height]))
    return fig, axes


def lonlat_box(extent, crs, margin=2.0):
    """Lon/lat box around the frame, for reading and clipping vectors."""
    x0, x1, y0, y1 = extent
    l, b, r, t = transform_bounds(crs, "EPSG:4326", x0, y0, x1, y1, densify_pts=64)
    return (max(l - margin, -180), max(b - margin, -90), min(r + margin, 180), min(t + margin, 90))


# REGION STATISTICS
# =======================================================================


def area_mean(data, X, Y, geom):
    """
    Area-weighted mean of the source cells whose centre lies in geom. Cell areas are
    the projected quadrilateral areas (exact in an equal-area CRS). Returns mean,
    n (valid cells), coverage (valid area / area of all cells inside).
    """
    import shapely

    # corners of each cell: (r, c), (r, c+1), (r+1, c+1), (r+1, c)
    xa, xb, xc, xd = X[:-1, :-1], X[:-1, 1:], X[1:, 1:], X[1:, :-1]
    ya, yb, yc, yd = Y[:-1, :-1], Y[:-1, 1:], Y[1:, 1:], Y[1:, :-1]
    area = 0.5 * np.abs((xa * yb - xb * ya) + (xb * yc - xc * yb) + (xc * yd - xd * yc) + (xd * ya - xa * yd))
    cx, cy = (xa + xb + xc + xd) / 4, (ya + yb + yc + yd) / 4
    inside = shapely.contains_xy(geom, cx, cy)
    valid = inside & ~np.ma.getmaskarray(data)
    if not valid.any():
        return None
    w = area[valid]
    return {"mean": float(np.sum(w * data.data[valid]) / np.sum(w)),
            "n": int(valid.sum()), "coverage": float(w.sum() / area[inside].sum())}


def mean_label_text(value, tick_labels, signed):
    """
    Mean as a tick label: 1 decimal, or the fewest more decimals that make it differ
    from every regular tick label (0.64, not 0.6, next to a 0.6 tick). True minus.
    """
    for nd in range(1, 5):
        if signed:
            text = f"{0:.{nd}f}" if round(value, nd) == 0 else f"{value:+.{nd}f}"
        else:
            text = f"{value:.{nd}f}"
        text = dec(text.replace("-", "\u2212"))
        if text not in tick_labels and text.rstrip("0").rstrip(t("decimal")) not in tick_labels:
            return text
    return text


def text_width_pt(text, size):
    """Printed width (pt) of a label in the current font."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    prop = FontProperties(family=plt.rcParams["font.family"])
    return TextPath((0, 0), text, size=size, prop=prop).get_extents().width


def place_colorbar(cb, ax, extra_in=0.0):
    """
    Fix the colour bar's gap and thickness in inches (those of an 80 mm map in figstyle),
    so narrow panels get the same bar as wide ones; width stays 70 % of the panel.
    """
    fig = ax.figure
    fw, fh = fig.get_figwidth(), fig.get_figheight()
    p = ax.get_position()
    cax = cb.ax
    cax.set_axes_locator(None)
    cax.set_position([p.x0 + 0.15 * p.width, p.y0 - (BAR_GAP_IN + extra_in + BAR_THICK_IN) / fh,
                      0.7 * p.width, BAR_THICK_IN / fh])


def data_under_key(ax, legend, data, info):
    """True if any valid source cell centre lies under the key's box."""
    fig = ax.figure
    fig.canvas.draw()  # the key's place is known after a draw
    box = legend.get_window_extent().transformed(ax.transData.inverted())
    X, Y = info["X"], info["Y"]
    cx, cy = (X[:-1, :-1] + X[1:, 1:]) / 2, (Y[:-1, :-1] + Y[1:, 1:]) / 2
    under = (cx >= box.x0) & (cx <= box.x1) & (cy >= box.y0) & (cy <= box.y1)
    return bool((under & ~np.ma.getmaskarray(data)).any())


def veil_outside(ax, region, crs, alpha, color="white"):
    """
    Semi-transparent veil over everything in the frame outside the region, so the eye
    goes to the region (figstyle.veil_outside with a free colour; set the extent first).
    Drawn above the data and below borders and the region line (zorder 2.4).
    """
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    outside = box(x0, y0, x1, y1).difference(region)
    gpd.GeoSeries([outside], crs=crs).plot(ax=ax, color=color, alpha=alpha, edgecolor="none",
                                           zorder=2.4)


def inner_marker(cb, value, color):
    """
    Downward triangle inside the colour bar at value, as tall as the bar is thick
    (author's choice; replaces the spec's marker on the bar's top edge).
    """
    cax = cb.ax
    fig = cax.figure
    thick_pt = cax.get_position().height * fig.get_figheight() * 72  # bar thickness (pt)
    # a 'v' marker spans exactly markersize points top to bottom; centred in the bar; no edge
    cax.plot([value], [0.5], marker="v", ms=thick_pt, color=color, mec="none", mew=0,
             transform=cax.get_xaxis_transform(), clip_on=False, zorder=5)


# FIGURE
# =======================================================================


def load_map_context(cfg):
    """Projection, study region, square frame and basemap layers from the config."""
    view, bcfg = cfg.get("view", {}), cfg["basemap"]
    crs = view["crs"]
    region = None
    if cfg.get("region", {}).get("path"):
        region = read_layer(cfg["region"], crs).union_all()
    extent = frame_extent(view, crs, region)
    clip = lonlat_box(extent, crs, margin=5.0)
    if bcfg.get("home_iso3"):
        home = read_layer({"path": bcfg["file_units"], "layer": bcfg.get("units_layer"),
                           "where": f"adm0_a3 == '{bcfg['home_iso3']}'"}, crs)
        base = fs.load_base(home, Path(bcfg["file_countries"]), Path(bcfg["file_rivers"]),
                            Path(bcfg["file_lakes"]), Path(bcfg["file_land"]), crs=crs,
                            home_iso3=bcfg["home_iso3"], clip=clip)
    else:  # no home country (e.g. world maps): neighbours, water and coast only
        none = gpd.GeoSeries([], crs=crs)
        coast = (gpd.GeoSeries([fs.read_vector(Path(bcfg["file_land"]), crs, clip=clip).union_all()], crs=crs)
                 if bcfg.get("land", True) else none)
        base = {"crs": crs, "countries": fs.read_vector(Path(bcfg["file_countries"]), crs),
                "coast": coast, "home": none, "units": gpd.GeoDataFrame(geometry=none),
                "rivers": fs.read_vector(Path(bcfg["file_rivers"]), crs),
                "lakes": fs.read_vector(Path(bcfg["file_lakes"]), crs), "extent": extent}
    if not bcfg.get("land", True):  # land polygons (coast line) hidden
        base["coast"] = gpd.GeoSeries([], crs=crs)
    # lighter basemap for wide maps: layers off, geometry simplified (map units)
    for layer in ("rivers", "lakes"):
        if not bcfg.get(layer, True):
            base[layer] = base[layer].iloc[0:0]
    tol = bcfg.get("simplify_m", 0)
    if tol:
        for layer in ("countries", "coast", "rivers", "lakes", "units", "home"):
            g = base[layer]
            base[layer] = g.set_geometry(g.simplify(tol)) if hasattr(g, "set_geometry") else g.simplify(tol)
    return crs, region, extent, base


def details_text(d, info, path):
    """Details lines: source, statistic, period from the config, then grid and file."""
    lines = [f"Source: {d['source']}" if d.get("source") else None,
             f"Statistic: {d['statistic']}" if d.get("statistic") else None,
             f"Period: {d['period']}" if d.get("period") else None]
    when = f", {info['time']:%Y-%m-%d}" if info["time"] else ""
    k = info["aggregate"]
    agg = ""
    if k > 1:
        agg = (f", mode of {k}×{k} cells (overviews)" if info.get("agg_method") == "mode"
               else f", mean of {k}×{k} cells")
    lines.append(f"Grid: source {abs(info['src_res'][0]):.4g}°{agg}{when}; "
                 f"n = {info['n_source']:,} cells in the frame")
    lines.append(f"File: {Path(path).name}")
    return "\n".join(x for x in lines if x)


def draw_map_panel(ax, cfg, ctx, data, info, panel, details):
    """
    One map panel in the house style. ctx = (crs, region, extent, base) from
    load_map_context. panel: dict with style (colour table), path (raster, for QML
    lookup), letter, title, colorbar_title, details (dict), key (bool).
    Returns the colour bar.
    """
    crs, region, extent, base = ctx
    view = cfg.get("view", {})
    fs.draw_base(ax, base)
    categorical = is_categorical(panel.get("style"))
    if categorical:  # class codes -> class colours (legend drawn by the caller, below the maps)
        shown, cmap, norm, panel["_present"] = class_index(data, panel["classes"])
        symmetric = False
    else:
        shown = data
        cmap, norm, symmetric = build_color(panel.get("style", {}), data, panel["path"], info["scale"])
    x0, x1, y0, y1 = extent
    # each source cell drawn as its own projected quadrilateral: no resampling
    ax.pcolormesh(info["X"], info["Y"], shown, cmap=cmap, norm=norm, shading="flat",
                  edgecolors="none", antialiased=False, rasterized=True, zorder=2)

    base["extent"] = extent  # draw_top sets the frame to base["extent"]
    veil = view.get("veil", True) and region is not None
    if veil:
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        veil_outside(ax, region, crs, alpha=view.get("veil_alpha", VEIL_ALPHA),
                     color=view.get("veil_color", "white"))
    rcfg = cfg.get("region", {})
    region_color = rcfg.get("color_veil", REGION_GREY_DARK) if veil else rcfg.get("color", REGION_GREY)
    coast_w = cfg.get("basemap", {}).get("coast_width")  # pt; default figstyle 0.2 mm
    coast_c = cfg.get("basemap", {}).get("coast_color")  # default figstyle COAST_LINE
    if coast_w is not None or coast_c is not None:
        fs.draw_top(ax, dict(base, coast=base["coast"].iloc[0:0]), region, region_color=region_color)
        base["coast"].boundary.plot(ax=ax, color=coast_c or fs.COAST_LINE,
                                    linewidth=fs.BORDER_PT if coast_w is None else coast_w, zorder=2.5)
    else:
        fs.draw_top(ax, base, region, region_color=region_color)
    if region is not None:  # white buffer under the region line, above everything else
        gpd.GeoSeries([region], crs=crs).simplify(fs.SIMPLIFY_M).boundary.plot(
            ax=ax, color="white", linewidth=REGION_LW + 2 * REGION_BUFFER_PT, zorder=2.58)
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
        ax.annotate(tr(p["text"]), (px, py), xytext=tuple(p.get("offset", [2.5, 1.5])),
                    textcoords="offset points", fontsize=fs.INFO_PT, color=fs.INK,
                    ha=p.get("ha", "left"), va="bottom", path_effects=fs.halo(1.2), zorder=10)

    stats, cb = None, None
    aoi_en = tr_en(view.get("aoi_name", "")) or "frame"
    mean_name = "Region mean" if region is not None else f"Area mean ({aoi_en})"
    area_word = "the region" if region is not None else "the area"
    if not categorical:
        cb, stats = colorbar_and_mean(ax, view, panel, data, info, cmap, norm, symmetric, region,
                                      region_color, crs, extent)
    panel["_stats"] = stats
    finish_panel(ax, crs, view, panel, data, info, region, region_color, details, stats, mean_name, area_word)
    return cb


def colorbar_and_mean(ax, view, panel, data, info, cmap, norm, symmetric, region, region_color, crs, extent):
    """Colour bar under a continuous panel, with the area mean as its own tick."""
    # colour bar under the panel: every end is a sharp tip, except where the limit sits
    # at the variable's theoretical bound (lower_bound / upper_bound in the style)
    pstyle = panel.get("style", {})
    lo_b, hi_b = pstyle.get("lower_bound"), pstyle.get("upper_bound")
    lo_tip = not (lo_b is not None and norm.vmin <= lo_b)
    hi_tip = not (hi_b is not None and norm.vmax >= hi_b)
    extend = {(True, True): "both", (True, False): "min",
              (False, True): "max", (False, False): "neither"}[(lo_tip, hi_tip)]
    cb = fs.colorbar(ax, cmap, norm, title=bar_unit(panel.get("colorbar_title")), extend=extend,
                     formatter=fs.SIGNED if symmetric else fs.PLAIN)
    place_colorbar(cb, ax, outside_room(view)[1])
    style = panel.get("style", {})
    if style.get("ticks"):
        ticks = [float(t) for t in style["ticks"]]
    elif style.get("log", False):  # one tick per order of magnitude
        ticks = [10.0 ** e for e in range(int(np.ceil(np.log10(norm.vmin) - 1e-9)),
                                          int(np.floor(np.log10(norm.vmax) + 1e-9)) + 1)]
    else:
        centred = symmetric and np.isclose(-norm.vmin, norm.vmax)  # asymmetric min/max: plain ticks
        loc = plt.MaxNLocator(4 if centred else 5, symmetric=centred, steps=[1, 2, 2.5, 5, 10])
        ticks = [t for t in loc.tick_values(norm.vmin, norm.vmax) if norm.vmin <= t <= norm.vmax]

    stats = None
    if style.get("region_mean", True):
        # the study region; without one, the whole area shown (frame or globe outline)
        stats = area_mean(data, info["X"], info["Y"], region if region is not None else frame_geom(view, crs, extent))
    if stats and np.isfinite(stats["mean"]):
        m = float(np.clip(stats["mean"], norm.vmin, norm.vmax))  # marker stays on the bar
        inner_marker(cb, m, region_color)
        # the mean is a tick of its own (1 decimal, INK); regular ticks too close are dropped
        base_fmt = fs.SIGNED if symmetric else fs.PLAIN
        tick_labels = [base_fmt(t, None) for t in ticks]
        mean_text = mean_label_text(stats["mean"], tick_labels, symmetric)
        # keep regular ticks unless their label would touch the mean label on paper
        bar_pt = cb.ax.get_position().width * cb.ax.figure.get_figwidth() * 72
        size = plt.rcParams["xtick.labelsize"]
        w_mean = text_width_pt(mean_text, size)
        keep = [(t, lab) for t, lab in zip(ticks, tick_labels)
                if abs(float(norm(t)) - float(norm(m))) * bar_pt
                > (w_mean + text_width_pt(lab, size)) / 2 + MEAN_LABEL_BUFFER]
        ticks, tick_labels = [t for t, _ in keep], [lab for _, lab in keep]
        labels = tick_labels + [mean_text]
        cb.set_ticks(ticks + [m], labels=labels)
        mean_label = cb.ax.get_xticklabels()[-1]  # drawn last: on top of its neighbours
        mean_label.set_color(fs.INK)
        mean_label.set_path_effects(fs.halo(MEAN_LABEL_BUFFER))  # white buffer
    else:
        cb.set_ticks(ticks)
        cb.ax.xaxis.set_major_formatter(fs.SIGNED if symmetric else fs.PLAIN)
    if style.get("log", False):
        cb.ax.minorticks_off()
    return cb, stats


def finish_panel(ax, crs, view, panel, data, info, region, region_color, details, stats, mean_name, area_word):
    """
    Graticule, boundary key, panel title and details text. The details start under the
    colour bar, or under the class legend (panel["details_offset_pt"], set by the caller).
    """
    ax.set_xlabel("")  # geopandas names the CRS axes; the graticule labels say it all
    ax.set_ylabel("")
    if view.get("outline") == "globe":  # world map bounded by the projection's outline
        globe_frame(ax, crs, view)
    else:
        fs.frame_ticks(ax, crs, step=view.get("graticule_step", 5), fmt=graticule_fmt)
    if panel.get("key", True) and view.get("key", True):
        key = [(t("study_region"), region_color, 0.7)] if region is not None else []
        key.append((t("country"), fs.HOME_LINE, fs.BORDER_PT))
        lg = fs.boundary_key(ax, key)
        if region is not None:  # the key's region line carries the same buffer
            lg.get_lines()[0].set_path_effects(
                [pe.Stroke(linewidth=REGION_LW + 2 * REGION_BUFFER_PT, foreground="white"), pe.Normal()])
        if data_under_key(ax, lg, data, info):  # e.g. CHIRPS over the ocean: white backing
            lg.set_frame_on(True)
            lg.get_frame().set(facecolor="white", alpha=KEY_BACKING_ALPHA, edgecolor="none", linewidth=0)
    fs.panel_title(ax, panel.get("letter", ""), panel.get("title", ""))
    left_room = outside_room(view)[0]
    if left_room:  # title starts at the panel block's left edge (labels room included)
        width_in = ax.get_position().width * ax.figure.get_figwidth()
        ax._left_title.set_x(-left_room / width_in)
    if details:
        mean = f"{stats['mean']:.2f}".replace("-", "\u2212") if stats else None
        if panel.get("info_lines"):  # compact: given lines + one short region line
            lines = list(panel["info_lines"])
            if stats:
                lines.append(f"{mean_name} {mean} ({stats['n']:,} cells, "
                             f"{100 * stats['coverage']:.0f}% with data)")
            text = "\n".join(lines)
        else:
            text = details_text(panel.get("details", {}), info, panel["path"])
            if stats:
                text += (f"\n{mean_name} = {mean} (area-weighted, {stats['n']:,} cells, "
                         f"{100 * stats['coverage']:.0f}% of {area_word} with data)")
        offset = panel.get("details_offset_pt", DETAILS_OFFSET_PT - outside_room(view)[1] * 72)
        fs.info(ax, text, x=0.0, offset_pt=offset)


# OUTPUT VERSIONS AND METADATA
# =======================================================================


def wanted_versions(cfg):
    """[output] versions: which files to write, "details" and/or "clean" (default both)."""
    v = cfg.get("output", {}).get("versions", ["details", "clean"])
    bad = set(v) - {"details", "clean"}
    if bad or not v:
        raise ValueError(f'[output] versions must list "details" and/or "clean", got {v!r}')
    return set(v)


def wants_meta(cfg):
    """[output] meta: write <name>.meta.json (default: on when the details version is not written,
    so its facts are kept)."""
    return bool(cfg.get("output", {}).get("meta", "details" not in wanted_versions(cfg)))


def passes(cfg):
    """The figure passes to build: details (True) when written or needed for the metadata, then clean."""
    v = wanted_versions(cfg)
    return ([True] if ("details" in v or wants_meta(cfg)) else []) + ([False] if "clean" in v else [])


def figure_notes(fig):
    """Titles and details text of a figure (texts at the panel-title and details sizes)."""
    titles, notes = [], []
    for ax in fig.axes:
        for loc in ("left", "center", "right"):
            if ax.get_title(loc=loc):
                titles.append(ax.get_title(loc=loc))
    import matplotlib.colors as mc
    muted = mc.to_rgba(fs.INK_MUTED)
    texts = list(fig.texts) + [a for ax in fig.axes for a in ax.texts]
    texts.sort(key=lambda x: -x.get_window_extent(fig.canvas.get_renderer()).y0)  # top first
    for txt in texts:
        s = txt.get_text().strip()
        if not s:
            continue
        size = txt.get_fontsize()
        if abs(size - fs.INFO_PT) < 0.01 and mc.to_rgba(txt.get_color()) == muted:  # details text
            notes.append(s)
        elif abs(size - fs.LETTER_PT) < 0.01:
            titles.append(s)
    clean = lambda t: re.sub(r"\$\\mathbf\{(.*?)\}\$", r"\1", t).replace("$\\quad$", "  ")
    return {"titles": [clean(t) for t in titles], "details": notes}


def emit(fig, cfg, stem, details, svg, collected):
    """Save one pass if its version is wanted (printing the paths); keep the details pass's
    titles and text for the metadata. Closes the figure; returns the written paths."""
    if details:
        collected.update(figure_notes(fig))
    paths = []
    if ("details" if details else "clean") in wanted_versions(cfg):
        paths = fs.save(fig, fs.clean_name(stem, details), svg=svg)
        print(*paths, sep="\n")
    plt.close(fig)
    return paths


def write_meta(cfg, out_dir, name, collected, outputs, script, inputs=(), public=None):
    """<name>.meta.json: "public" (titles, details text, language) for captions; "private"
    (script, config, overrides, inputs, outputs, build time) for reproduction."""
    import json
    import time
    if not wants_meta(cfg):
        return None
    meta = {"public": {"language": LANG, "titles": collected.get("titles", []),
                       "details": collected.get("details", []), **(public or {})},
            "private": {"script": script, "config": str(cfg["_config_path"]),
                        "overrides": cfg.get("_overrides", []), "inputs": [str(p) for p in inputs],
                        "outputs": [Path(p).name for p in outputs] + [f"{name}.config.toml"],
                        "built": time.strftime("%Y-%m-%d %H:%M:%S")}}
    path = out_dir / f"{name}.meta.json"
    path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    print(path)
    return path


def no_redraws(fig):
    """
    Stop intermediate full redraws while a figure is built: geopandas .plot() calls
    canvas.draw_idle(), which on the Agg backend redraws the whole figure at once, so
    every layer re-rendered all maps drawn so far (quadratic; 296 s for a 12-map grid).
    The figure is drawn once, when saved.
    """
    fig.canvas.draw_idle = lambda *args, **kwargs: None
    return fig


def aoi_suffix(cfg):
    """
    "_<aoi_alias>" for output names, so figures of different areas never overwrite each
    other (e.g. ..._ANM-Z_RS.jpg, ..._ANM-Z_RS_clean.jpg). [view] aoi_alias is required.
    """
    alias = str(cfg.get("view", {}).get("aoi_alias", "")).strip()
    if not alias:
        raise ValueError("Set [view] aoi_alias (short name of the region or bbox, e.g. \"RS\"); "
                         "it tags the output file names.")
    if not re.fullmatch(r"[A-Za-z0-9-]+", alias):
        raise ValueError(f"aoi_alias must be letters, digits or '-', got {alias!r}")
    return f"_{alias}"


def output_dir(cfg):
    out_dir = Path(cfg.get("output", {}).get("dir", "outputs"))
    return out_dir if out_dir.is_absolute() else cfg["_config_path"].parent / out_dir


def log_values(label, data, info, stats=None):
    v = data.compressed()
    when = f" time={info['time']:%Y-%m-%d}" if info["time"] else ""
    agg = f" aggregate={info['aggregate']}x{info['aggregate']}" if info["aggregate"] > 1 else ""
    print(f"{label}: band={info['band']}{when} scale={info['scale']} cells={data.shape}{agg}")
    if v.size:
        print(f"{label}: min={v.min():.4g} p50={np.median(v):.4g} max={v.max():.4g} n={v.size:,}")
    if stats:
        print(f"{label}: region mean={stats['mean']:.4g} (n={stats['n']:,}, coverage={100 * stats['coverage']:.1f}%)")


def main():
    parser = argparse.ArgumentParser(description="Render one raster map in the house style.")
    add_common_args(parser)
    args = parser.parse_args()

    cfg = load_config(args.config, args.set)
    use_style(cfg.get("page", {}), get_lang(args, cfg))
    ctx = load_map_context(cfg)
    crs, _, extent, _ = ctx
    view = cfg.get("view", {})
    style = cfg.get("style", {})
    categorical = is_categorical(style)
    data, info = read_source(cfg["raster"], crs, extent, view.get("aggregate", 1),
                             view.get("max_cells", 4_000_000), categorical=categorical)

    panel = {"style": style, "path": cfg["raster"]["path"],
             "letter": cfg.get("figure", {}).get("letter", ""),
             "title": tr(cfg.get("figure", {}).get("title", "")),
             "colorbar_title": tr(cfg.get("colorbar", {}).get("title")),
             "details": cfg.get("details", {})}
    room = outside_room(view)
    plan = None
    if categorical:  # class legend under the map, over the map's width
        panel["classes"] = load_classes(style, cfg["_config_path"].parent)
        _, _, _, present = class_index(data, panel["classes"])
        probe, _ = fig_maps(1, False, frame_ratio(extent), 0.5, 0.5, kind="single", room=room)
        map_w = probe.axes[0].get_position().width * probe.get_figwidth()
        plt.close(probe)
        plan = class_legend_plan(panel["classes"], present, panel["colorbar_title"], map_w, style.get("legend_ncol"),
                                 style.get("legend_min_ncol", 2))
    out_dir = output_dir(cfg)
    name = (cfg.get("output", {}).get("name") or Path(cfg["raster"]["path"]).stem) + aoi_suffix(cfg) + lang_suffix()
    collected, written = {}, []
    for details in passes(cfg):
        below_d, below_c = BELOW_DETAILS_IN, 0.55
        if plan:
            below_d, below_c = legend_band_in(plan, True), legend_band_in(plan, False)
            panel["details_offset_pt"] = -(LEGEND_GAP_IN + room[1] + plan["height_in"] + 0.08) * 72
        fig, (ax,) = fig_maps(1, details, frame_ratio(extent), below_d, below_c, kind="single", room=room)
        no_redraws(fig)
        draw_map_panel(ax, cfg, ctx, data, info, panel, details)
        if plan:
            draw_class_legend(fig, plan, [ax], room[1])
        written += emit(fig, cfg, out_dir / name, details, args.svg, collected)
    save_config_copy(cfg, out_dir / f"{name}.config.toml")
    write_meta(cfg, out_dir, name, collected, written, Path(__file__).name, [cfg["raster"]["path"]])
    log_values("raster", data, info, panel.get("_stats"))


if __name__ == "__main__":
    main()
