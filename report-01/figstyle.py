"""
Shared figure style: constants, basemap, panel helpers and layouts.

Figures are drawn at their printed size (inches) in two widths, double column and
single column, set per project with set_page(). Fonts, lines and offsets are in
points or millimetres and do not change with the width; panel geometry does.
Every map has the same layers: pale ocean, land and home country with white
borders, rivers and lakes, and the study region outline in green.
"""
import math

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import (BoundaryNorm, LinearSegmentedColormap, ListedColormap, Normalize,
                               to_hex, to_rgb)
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

# -----------------------------------------------------------------------
# page and units

MM = 1 / 25.4  # inches per mm
PT_MM = 72 / 25.4  # points per mm
WIDTH_DOUBLE_MM = 170.0
WIDTH_SINGLE_MM = 80.0


def set_page(double_mm=None, single_mm=None):
    """Page widths of the target journal (mm); call before building figures."""
    global WIDTH_DOUBLE_MM, WIDTH_SINGLE_MM
    if double_mm:
        WIDTH_DOUBLE_MM = float(double_mm)
    if single_mm:
        WIDTH_SINGLE_MM = float(single_mm)


# South America Albers equal-area; any equal-area CRS of the study area works
CRS = "+proj=aea +lat_1=-5 +lat_2=-42 +lat_0=-32 +lon_0=-60 +datum=WGS84 +units=m +no_defs"

# -----------------------------------------------------------------------
# colours

INK = "#1f1f1f"
INK_MUTED = "#6b6b6b"
OCEAN = "#eef2f5"
LAND = "#f4f3f0"
HOME = "#e8e7e3"  # home country, a shade darker than the neighbouring land; also "no data"
WATER = "#b9cfe2"
REGION_LINE = "#2f8a3c"
REGION_DARK = "#0b3d1a"  # region line over green colour ramps
HOME_LINE = "#999999"  # 40% grey
COAST_LINE = "#cccccc"  # 20% grey
PANEL_BG = "#f6f7f9"  # chart background, white grid
PLACEHOLDER = "#e0dfdb"
RIVER_INK = "#4a7ba6"
OTHER = "#b5b3ad"  # points outside the selection

BORDER_PT = 0.2 * PT_MM  # 0.2 mm
TICK_MM = 1.0
SIMPLIFY_M = 2000  # drawing tolerance, about half a pixel at 300 dpi for an 80 mm country map

# -----------------------------------------------------------------------
# type

FONT_PT = 6.5  # body text, ticks, legends
LETTER_PT = 8  # panel letter and title
SUBTITLE_PT = 7  # column subtitles
INFO_PT = 5  # details under panels
GRATICULE_PT = 4.5
KEY_PT = 5.5  # boundary-line key
STYLE = {"font.family": "Arial", "font.size": FONT_PT, "axes.labelsize": FONT_PT,
         "xtick.labelsize": FONT_PT, "ytick.labelsize": FONT_PT, "legend.fontsize": FONT_PT,
         "axes.edgecolor": INK_MUTED, "axes.labelcolor": INK, "axes.titlepad": 2,
         "xtick.color": INK_MUTED, "ytick.color": INK_MUTED,
         "mathtext.fontset": "custom", "mathtext.rm": "Arial", "mathtext.bf": "Arial:bold",
         "svg.fonttype": "none"}  # SVG text stays editable; mathtext in Arial for panel titles


def use():
    plt.rcParams.update(STYLE)


# changes and anomalies: explicit sign, true minus, no sign at zero
SIGNED = FuncFormatter(lambda x, _: "0" if x == 0 else f"{x:+g}".replace("-", "\u2212"))
PLAIN = FuncFormatter(lambda v, _: f"{v:g}")  # 2000, 1500, 7.5: no separators


def count_label(v):
    """Class edge or legend count: 100, 1 k, 10 k, 1 M."""
    return f"{v / 1e6:g} M" if v >= 1e6 else f"{v / 1e3:g} k" if v >= 1e3 else f"{v:g}"


# -----------------------------------------------------------------------
# data colour scales

# diverging blue <-> red around a grey darker than the base, so near-zero hollow
# markers stay visible; red is always adverse
DIVERGING = ["#104281", "#3987e5", "#9ec5f4", "#c4c2bc", "#f2a3a0", "#e34948", "#8f1f1f"]
CMAP_UP_ADVERSE = LinearSegmentedColormap.from_list("up_adverse", DIVERGING)
CMAP_DOWN_ADVERSE = CMAP_UP_ADVERSE.reversed()


def diverging(up_is_adverse):
    return CMAP_UP_ADVERSE if up_is_adverse else CMAP_DOWN_ADVERSE


# plasma reversed (light low, dark high) without its yellow first 20 %
PLASMA = LinearSegmentedColormap.from_list(
    "plasma_cut", plt.get_cmap("plasma_r")(np.linspace(0.2, 1, 256)))
CLASS_COLORS = [to_hex(PLASMA(x)) for x in np.linspace(0, 1, 6)]  # one per order of magnitude
ORDINAL_BLUE = ["#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]


def squeezed(name="gist_earth_r", squeeze=(0.25, 0.05), top=0.9):
    """
    Colour map whose low end is compressed: colour position squeeze[0] lands at value
    squeeze[1], so the first colours mark only the lowest values; the ramp ends at top.
    """
    c, v = squeeze
    x = np.linspace(0, 1, 1024)
    return LinearSegmentedColormap.from_list(
        f"{name}_squeezed", plt.get_cmap(name)(np.interp(x, [0, v, 1], [0, c, top])))


def class_matrix_colors(hues=("#3a8f5c", "#e0a030", "#8c7a6b", "#c8461e"), step=0.18):
    """Bivariate classes: hue by column, mixed with white by step per row (row 0 darkest)."""
    out = np.zeros((4, len(hues), 3))
    for j, hue in enumerate(hues):
        for i in range(4):
            out[i, j] = np.array(to_rgb(hue)) * (1 - step * i) + step * i
    return out


def fade(colors, share):
    """Colours (RGB or RGBA rows, or names) mixed with white by share."""
    rgb = np.array([to_rgb(c) for c in colors]) if isinstance(colors[0], str) else np.array(colors)[:, :3]
    return rgb * (1 - share) + share


# series
ENSEMBLE = "#6e7883"
MEDIAN = "#1e5c29"
BAND = "#8cc68a"
IQR_TEXT = "#3d8a46"
OUTSIDE = "#5b3a8e"

# -----------------------------------------------------------------------
# basemap


def read_vector(path, crs=CRS, clip=None):
    """A vector layer, zipped or not, in the map CRS; clip is a lon/lat box applied first."""
    src = f"zip://{path.as_posix()}" if path.suffix == ".zip" else path
    g = gpd.read_file(src)
    if clip is not None:
        g = g.clip(clip)
    g = g.to_crs(crs)
    # climares change (2026-12-01): projecting Natural Earth 10 m land to some CRSs
    # (e.g. EPSG:3035) gives invalid polygons that break union_all; repair them
    return g.set_geometry(g.make_valid())


def load_base(home, file_countries, file_rivers, file_lakes, file_land, crs=CRS,
              home_iso3="BRA", clip=(-100, -60, -10, 20), pad=0.54):
    """
    Basemap layers and a square extent around the home country.

    home: GeoDataFrame of the home country's units (states, provinces) in crs, used
    for the fill, internal borders and outline. The Natural Earth country with
    ADM0_A3 == home_iso3 is dropped from the neighbours. clip (lon/lat) bounds the
    land polygons that draw the coast. pad: half-side of the square extent as a
    share of the larger side of the home bounds (0.54: 8 % margin).
    """
    countries = read_vector(file_countries, crs)
    countries = countries.loc[countries["ADM0_A3"] != home_iso3]
    coast = read_vector(file_land, crs, clip=clip).union_all()
    x0, y0, x1, y1 = home.total_bounds  # official bounds keep the oceanic islands
    home = gpd.clip(home, coast)  # cut inner waters (estuaries, bays) out of the fill
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, pad * max(x1 - x0, y1 - y0)
    return {
        "crs": crs,
        "countries": countries,
        "coast": gpd.GeoSeries([coast], crs=crs),
        "home": gpd.GeoSeries([home.union_all()], crs=crs).simplify(SIMPLIFY_M),
        "units": home.assign(geometry=home.simplify(SIMPLIFY_M)),
        "rivers": read_vector(file_rivers, crs),
        "lakes": read_vector(file_lakes, crs),
        "extent": (cx - half, cx + half, cy - half, cy + half),
    }


def draw_base(ax, base, land=LAND, home=HOME):
    """Ocean, neighbours (white borders) and the home fill: everything under the data."""
    ax.set_facecolor(OCEAN)
    base["countries"].plot(ax=ax, color=land, edgecolor="white", linewidth=0.3)
    base["units"].plot(ax=ax, color=home, edgecolor="none")


def draw_top(ax, base, region=None, zorder=2.5, region_color=REGION_LINE, home_color=HOME_LINE):
    """Water, coast, home outline and the region line, above the data; sets the extent."""
    base["rivers"].plot(ax=ax, color=WATER, linewidth=0.4, zorder=zorder)
    base["lakes"].plot(ax=ax, color=WATER, edgecolor="none", zorder=zorder)
    base["coast"].boundary.plot(ax=ax, color=COAST_LINE, linewidth=BORDER_PT, zorder=zorder)
    base["home"].boundary.plot(ax=ax, color=home_color, linewidth=BORDER_PT, zorder=zorder)
    if region is not None:
        gpd.GeoSeries([region], crs=base["crs"]).simplify(SIMPLIFY_M).boundary.plot(
            ax=ax, color=region_color, linewidth=0.7, zorder=zorder + 0.1)
    x0, x1, y0, y1 = base["extent"]
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)


def unit_borders(ax, base):
    """Very subtle white internal borders, above the data and below the region line."""
    base["units"].boundary.plot(ax=ax, color="white", linewidth=0.25, alpha=0.8, zorder=2.45)


def region_extent(ax, region, pad=0.04):
    """Square frame on the region's bounding box (call after draw_top, which resets it)."""
    x0, y0, x1, y1 = region.bounds
    half = (1 + pad) * max(x1 - x0, y1 - y0) / 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ax.set_xlim(cx - half, cx + half)
    ax.set_ylim(cy - half, cy + half)


def veil_outside(ax, region, crs=CRS, alpha=0.9):
    """White veil over everything in the frame outside the region (set the extent first)."""
    from shapely.geometry import box
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    outside = box(x0, y0, x1, y1).difference(region)
    gpd.GeoSeries([outside], crs=crs).plot(ax=ax, color="white", alpha=alpha, edgecolor="none",
                                           zorder=2.4)


def frame_ticks(ax, crs=CRS, step=10, length_mm=TICK_MM, fontsize=GRATICULE_PT,
                label_sides=("bottom", "left"), fmt=None):
    """
    Frame the map and mark every `step` degrees with inward ticks where meridians and
    parallels cross the frame, labelled inside it (10°S, 50°W) on label_sides. No
    grid lines. Call after the extent is final. fmt(value, kind) overrides the label.
    """
    from pyproj import Transformer
    from shapely.geometry import LineString, box

    fwd = Transformer.from_crs(4326, crs, always_xy=True)
    inv = Transformer.from_crs(crs, 4326, always_xy=True)
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    frame = box(x0, y0, x1, y1)
    edges = {"bottom": LineString([(x0, y0), (x1, y0)]), "top": LineString([(x0, y1), (x1, y1)]),
             "left": LineString([(x0, y0), (x0, y1)]), "right": LineString([(x1, y0), (x1, y1)])}
    # lon/lat range of the frame, from its densified outline, one step wider
    s = np.linspace(0, 1, 60)
    bx = np.r_[x0 + s * (x1 - x0), np.full_like(s, x1), x1 - s * (x1 - x0), np.full_like(s, x0)]
    by = np.r_[np.full_like(s, y0), y0 + s * (y1 - y0), np.full_like(s, y1), y1 - s * (y1 - y0)]
    lon, lat = inv.transform(bx, by)
    lon0, lon1 = math.floor(np.nanmin(lon) / step - 1) * step, math.ceil(np.nanmax(lon) / step + 1) * step
    lat0 = max(math.floor(np.nanmin(lat) / step - 1) * step, -89.0)
    lat1 = min(math.ceil(np.nanmax(lat) / step + 1) * step, 89.0)
    lines = []
    for v in np.round(np.arange(lon0, lon1 + step / 2, step), 6):
        la = np.linspace(lat0, lat1, 200)
        lines.append(("lon", v, LineString(zip(*fwd.transform(np.full_like(la, v), la)))))
    for v in np.round(np.arange(lat0, lat1 + step / 2, step), 6):
        lo = np.linspace(lon0, lon1, 200)
        lines.append(("lat", v, LineString(zip(*fwd.transform(lo, np.full_like(lo, v))))))
    if fmt is None:
        def fmt(v, kind):
            hemi = "" if v == 0 else ("S" if v < 0 else "N") if kind == "lat" else ("W" if v < 0 else "E")
            return f"{abs(v):g}°{hemi}"
    length = length_mm * PT_MM
    for kind, value, line in lines:
        if not line.is_valid or not line.intersects(frame):
            continue
        sides = ["bottom", "top"] if kind == "lon" else ["left", "right"]
        for side in sides:
            hit = line.intersection(edges[side])
            if hit.is_empty or hit.geom_type != "Point":
                continue
            x, y = ax.transLimits.transform((hit.x, hit.y))  # axes fraction
            d = {"bottom": (0, 1), "top": (0, -1), "left": (1, 0), "right": (-1, 0)}[side]
            ax.annotate("", (x, y), xycoords="axes fraction",
                        xytext=(d[0] * length, d[1] * length), textcoords="offset points",
                        arrowprops=dict(arrowstyle="-", color=INK_MUTED, lw=0.5,
                                        shrinkA=0, shrinkB=0), zorder=9)
            along = x if side in ("bottom", "top") else y
            if side in label_sides and 0.04 < along < 0.96:  # no labels clipped at the corners
                ha, va = {"bottom": ("center", "bottom"), "top": ("center", "top"),
                          "left": ("left", "center"), "right": ("right", "center")}[side]
                ax.annotate(fmt(value, kind), (x, y), xycoords="axes fraction",
                            xytext=(d[0] * (length + 1), d[1] * (length + 1)),
                            textcoords="offset points", ha=ha, va=va, fontsize=fontsize,
                            color=INK_MUTED, zorder=9)
    for side in ax.spines.values():
        side.set_visible(True)
        side.set_color(INK_MUTED)
        side.set_linewidth(0.5)
        side.set_zorder(9)


# -----------------------------------------------------------------------
# titles, keys and text


def panel_title(ax, letter, text=""):
    """Bold letter and regular title, one string at the top left, a quad apart, 1 mm above."""
    s = rf"$\mathbf{{{letter}}}$" if letter else ""
    if text:
        s = s + r"$\quad$" + text if s else text
    ax.set_title(s, loc="left", color=INK, fontsize=LETTER_PT, pad=TICK_MM * PT_MM)


def subtitle(ax, text):
    """Column subtitle, right-aligned with the frame (A2 layouts)."""
    ax.set_title(text, loc="right", color=INK, fontsize=SUBTITLE_PT, pad=TICK_MM * PT_MM)


def figure_letter(fig, letter, y, text=""):
    """Row letter (and title) at the figure's left edge, top at y (figure fraction)."""
    if text:
        fig.text(0, y, rf"$\mathbf{{{letter}}}$" + r"$\quad$" + text, color=INK,
                 fontsize=LETTER_PT, ha="left", va="top")
    else:
        fig.text(0, y, letter, fontweight="bold", color=INK, fontsize=LETTER_PT, ha="left", va="top")


def info(ax, text, offset_pt=-36, x=0.0):
    """Details under a panel (details version only): source, statistic, period, counts."""
    ax.annotate(text, (x, 0), xycoords="axes fraction", xytext=(0, offset_pt),
                textcoords="offset points", color=INK_MUTED, fontsize=INFO_PT, va="top", ha="left")


def credit(fig, text):
    """Credit line at the figure's bottom right (details version of multi-row figures)."""
    fig.text(1, 0, text, ha="right", va="bottom", color=INK, fontsize=6)


def below_legend(ax, handles, labels, title, y=-0.01):
    """Legend in one row under a map panel, centred, no frame."""
    return ax.legend(handles, labels, title=title, loc="upper center", bbox_to_anchor=(0.5, y),
                     ncol=len(labels), frameon=False, labelcolor=INK, handlelength=1.0,
                     handletextpad=0.3, columnspacing=0.8, borderaxespad=0)


def boundary_key(ax, entries=(("Region", REGION_LINE, 0.7), ("Country", HOME_LINE, BORDER_PT)),
                 patches=()):
    """
    Key to the outlines (and optional highlight fills, as (label, colour)) inside the
    map, lower right. An existing legend (e.g. the one below the map) is kept.
    """
    if ax.get_legend() is not None:
        ax.add_artist(ax.get_legend())
    handles = [Line2D([], [], color=c, lw=lw) for _, c, lw in entries]
    handles += [plt.Rectangle((0, 0), 1, 1, color=c) for _, c in patches]
    labels = [e[0] for e in entries] + [p[0] for p in patches]
    return ax.legend(handles, labels, loc="lower right", bbox_to_anchor=(0.99, 0.06), frameon=False,
                     labelcolor=INK, fontsize=KEY_PT, handlelength=1.6)


def significance_key(ax, q=0.10, loc="lower right"):
    """Grey key: filled = significant after FDR, hollow = not."""
    handles = [Line2D([], [], ls="none", marker="o", ms=3, color=INK_MUTED, mec="white", mew=0.2,
                      label=f"q < {q:.2f}"),
               Line2D([], [], ls="none", marker="o", ms=3, mfc="none", mec=INK_MUTED, mew=0.45,
                      label=f"q ≥ {q:.2f}")]
    lg = ax.legend(handles=handles, loc=loc, frameon=False, fontsize=INFO_PT, labelcolor=INK_MUTED,
                   title="Trend significance\n(FDR-adjusted)", title_fontsize=INFO_PT, alignment="left",
                   handlelength=1.2, handletextpad=0.4, borderaxespad=0.3, labelspacing=0.3)
    lg.get_title().set_color(INK_MUTED)
    return lg


def halo(width=1.5):
    import matplotlib.patheffects as pe
    return [pe.withStroke(linewidth=width, foreground="white")]


def callout(ax, text, xy, xytext, ha="left"):
    """Grey label with a leader line; xy in data, xytext in axes fraction."""
    ax.annotate(text, xy, xytext=xytext, textcoords="axes fraction", ha=ha, va="center",
                color=INK_MUTED, fontsize=INFO_PT, path_effects=halo(), zorder=6,
                arrowprops=dict(arrowstyle="-", color=INK_MUTED, lw=0.3, shrinkA=1, shrinkB=0))


def placeholder(ax, text="to do"):
    """Grey box for a panel still to draw."""
    ax.add_patch(plt.Rectangle((0, 0), 1, 1, transform=ax.transAxes, color=PLACEHOLDER))
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center", color=INK_MUTED)
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)


def mock_tag(ax):
    ax.text(0.98, 0.98, "MOCK-UP", transform=ax.transAxes, ha="right", va="top", color=INK_MUTED,
            fontweight="bold", zorder=10,
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=INK_MUTED, lw=0.4))


# -----------------------------------------------------------------------
# colour bars (under the panel, 70 % wide, 3.5 % of the panel tall, no outline)


def _bar_axes(ax, title):
    return ax.inset_axes([0.15, -0.092 if title else -0.075, 0.7, 0.035])


def colorbar(ax, cmap, norm, label=None, title=None, ticks=None, extend="neither", formatter=None):
    """Continuous colour bar under a panel; title above it (legend style), label below."""
    cax = _bar_axes(ax, title)
    cb = plt.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax, orientation="horizontal",
                      extend=extend)
    cb.outline.set_visible(False)
    if ticks is not None:
        cb.set_ticks(ticks)
    if formatter is not None:
        cb.ax.xaxis.set_major_formatter(formatter)
    cb.ax.tick_params(length=1.5, width=0.5, pad=1)
    if label:
        cb.set_label(label, color=INK, labelpad=1.5)
    if title:
        cax.set_title(title, color=INK, fontsize=FONT_PT, pad=3)
    return cb


def class_colorbar(ax, colors, edges, label=None, title=None):
    """Equal-width class blocks, ticks at the inner class edges (count_label)."""
    n = len(colors)
    cax = _bar_axes(ax, title)
    cb = plt.colorbar(plt.cm.ScalarMappable(norm=Normalize(0, n), cmap=ListedColormap(colors)),
                      cax=cax, orientation="horizontal")
    cb.set_ticks(np.arange(1, n), labels=[count_label(e) for e in edges[1:-1]])
    cb.outline.set_visible(False)
    cb.ax.tick_params(length=1.5, width=0.5, pad=1)
    if label:
        cb.set_label(label, color=INK, labelpad=1.5)
    if title:
        cax.set_title(title, color=INK, fontsize=FONT_PT, pad=3)
    return cb


def class_scale(colors, edges):
    cmap = ListedColormap(colors)
    return cmap, BoundaryNorm(edges, cmap.N)


def mean_marker(cb, value, color):
    """Downward triangle on the colour bar's top edge at value (domain or region mean)."""
    cax = cb.ax
    cax.plot([value], [1.0], marker="v", ms=4, color=color, mec="white", mew=0.3,
             transform=cax.get_xaxis_transform(), clip_on=False, zorder=5)


# -----------------------------------------------------------------------
# charts


def style_axes(ax, grid_axis="both"):
    """Chart frame: pale background, white grid, left and bottom axes, ticks outside."""
    ax.set_facecolor(PANEL_BG)
    ax.grid(axis=grid_axis, color="white", lw=0.6)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(INK_MUTED)
    ax.spines[["left", "bottom"]].set_linewidth(0.5)
    ax.tick_params(which="both", direction="out", length=TICK_MM * PT_MM, width=0.5,
                   color=INK_MUTED, pad=1.5)


def y_symmetric(ax, ensemble, core, steps=(1, 2, 2.5, 5, 10, 15, 20, 25, 30, 40, 45)):
    """Anomaly axis: five ticks (0, ±L, ±2L) on a round step L that holds the core lines."""
    target = max(0.8 * np.nanquantile(np.abs(ensemble), 0.98), np.nanmax(np.abs(core)))
    step = next((v for v in steps if 2 * v >= target), steps[-1])
    ax.set_yticks(step * np.arange(-2, 3))
    ax.set_ylim(-2.25 * step, 2.25 * step)
    ax.yaxis.set_major_formatter(SIGNED)


def y_three(ax, ensemble, core):
    """Absolute axis: three ticks on a round step holding the core and most series."""
    a = min(np.nanmin(core), np.nanquantile(ensemble, 0.05))
    b = max(np.nanmax(core), np.nanquantile(ensemble, 0.95))
    for e in range(-3, 6):
        for m in (1, 2, 2.5, 5):
            step = m * 10.0 ** e
            mid = np.round((a + b) / 2 / step) * step
            if mid - 1.5 * step <= a and mid + 1.5 * step >= b:
                break
        else:
            continue
        break
    ax.set_yticks(mid + step * np.arange(-1, 2))
    lower = mid - 1.5 * step
    if a >= 0:  # quantities that cannot be negative: zero on the x axis
        lower = max(lower, 0)
    ax.set_ylim(lower, mid + 1.5 * step)
    ax.yaxis.set_major_formatter(PLAIN)


def series_panel(ax, wide, anomaly=False, outside=None, x_step=10):
    """
    Region series: wide is a DataFrame (index years, one column per site). Grey
    ensemble, IQR band in light green, median in dark green, the median outside the
    region (a Series) dashed purple. anomaly: zero line and symmetric ticks.
    """
    years = wide.index.to_numpy()
    ax.plot(years, wide.values, color=ENSEMBLE, lw=0.25, alpha=min(0.35, 14 / max(wide.shape[1], 1)),
            zorder=1)
    med = wide.median(axis=1)
    q1, q3 = wide.quantile(0.25, axis=1), wide.quantile(0.75, axis=1)
    ax.fill_between(years, q1, q3, color=BAND, alpha=0.5, lw=0, zorder=2)
    if outside is not None:
        ax.plot(outside.index, outside.values, color=OUTSIDE, lw=0.8, ls=(0, (3, 1.5)), zorder=2.5)
    ax.plot(years, med.values, color=MEDIAN, lw=1.1, zorder=3)
    core = np.concatenate([c.to_numpy() for c in [med, q1, q3] + ([outside] if outside is not None else [])])
    if anomaly:
        ax.axhline(0, color=INK, lw=0.6, zorder=2)
        y_symmetric(ax, wide.values, core)
    else:
        y_three(ax, wide.values, core)
    ax.set_xlim(years[0] - 0.5, years[-1] + 0.5)
    first = int(math.ceil((years[0] + 1) / x_step) * x_step)
    ax.set_xticks(np.arange(first, years[-1] + 1, x_step))
    style_axes(ax)
    ax.minorticks_off()
    ax.tick_params(which="major", length=TICK_MM / 2 * PT_MM)
    return med, q1, q3


# -----------------------------------------------------------------------
# layouts (inches; axes positions in figure fractions)


def _width(kind):
    return (WIDTH_DOUBLE_MM if kind == "double" else WIDTH_SINGLE_MM) * MM


def fig_two_maps(details, title_in=0.2, below_details_in=0.95, below_clean_in=0.45):
    """
    A1: double column, two square maps of the single-column width, 0.1 in from each
    edge. below_clean_in: 0.45 for a one-row legend, 0.55 for a colour bar with a title.
    """
    width = _width("double")
    w = WIDTH_SINGLE_MM * MM
    if 2 * w + 0.3 > width:  # page too narrow for two single-column maps
        w = (width - 0.3) / 2
    gap = width - 2 * w - 0.2
    below = below_details_in if details else below_clean_in
    height = title_in + w + below
    fig = plt.figure(figsize=(width, height))
    axes = [fig.add_axes([(0.1 + k * (w + gap)) / width, below / height, w / width, w / height])
            for k in range(2)]
    return fig, axes


def fig_single_map(details, title_in=0.2, below_details_in=0.95, below_clean_in=0.45, margin_in=0.05):
    """B1: single column, one square map, margin_in on each side."""
    width = _width("single")
    w = width - 2 * margin_in
    below = below_details_in if details else below_clean_in
    height = title_in + w + below
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([margin_in / width, below / height, w / width, w / height])
    return fig, ax


def fig_single_chart(details, aspect=0.72, title_in=0.2, left_in=0.34, right_in=0.05,
                     below_details_in=0.6, below_clean_in=0.3):
    """B2: single column, one chart (series, scatter); room on the left for the y label."""
    width = _width("single")
    w = width - left_in - right_in
    h = aspect * w
    below = below_details_in if details else below_clean_in
    height = title_in + h + below
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([left_in / width, below / height, w / width, h / height])
    return fig, ax


def grid_layout(n, ncols, kind="double", aspect=1.0, title_in=0.38, below_in=0.05, left_in=0.0,
                gap_in=0.1, right_in=0.0):
    """
    Generic grid: n panels in rows of ncols over the double or single width. Each row
    keeps title_in above the panels and below_in under them; panel height = aspect x
    width. Returns the figure and the axes positions (add them with fig.add_axes).
    """
    width = _width(kind)
    w = (width - left_in - right_in - (ncols - 1) * gap_in) / ncols
    h = w * aspect
    row = title_in + h + below_in
    height = math.ceil(n / ncols) * row
    fig = plt.figure(figsize=(width, height))
    pos = []
    for k in range(n):
        r, c = divmod(k, ncols)
        x = left_in + c * (w + gap_in)
        y = height - r * row - title_in - h
        pos.append([x / width, y / height, w / width, h / height])
    return fig, pos


def fig_maps_over_series(n, details, series_rows=2, gap_in=0.1, room_in=0.34, aspect=0.72):
    """
    A2: double column, a row of n square maps over series_rows rows of charts aligned
    to them. Returns fig, maps (list of axes), series (list of rows, each a list of
    axes), and the figure-fraction y of the two row titles (for figure_letter). The
    y label of each chart goes at the map's left edge: use series_ylabel().
    """
    width = _width("double")
    wm = (width - (n - 1) * gap_in) / n
    ws = wm - room_in
    hs = aspect * ws
    row, title = 0.15, 0.2
    below_map, below_series = (0.95, 0.78) if details else (0.5, 0.26)
    between = 0.15
    height = row + title + wm + below_map + row + title + series_rows * hs + (series_rows - 1) * between \
        + below_series
    fig = plt.figure(figsize=(width, height))
    y_map = height - row - title - wm
    y_first = y_map - below_map - row - title - hs
    maps, series = [], [[] for _ in range(series_rows)]
    for k in range(n):
        x = k * (wm + gap_in)
        maps.append(fig.add_axes([x / width, y_map / height, wm / width, wm / height]))
        for r in range(series_rows):
            y = y_first - r * (hs + between)
            ax = fig.add_axes([(x + room_in) / width, y / height, ws / width, hs / height])
            ax._map_left = x / width  # where series_ylabel puts the label
            series[r].append(ax)
    rows_y = (1.0, (y_first + hs + title + row) / height)
    return fig, maps, series, rows_y


def series_ylabel(fig, ax, text):
    """Y label of an A2 chart at its map's left edge, centred on the chart."""
    b = ax.get_position()
    fig.text(ax._map_left, b.y0 + b.height / 2, text, rotation=90, ha="left", va="center", color=INK)


def save(fig, out, dpi=600, svg=False):
    """JPG at dpi (quality 95) and, if svg, SVG with the same name; returns the paths."""
    paths = []
    for suffix in [".jpg", ".svg"] if svg else [".jpg"]:
        f = out.with_suffix(suffix)
        f.parent.mkdir(parents=True, exist_ok=True)
        extra = {"pil_kwargs": {"quality": 95}} if suffix == ".jpg" else {}
        fig.savefig(f, dpi=dpi, facecolor="white", **extra)  # never bbox_inches="tight"
        paths.append(f)
    return paths


def clean_name(out, details):
    """figname for the details version, figname_clean for the clean one."""
    return out if details else out.with_name(out.name + "_clean")
