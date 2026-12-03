"""
figures.py
----------
Data and figures of the lecture: how monthly rasters become normals and anomalies, with one ERA5
variable over the region of the config. Thirteen steps. Run through build.py.
"""

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
import xarray as xr
from matplotlib import colormaps
from matplotlib.colors import LinearSegmentedColormap, Normalize, TwoSlopeNorm
from matplotlib.patheffects import withStroke

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import lecture as lec  # noqa: E402
from lecture import H, INK, MUTED, canvas, cell_lines, chart, colorbar, frame, num, text, tile, tr, wire  # noqa: E402


NODATA = "#dedede"


# DATA
# =======================================================================


class Data:
    """Input arrays (year, month, y, x), the region weights and every statistic drawn."""

    def __init__(self, cfg):
        wh = cfg["paths"]["warehouse"]
        path = lambda s: s.replace("{warehouse}", wh)
        y0, y1 = cfg["time"]["years"]
        self.years = np.arange(y0, y1 + 1)
        self.iy = {int(y): i for i, y in enumerate(self.years)}
        self.epoch = tuple(cfg["time"]["epoch"])
        self.ep = (self.years >= self.epoch[0]) & (self.years <= self.epoch[1])
        self.n_epoch = int(self.ep.sum())
        assert self.n_epoch == self.epoch[1] - self.epoch[0] + 1, "the years read must hold the whole epoch"
        self.shown = cfg["time"]["shown"]
        inside = [self.epoch[0] <= y <= self.epoch[1] for y in self.shown]
        assert inside == [False, True, True, True, False], "[time] shown: 1 year before, 3 in, 1 after the epoch"
        self.target = tuple(cfg["time"]["target"])
        self.t, self.m = self.iy[self.target[0]], self.target[1] - 1
        self.change = cfg["time"]["change"]
        self.pixel = tuple(cfg["window"]["pixel"])

        # window of native cells centred on the region
        c = cfg["region"]
        self.words = c["words"]
        shp = gpd.read_file(path(c["path"])).query(c["where"])
        area = shapely.force_2d(shp.to_crs(c["crs"]).make_valid().union_all())
        self.area_km2 = area.area / 1e6
        self.polygon = gpd.GeoSeries([area], crs=c["crs"]).to_crs(4326).iloc[0].simplify(.002)
        with xr.open_dataset(path(cfg["variable"]["path"]).format(year=y0)) as d:
            lat, lon = d.latitude.values, d.longitude.values
        self.res = float(abs(lon[1] - lon[0]))
        n = cfg["window"]["cells"]
        b = self.polygon.bounds
        first = lambda v, mid: int(np.argmin([abs(v[k:k + n].mean() - mid) for k in range(v.size - n + 1)]))
        j, i = first(lon, (b[0] + b[2]) / 2), first(lat, (b[1] + b[3]) / 2)
        self.sel = {"latitude": slice(i, i + n), "longitude": slice(j, j + n)}
        self.lat, self.lon, self.n = lat[i:i + n], lon[j:j + n], n
        r = self.res / 2
        self.bounds = (self.lon[0] - r, self.lat[-1] - r, self.lon[-1] + r, self.lat[0] + r)  # W S E N
        assert shapely.box(*self.bounds).contains(self.polygon), "[window] cells: the region does not fit"

        # weight = area of the cell inside the region
        cells = gpd.GeoSeries([shapely.box(x - r, y - r, x + r, y + r).segmentize(.05) for y in self.lat for x in self.lon],
                              crs=4326).to_crs(c["crs"])
        self.weight = cells.intersection(area).area.values.reshape(n, n)
        assert np.isclose(self.weight.sum(), area.area, rtol=1e-3)
        self.weight = self.weight / self.weight.sum()
        self.mask = self.weight > 0

        v = cfg["variable"]
        self.name, self.unit = v["name"], v["unit"]
        self.X = self.read(path(v["path"]), v["variable"])
        # water cells become no data, and leave the region average
        self.water = self.X[self.ep].sum(1).mean(0) < v["min_annual"]
        self.X[..., self.water] = np.nan
        self.min_annual = v["min_annual"]
        self.lost = self.weight[self.water].sum()
        self.weight = np.where(self.water, 0, self.weight) / (1 - self.lost)
        self.mask = self.weight > 0
        self.statistics(cfg)
        self.check(cfg, path)
        self.wider = [self.window(path(v["path"]), v["variable"], side) for side in cfg["window"]["wider"]]

    def read(self, path, var):
        out = []
        for y in self.years:
            with xr.open_dataset(path.format(year=y)) as d:
                out.append(d[var].isel(self.sel).values.astype(float))
                assert out[-1].shape == (12, self.n, self.n) and np.allclose(d.latitude.isel(latitude=self.sel["latitude"]), self.lat)
        out = np.array(out)
        assert np.isfinite(out).all(), "missing cells: normals here need every year"
        return out

    def window(self, path, var, side):
        """Both regional indices over a square of `side` degrees around the region (land cells, weighted by area)."""
        w, s, e, n = self.polygon.bounds
        k = round(side / self.res)
        out = []
        for y in self.years:
            with xr.open_dataset(path.format(year=y)) as d:
                lat, lon = d.latitude.values, d.longitude.values
                i, j = (int(np.argmin([abs(v[q:q + k].mean() - mid) for q in range(v.size - k + 1)]))
                        for v, mid in ((lat, (s + n) / 2), (lon, (w + e) / 2)))
                out.append(d[var].isel(latitude=slice(i, i + k), longitude=slice(j, j + k)).values.astype(float))
        X, lat, lon, r = np.array(out), lat[i:i + k], lon[j:j + k], self.res / 2
        land = np.isfinite(X).all((0, 1)) & (X[self.ep].sum(1).mean(0) >= self.min_annual)
        weight = np.where(land, np.cos(np.radians(lat))[:, None], 0)
        weight /= weight.sum()
        mean = lambda a: np.where(land, a * weight, 0).sum((-2, -1))
        X[..., ~land] = np.nan
        Z = (X - X[self.ep].mean(0)) / X[self.ep].std(0, ddof=1)
        x = mean(X)
        return {"side": side, "bounds": (lon[0] - r, lat[-1] - r, lon[-1] + r, lat[0] + r), "Z": Z[self.t, self.m],
                "za": mean(Z), "zb": (x - x[self.ep].mean(0)) / x[self.ep].std(0, ddof=1)}

    def zonal(self, a):
        return np.where(self.mask, a * self.weight, 0).sum(axis=(-2, -1))

    def statistics(self, cfg):
        X, ep, st = self.X, self.ep, cfg["style"]
        self.mean, self.std = X[ep].mean(0), X[ep].std(0, ddof=1)
        self.all_mean, self.all_std = X.mean(0), X.std(0, ddof=1)   # every year of the series
        self.annual = X.mean(1)                                     # mean of the 12 months
        self.ann_mean, self.ann_std = self.annual[ep].mean(0), self.annual[ep].std(0, ddof=1)
        self.A = X - self.mean
        self.Z = self.A / self.std
        self.R = np.where(self.mean >= cfg["variable"]["min_mean"], 100 * self.A / self.mean, np.nan)
        self.x = self.zonal(X)
        self.za = self.zonal(self.Z)                                # path A: standardize, then average
        self.zb = (self.x - self.x[ep].mean(0)) / self.x[ep].std(0, ddof=1)     # path B: the other way
        self.time = (self.years[:, None] + (np.arange(12) + .5) / 12).ravel()

        # one scale per quantity, for every step
        def limit(a):
            """Quantile of |a| over the region, rounded up to half a unit of its first digit."""
            v = np.nanquantile(np.abs(a[..., self.mask]), st["quantile"])
            unit = 10 ** np.floor(np.log10(v)) / 2
            return float(np.ceil(v / unit) * unit)

        self.norm = {"X": Normalize(*st["value_range"]), "S": Normalize(0, limit(self.std)),
                     **{k: TwoSlopeNorm(0, -limit(a), limit(a)) for k, a in (("A", self.A), ("R", self.R), ("Z", self.Z))}}
        cut = LinearSegmentedColormap.from_list("value", colormaps[st["value"]](np.linspace(*st["value_part"], 256)))
        self.cmap = {"X": cut, "S": colormaps[st["std"]],
                     **dict.fromkeys("ARZ", colormaps[st["anomaly"]])}
        self.cmap = {k: c.with_extremes(bad=NODATA) for k, c in self.cmap.items()}
        data = {"X": X, "S": np.array([self.std, self.all_std])}
        self.extend = {k: {(0, 0): "neither", (0, 1): "max", (1, 0): "min", (1, 1): "both"}[
            int(np.nanmin(a) < self.norm[k].vmin), int(np.nanmax(a) > self.norm[k].vmax)] for k, a in data.items()}
        self.extend |= dict.fromkeys("ARZ", "both")

    def check(self, cfg, path):
        """The normals again: one pixel by hand, and against the ready-made ones."""
        i, j = self.pixel
        v = [float(self.X[self.iy[y], self.m, i, j]) for y in range(self.epoch[0], self.epoch[1] + 1)]
        mu = sum(v) / len(v)
        sd = (sum((x - mu) ** 2 for x in v) / (len(v) - 1)) ** .5
        assert np.isclose(mu, self.mean[self.m, i, j]) and np.isclose(sd, self.std[self.m, i, j])
        assert np.isclose((v[-1] - mu) / sd, self.Z[self.iy[self.epoch[1]], self.m, i, j])
        for stat, mine in (("normal_mean", self.mean), ("normal_std", self.std)):
            f = cfg["variable"].get(stat)
            if not f:
                continue
            with xr.open_dataset(path(f)) as d:
                ref = d[next(k for k in d.data_vars if "bnds" not in k)].isel(self.sel)
                diff, step = np.abs(ref.values - mine)[:, ~self.water].max(), ref.encoding.get("scale_factor", 1e-3)
            assert diff <= step, (stat, diff)
            print(f"check  {stat}: largest difference from the ready-made normal {diff:.3f} (stored in steps of {step:g})")
        print(f"water  {self.water.sum()} cells without data; share of the region area: {100 * self.lost:.2f} %")
        # absolute anomalies commute with zonal averaging; z-scores do not
        assert np.allclose(self.zonal(self.A), self.x - self.x[self.ep].mean(0))
        assert np.allclose(self.zb[self.ep].std(0, ddof=1), 1) and (self.za[self.ep].std(0, ddof=1) <= 1 + 1e-9).all()


def said(d):
    """The words for the region, in the current language."""
    return {k: lec.pick(v) for k, v in d.words.items()}


# OUTLINES
# =======================================================================


def outline(ax, d, x, y, s, lw=1.2, bounds=None):
    """The region polygon over a tile."""
    w, b, e, n = bounds or d.bounds
    for g in getattr(d.polygon, "geoms", [d.polygon]):
        lon, lat = np.array(g.exterior.coords).T[:2]
        ax.plot(x + s * (lon - w) / (e - w), y + s * (lat - b) / (n - b), color=INK, lw=lw, zorder=6,
                path_effects=[withStroke(linewidth=lw + 1.4, foreground="white")])  # legible on dark cells


def pixel_edges(ax, mask, x, y, s, lw=2.2):
    """Boundary of a pixel mask, along the pixel edges."""
    c, p = s / mask.shape[0], np.pad(mask, 1)
    for i, j in zip(*np.nonzero(mask)):
        x0, x1, y1, y0 = x + j * c, x + (j + 1) * c, y + s - i * c, y + s - (i + 1) * c
        for out, xs, ys in [(p[i, j + 1], (x0, x1), (y1, y1)), (p[i + 2, j + 1], (x0, x1), (y0, y0)),
                            (p[i + 1, j], (x0, x0), (y0, y1)), (p[i + 1, j + 2], (x1, x1), (y0, y1))]:
            if not out:
                ax.plot(xs, ys, color="white", lw=lw + 1.6, solid_capstyle="projecting", zorder=5)
                ax.plot(xs, ys, color=INK, lw=lw, solid_capstyle="projecting", zorder=6)


def put(ax, d, key, a, x, y, s, zorder=2):
    """Tile of one quantity, in its own colours."""
    tile(ax, a, x, y, s, d.cmap[key], d.norm[key], zorder=zorder)


def bar(fig, d, key, x, y, length, label, **kw):
    colorbar(fig, x, y, length, d.cmap[key], d.norm[key], label, extend=d.extend[key], **kw)


def named(d, unit=True):
    return lec.pick(d.name) + (f" ({lec.pick(d.unit)})" if unit else "")


# STEPS 1-6: ONE CANVAS, LAYERS ADDED
# =======================================================================

S, P, X0 = .86, .93, 1.45                # tile size, pitch, left edge
ROWS = [3.35, 4.42, 5.57, 6.72, 8.0]     # bottom edges of the shown years
YM, YS = 1.95, .88                       # mean and std rows
XA = X0 + 12 * P + .45                   # annual column
XT = XA + S + .5                          # arrow of the years


def col(m):
    return X0 + m * P


def grid_figure(d, step, rows=5):
    """Steps 1 to 6. rows: years already in the grid, oldest first (step 3 adds one per slide)."""
    e0, e1 = d.epoch
    months = tr("months").split()
    when1, last = f"{months[0]} {d.shown[0]}", d.shown[rows - 1]
    fig, ax = canvas(tr(f"t{step}"), tr(f"s{step}", when=when1, e0=e0, e1=e1, y0=d.years[0], y1=d.years[-1], n=d.years.size, year=last,
                                         gaps=tr("gaps") if last - d.shown[0] >= rows else "", name=named(d, False).lower()))
    bar(fig, d, "X", 11.9, H - .45, 3.4, named(d))
    if step == 1:
        s, x, y, a = 7.2, 3.6, 1.15, d.X[d.iy[d.shown[0]], 0]
        put(ax, d, "X", a, x, y, s)
        cell_lines(ax, d.n, x, y, s, .6)
        outline(ax, d, x, y, s, lw=1.6)
        c, (i, j) = s / d.n, d.pixel
        yc = y + s - (i + .5) * c
        frame(ax, x + j * c, yc - c / 2, c, c, lw=2.8, zorder=7)
        wire(ax, (x + s + .9, yc), (x + (j + 1) * c + .05, yc))
        text(ax, x + s + 1.05, yc, f"{tr('one_pixel')}\n$X_{{i,j}}$ = {num(a[i, j])} {lec.pick(d.unit)}", 14, ha="left")
        text(ax, x + s / 2, y - .35, f"{when1} · {tr('outline', **said(d))}" + (f" · {tr('grey')}" if d.water.any() else ""), 13)
        return fig
    # steps 2 and 3: the years so far, under the month labels
    top = ROWS[rows - 1] + S
    for m in range(12):
        text(ax, col(m) + S / 2, top + .18, months[m], 11.5)
    for k, yr in enumerate(d.shown[:rows]):
        for m in range(12):
            put(ax, d, "X", d.X[d.iy[yr], m], col(m), ROWS[k], S)
        text(ax, X0 - .15, ROWS[k] + S / 2, str(yr), 12.5, ha="right", weight="bold" if step == 6 and e0 <= yr <= e1 else "normal")
    lo, hi = ROWS[1] - .07, ROWS[3] + S + .07                       # limits of the epoch
    for k in range(rows - 1):
        if d.shown[k + 1] - d.shown[k] > 1:                         # years left out
            ya = (hi + ROWS[4]) / 2 if k == 3 else (ROWS[k] + S + ROWS[k + 1]) / 2
            for x in [X0 - .4] + [col(m) + S / 2 for m in range(12)]:
                text(ax, x, ya, "⋮", 12, MUTED)
    if step > 2:
        wire(ax, (XT, ROWS[0]), (XT, top))
        text(ax, XT + .28, (ROWS[0] + top) / 2, tr("time_years"), 12.5, rotation=90)
    if step < 5:
        wire(ax, (X0, 2.95), (col(11) + S, 2.95))
        text(ax, col(5) + S, 2.65, tr("time_months"), 12.5)
    if step < 4:
        return fig

    # step 4: each row reduced to its annual mean
    for k, yr in enumerate(d.shown):
        put(ax, d, "X", d.annual[d.iy[yr]], XA, ROWS[k], S)
        wire(ax, (col(11) + S + .09, ROWS[k] + S / 2), (XA - .09, ROWS[k] + S / 2))
    text(ax, XA + S / 2, top + .28, tr("annual"), 11.5, weight="bold")
    if step == 4:
        text(ax, X0, 1.5, r"$\overline{X}_y=\frac{1}{12}\sum_{m=1}^{12} X_{y,m}$", 17, ha="left")
        text(ax, X0 + 4.2, 1.5, tr("by_pixel_year"), 12.5, MUTED, ha="left")
        return fig

    # step 5: each column reduced over every year; step 6: the same over the epoch only
    normal = step == 6
    for m in range(12):
        put(ax, d, "X", (d.mean if normal else d.all_mean)[m], col(m), YM, S)
        put(ax, d, "S", (d.std if normal else d.all_std)[m], col(m), YS, S)
    xs = col(d.m)
    b0, b1 = (lo, hi) if normal else (ROWS[0] - .035, top + .035)
    frame(ax, xs - .035, b0, S + .07, b1 - b0, lw=2.8, zorder=5)
    wire(ax, (xs + S / 2, ROWS[0] - .06), (xs + S / 2, YM + S + .04))
    text(ax, xs + S / 2 - .15, (ROWS[0] + YM + S) / 2, tr("reduce_stack", month=months[d.m]), 11.5, ha="right")
    names = [(YM, "normal_mean", "$\\mu_m$"), (YS, "normal_std", "$\\sigma_m$")] if normal else [
        (YM, "monthly_mean", "$\\overline{X}_m$"), (YS, "monthly_std", "$s_m$")]
    for y, key, symbol in names:
        text(ax, X0 - .15, y + S / 2, f"{tr(key)} {symbol}", 11.5, ha="right", weight="bold")
    bar(fig, d, "S", XA, .52, 2.0, tr("std", unit=lec.pick(d.unit)))
    mu, sd, n, over = (r"\mu_m", r"\sigma_m", "N", r"y\in E") if normal else (r"\overline{X}_m", "s_m", "n", "y")
    text(ax, X0, .4, rf"${mu}=\frac{{1}}{{{n}}}\sum_{{{over}}} X_{{y,m}}$"
         rf"$\qquad {sd}=\sqrt{{\frac{{1}}{{{n}-1}}\sum_{{{over}}}(X_{{y,m}}-{mu})^2}}$", 13, ha="left")
    text(ax, 7.2, .42, tr("by_pixel_epoch", n=d.n_epoch) if normal else tr("by_pixel_all", n=d.years.size), 11.5, MUTED, ha="left")
    if not normal:
        return fig

    # step 6: the epoch, and the years that stay outside it
    for k in (0, 4):
        ax.fill([X0, XA + S, XA + S, X0], [ROWS[k], ROWS[k], ROWS[k] + S, ROWS[k] + S], color="white", alpha=.6, lw=0, zorder=3)
    frame(ax, X0 - .07, lo, 11 * P + S + .14, hi - lo, lw=2)
    frame(ax, XA - .07, lo, S + .14, hi - lo, lw=2)
    ax.plot([.55, .45, .45, .55], [hi, hi, lo, lo], color=INK, lw=1.4)
    text(ax, .22, (lo + hi) / 2, tr("epoch_years", n=d.n_epoch), 12, rotation=90)
    put(ax, d, "X", d.ann_mean, XA, YM, S)
    put(ax, d, "S", d.ann_std, XA, YS, S)
    text(ax, XA + S + .12, YM + S / 2, tr("annual_normal") + " $\\mu_a$", 11.5, ha="left")
    text(ax, XA + S + .12, YS + S / 2, tr("annual_std") + " $\\sigma_a$", 11.5, ha="left")
    return fig


# STEPS 7-9: MAP ALGEBRA
# =======================================================================


def algebra_figure(d, step):
    months = tr("months").split()
    mo, unit = months[d.m], lec.pick(d.unit)
    when, normal = f"{mo} {d.target[0]}", tr("month_normal", month=mo)
    A = ("A", d.A[d.t, d.m], "$A = X-\\mu$" if step == 7 else f"$A$ · {when}", tr("a_unit", unit=unit))
    MU = ("X", d.mean[d.m], f"$\\mu$ · {normal}", named(d))
    terms, ops = {
        7: ([("X", d.X[d.t, d.m], f"$X$ · {when}", named(d)), MU, A], "−="),
        8: ([A, MU, ("R", d.R[d.t, d.m], "$R = 100\\,A/\\mu$", tr("r_pct"))], "÷="),
        9: ([A, ("S", d.std[d.m], f"$\\sigma$ · {normal}", tr("std", unit=unit)),
             ("Z", d.Z[d.t, d.m], "$Z = A/\\sigma$", tr("z_sigma"))], "÷="),
    }[step]
    fig, ax = canvas(tr(f"t{step}"), tr(f"s{step}"))
    s, pitch, x0, y = 4.2, 5.2, .7, 3.6
    for k, (key, a, lab, label) in enumerate(terms):
        x = x0 + k * pitch
        put(ax, d, key, a, x, y, s)
        cell_lines(ax, d.n, x, y, s)
        outline(ax, d, x, y, s)
        text(ax, x + s / 2, y + s + .3, lab, 15)
        bar(fig, d, key, x + .35, y - .45, s - .7, label)
        if k < 2:
            text(ax, x + s + (pitch - s) / 2, y + s / 2, ops[k], 32)
    if step == 8:
        text(ax, 8, 1.5, tr("note_r"), 13.5, linespacing=1.6)
    return fig


# STEP 10: SYNTHESIS
# =======================================================================


def synthesis(d):
    months = tr("months").split()
    when = f"{months[d.m]} {d.target[0]}"
    fig, ax = canvas(tr("t10"), tr("s10", name=named(d, False), when=when, e0=d.epoch[0], e1=d.epoch[1]))
    c1, c2, c3, c4 = 1.9, 5.5, 9.1, 12.7                            # uniform column and row pitch
    top_, mid, low = 7.6, 4.9, 2.2
    size, h = 1.9, .95
    node = lambda key, a, x, y, z=2: put(ax, d, key, a, x - h, y - h, size, zorder=z)
    for k, yr in enumerate([d.epoch[1], d.shown[2], d.epoch[0] + 1, d.epoch[0]]):
        o = (1.5 - k) * .14
        node("X", d.X[d.iy[yr], d.m], c1 + o, mid + o, 2 + .2 * k)
        frame(ax, c1 + o - h, mid + o - h, size, size, ec="white", lw=1.5, zorder=2.1 + .2 * k)
    text(ax, c1 - h - .5, mid, tr("all_rasters", month=months[d.m]), 12.5, rotation=90)
    node("X", d.mean[d.m], c2, top_)
    text(ax, c2, top_ + h + .25, tr("syn_mean") + " $\\mu$", 12.5)
    node("X", d.X[d.t, d.m], c2, mid)
    text(ax, c2, mid + h + .25, tr("syn_step") + f" $X$ · {when}", 12.5)
    node("S", d.std[d.m], c2, low)
    text(ax, c2, low - h - .25, tr("syn_std") + " $\\sigma$", 12.5)
    node("A", d.A[d.t, d.m], c3, mid)
    text(ax, c3, mid - h - .25, tr("syn_abs") + "  $A=X-\\mu$", 12.5)
    bar(fig, d, "A", c3 - h, mid - h - .65, size, lec.pick(d.unit))
    node("R", d.R[d.t, d.m], c4, top_)
    bar(fig, d, "R", c4 + h + .2, top_ - h, size, "%", vertical=True)
    text(ax, c4, top_ + h + .25, tr("syn_rel") + "  $R=100\\,A/\\mu$", 12.5)
    node("Z", d.Z[d.t, d.m], c4, low)
    text(ax, c4, low - h - .25, tr("syn_sta") + "  $Z=A/\\sigma$", 12.5)
    bar(fig, d, "Z", c4 + h + .2, low - h, size, "σ", vertical=True)
    top, bot = mid + h + .21, mid - h - .21                         # outer edges of the stack
    wire(ax, (c1, top), (c1, top_), (c2 - h, top_))
    text(ax, (c1 + c2 - h) / 2, top_ + .22, tr("mean"), 12.5)
    wire(ax, (c1, bot), (c1, low), (c2 - h, low))
    text(ax, (c1 + c2 - h) / 2, low + .22, tr("std_op"), 12.5)
    wire(ax, (c2 + h, mid), (c3 - h, mid))                          # X -> A
    wire(ax, (c2 + h, top_), (c4 - h, top_))                        # mu -> R
    wire(ax, (c3, top_), (c3, mid + h))                             # mu -> A
    ax.plot(c3, top_, "o", ms=7, color=INK, zorder=5)
    text(ax, c3 + .15, (top_ + mid + h) / 2, "$-\\,\\mu$", 14, ha="left")
    wire(ax, (c2 + h, low), (c4 - h, low))                          # sigma -> Z
    wire(ax, (c3 + h, mid), (c4, mid), (c4, top_ - h))              # A -> R
    wire(ax, (c3 + h, mid), (c4, mid), (c4, low + h))               # A -> Z
    ax.plot(c4, mid, "o", ms=7, color=INK, zorder=5)
    text(ax, (c3 + h + c4) / 2, mid + .22, "$A$", 14)
    text(ax, c4 - h - .55, top_ + .25, "$\\div\\,\\mu$", 14)
    text(ax, c4 - h - .55, low + .25, "$\\div\\,\\sigma$", 14)
    bar(fig, d, "X", 13.6, mid + .4, 2.0, f"$X$, $\\mu$ ({lec.pick(d.unit)})")
    bar(fig, d, "S", 13.6, mid - .5, 2.0, f"$\\sigma$ ({lec.pick(d.unit)})")
    return fig


# STEPS 11-13: ZONAL SAMPLING
# =======================================================================


def panel(d, fig, x, y, w, h, title, x0=None):
    a = chart(fig, x, y, w, h, title)
    a.set_xlim(x0 or d.years[0], d.years[-1] + 1)
    a.axvspan(d.epoch[0], d.epoch[1] + 1, color="#000000", alpha=.05, lw=0)
    if d.change:
        a.axvline(d.change[0] + (d.change[1] - 1) / 12, color=MUTED, lw=1.2, ls="--", zorder=1)
    return a


def zfill(a, d, st, z):
    a.fill_between(d.time, z, 0, where=z >= 0, interpolate=True, color=st["above"], lw=0)
    a.fill_between(d.time, z, 0, where=z <= 0, interpolate=True, color=st["below"], lw=0)
    a.axhline(0, color=INK, lw=.8)


def sampling(d, st):
    when = f"{tr('months').split()[d.m]} {d.target[0]}"
    fig, ax = canvas(tr("t11"), tr("s11", **said(d)))
    s, k = 3.2, d.t * 12 + d.m
    for y, key, a, unit in [(5.75, "X", d.X[d.t, d.m], lec.pick(d.unit)), (1.25, "Z", d.Z[d.t, d.m], "σ")]:
        put(ax, d, key, a, .5, y, s)
        cell_lines(ax, d.n, .5, y, s, .4)
        pixel_edges(ax, d.mask, .5, y, s)
        outline(ax, d, .5, y, s, lw=.8)
        text(ax, .5 + s / 2, y + s + .22, f"${key}$ · {when}", 13)
        bar(fig, d, key, .8, y - .25, s - .6, unit)
        wire(ax, (.5 + s + .08, y + s / 2), (5.0, y + s / 2))
        text(ax, 4.35, y + s / 2 + .15, tr("zonal_mean"), 11.5, va="bottom")
    a1 = panel(d, fig, 5.7, 5.75, 9.9, s, tr("series_x", **said(d) | dict(name=named(d, False).lower(), unit=lec.pick(d.unit))))
    a1.plot(d.time, d.x.ravel(), color=INK, lw=.9)
    a2 = panel(d, fig, 5.7, 1.25, 9.9, s, tr("series_z", **said(d)))
    zfill(a2, d, st, d.za.ravel())
    for a, v in [(a1, d.x.ravel()[k]), (a2, d.za.ravel()[k])]:
        a.plot(d.time[k], v, "o", ms=9, mfc="none", mec=INK, mew=1.8, clip_on=False, zorder=6)
    text(ax, 15.6, .35, tr("foot_zonal", when=when, **said(d)), 10.5, MUTED, ha="right")
    return fig


def caveat(d, st):
    fig, ax = canvas(tr("t12"), tr("s12"))
    y0, y1 = int(d.years[-1]) - 9, int(d.years[-1])
    a1 = panel(d, fig, .9, 5.1, 14.7, 3.7, tr("legend_ab", y0=y0, y1=y1), x0=y0)
    zfill(a1, d, st, d.za.ravel())
    a1.plot(d.time, d.zb.ravel(), color=INK, lw=1.1)
    a1.set_ylabel(tr("z_sigma"), fontsize=11.5)
    a2 = chart(fig, .9, .85, 3.4, 3.4)
    a2.xaxis.set_major_formatter(a2.yaxis.get_major_formatter())
    lim = np.ceil(max(np.abs(d.za).max(), np.abs(d.zb).max()))
    a2.plot([-lim, lim], [-lim, lim], color=MUTED, lw=1, ls="--", label="1:1")
    a2.scatter(d.za.ravel(), d.zb.ravel(), s=9, color=INK, alpha=.5, lw=0)
    a2.set(xlim=(-lim, lim), ylim=(-lim, lim))
    a2.set_xlabel(tr("axis_a"), fontsize=11.5)
    a2.set_ylabel(tr("axis_b"), fontsize=11.5)
    a2.legend(frameon=False, fontsize=11)
    x = 5.1
    for y, key, formula in [
            (4.15, "head_a", r"$\overline{Z}=\sum_i w_i\,(X_i-\mu_i)\,/\,\sigma_i\qquad \sum_i w_i=1$"),
            (2.85, "head_b", r"$Z_{\overline{X}}=(\overline{X}-\overline{\mu})\,/\,\sigma_{\overline{X}}$"),
            (1.55, "head_why", r"$\sigma^2_{\overline{X}}=\sum_i\sum_j w_i w_j\,\rho_{ij}\,\sigma_i\sigma_j"
                               r"\;\leq\;\left(\sum_i w_i\sigma_i\right)^{2}$")]:
        text(ax, x, y, tr(key), 13.5, ha="left", weight="bold")
        text(ax, x, y - .58, formula, 15, ha="left")
    x = 11.5
    text(ax, x, 4.15, tr("spread"), 13.5, ha="left", weight="bold")
    for dx, key, z in [(2.9, "A", d.za), (3.9, "B", d.zb)]:
        text(ax, x + dx, 3.6, key, 13, ha="right", weight="bold")
        text(ax, x + dx, 3.15, num(spread(d, z), 2), 13, ha="right")
        text(ax, x + dx, 2.7, str(beyond(d, z)), 13, ha="right")
    text(ax, x, 3.15, tr("spread_row"), 13, ha="left")
    text(ax, x, 2.7, tr("beyond_row"), 13, ha="left")
    text(ax, x, 2.05, tr("spread_why"), 12, MUTED, ha="left", linespacing=1.5)
    text(ax, x, 1.05, tr("small_here"), 12.5, ha="left", linespacing=1.5)
    return fig


def larger(d, st):
    """Step 13: the same comparison over larger windows."""
    big = d.wider[-1]
    fig, ax = canvas(tr("t13"), tr("s13"))
    y0, y1 = int(d.years[-1]) - 9, int(d.years[-1])
    a1 = panel(d, fig, .9, 5.1, 14.7, 3.7, tr("legend_wide", side=big["side"], y0=y0, y1=y1), x0=y0)
    zfill(a1, d, st, big["za"].ravel())
    a1.plot(d.time, big["zb"].ravel(), color=INK, lw=1.1)
    a1.set_ylabel(tr("z_sigma"), fontsize=11.5)
    # the windows, over the z-scores of one month
    x, y, s = .9, .95, 3.4
    w, b, e, n = big["bounds"]
    put(ax, d, "Z", big["Z"], x, y, s)
    for k in d.wider[:-1]:
        kw, kb, ke, kn = k["bounds"]
        frame(ax, x + s * (kw - w) / (e - w), y + s * (kb - b) / (n - b), s * (ke - kw) / (e - w), s * (kn - kb) / (n - b), lw=1.6, zorder=5)
    outline(ax, d, x, y, s, lw=1, bounds=big["bounds"])
    bar(fig, d, "Z", x + .3, y - .2, s - .6, "")
    text(ax, x + s / 2, y + s + .17, f"$Z$ · {tr('months').split()[d.m]} {d.target[0]} · {big['side']}° × {big['side']}°", 12)
    # table
    x, cols = 5.1, (3.6, 4.5, 5.9, 6.8, 8.6)
    text(ax, x + (cols[0] + cols[1]) / 2 - .2, 4.2, tr("spread_row"), 12.5)
    text(ax, x + (cols[2] + cols[3]) / 2 - .2, 4.2, tr("beyond_row"), 12.5)
    text(ax, x + cols[4], 4.2, tr("largest_gap"), 12.5, ha="right")
    for c, lab in zip(cols, "ABAB"):
        text(ax, x + c, 3.75, lab, 12.5, ha="right", weight="bold")
    ax.plot([x, x + cols[4]], [3.5, 3.5], color=INK, lw=.9)
    rows = [(said(d)["name"], d.za, d.zb)] + [(tr("window_row", side=k["side"]), k["za"], k["zb"]) for k in d.wider]
    for q, (lab, za, zb) in enumerate(rows):
        yq = 3.2 - .42 * q
        text(ax, x, yq, lab[0].upper() + lab[1:], 13, ha="left")
        for c, v in zip(cols, (num(spread(d, za), 2), num(spread(d, zb), 2), str(beyond(d, za)), str(beyond(d, zb)),
                               num(np.abs(za - zb).max(), 1) + " σ")):
            text(ax, x + c, yq, v, 13, ha="right")
    text(ax, x, .95, tr("why_larger"), 12.5, ha="left", linespacing=1.5)
    return fig


def spread(d, z):
    """Std over the epoch, mean of the 12 calendar months."""
    return z[d.ep].std(0, ddof=1).mean()


def beyond(d, z):
    """Months of the epoch beyond ±2."""
    return int((np.abs(z[d.ep]) > 2).sum())


# WHAT build.py USES
# =======================================================================


def persistent(figs):
    """Every tile of steps 2 to 6 keeps its place in the next one."""
    tiles = [{tuple(np.round(im.get_extent(), 6)) for im in f.axes[0].images} for f in figs]
    assert all(a <= b for a, b in zip(tiles, tiles[1:])), "a tile moved between steps"


def values(d):
    words = {f"Region{k.capitalize()}": v for k, v in said(d).items()}
    z, t, m = d.zonal, d.t, d.m
    cycle = z(d.mean)
    months = tr("months").split()
    water = tr("water_note", min=round(d.min_annual), lost=num(100 * d.lost, 1), **said(d)) if d.water.any() else ""
    big = d.wider[-1]
    return {**words, "Side": big["side"], "SpreadWide": num(spread(d, big["za"]), 2),
            "Gap": num(np.abs(d.za - d.zb).max(), 1), "GapWide": num(np.abs(big["za"] - big["zb"]).max(), 1), **{f"Shown{c}": y for c, y in zip("ABCDE", d.shown)}, "Water": water,
            "Area": f"{d.area_km2:,.0f}".replace(",", "\\,"), "Cells": d.n, "Touched": int(d.mask.sum()),
            "First": int(d.years[0]), "Last": int(d.years[-1]), "EpochA": d.epoch[0], "EpochB": d.epoch[1], "N": d.n_epoch,
            "When": f"{months[m]} {d.target[0]}", "Unit": lec.pick(d.unit), "NAll": d.years.size,
            "X": num(d.x[t, m]), "Mu": num(cycle[m]), "Sd": num(d.x[d.ep][:, m].std(ddof=1), 1),
            "A": num(z(d.A[t, m]), 1, True), "R": num(100 * z(d.A[t, m]) / cycle[m], 0, True),
            "ZA": num(d.za[t, m], 1, True), "ZB": num(d.zb[t, m], 1, True),
            "High": num(cycle.max(), 0), "HighMonth": months[int(cycle.argmax())],
            "Low": num(cycle.min(), 0), "LowMonth": months[int(cycle.argmin())],
            "SdAnnual": num(z(d.ann_std), 1), "SdMonths": num(z(d.std.mean(0)), 1), "SpreadA": num(spread(d, d.za), 2)}


def load(cfg):
    return Data(cfg)


def draw(d, cfg):
    """{file name: figure}, in the current language."""
    st = cfg["style"]
    grid = {"02": grid_figure(d, 2, 1)}
    grid |= {f"03_{n}": grid_figure(d, 3, n) for n in range(2, 6)}              # one more year per slide
    grid |= {f"{k:02d}": grid_figure(d, k) for k in (4, 5, 6)}
    persistent(list(grid.values()))
    figs = {"01": grid_figure(d, 1), **grid, **{f"{k:02d}": algebra_figure(d, k) for k in (7, 8, 9)},
            "10": synthesis(d), "11": sampling(d, st), "12": caveat(d, st), "13": larger(d, st)}
    return {f"step_{n}": f for n, f in figs.items()}
