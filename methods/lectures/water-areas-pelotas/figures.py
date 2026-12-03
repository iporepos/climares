"""
figures.py
----------
Data and figures of the lecture: drought hazard over the Water Provision Area (WPA) of one city, with
real data (the mockup is ../water-areas). Intakes, catchments and population from Atlas Águas, gridded
monthly rainfall, streamflow of ANA gauges. Eight figures. Run through build.py.

The rule tested is: a month has low flow when it is in the low-flow season and SPI-k < tau. Season, k and
tau are learned on the calibration years of one or more gauges, and judged on the years after them.
"""

import sqlite3
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from matplotlib.colors import ListedColormap, Normalize
from matplotlib.patches import Rectangle
from matplotlib.patheffects import withStroke
from matplotlib.ticker import FuncFormatter
from rasterio.windows import from_bounds
from scipy import stats
from shapely.geometry import box

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import lecture as lec  # noqa: E402
from lecture import H, INK, MUTED, W, canvas, chart, colorbar, num, text, tr, wire  # noqa: E402

LIGHT, DARK, TARGET, DRY, WATER = "#9ecae1", "#3182bd", "#fdbf6f", "#c0392b", "#2166ac"
LAND, SEA, RIVER = "#f1f0ec", "#d6e4ef", "#9dbfd9"
HALO = [withStroke(linewidth=3, foreground="white")]
SPI_LIMIT = 4.5                                                      # beyond it the gamma tail means nothing


# STATISTICS
# =======================================================================


def runs(flag):
    """Length of each event: consecutive months below the threshold."""
    d = np.diff(np.r_[0, np.asarray(flag).astype(int), 0])
    return np.flatnonzero(d == -1) - np.flatnonzero(d == 1)


def skill(obs, sim):
    """Detected share, false-alarm ratio and critical success index."""
    hit, miss, false = (obs & sim).sum(), (obs & ~sim).sum(), (~obs & sim).sum()
    return hit / max(hit + miss, 1), false / max(hit + false, 1), hit / max(hit + miss + false, 1)


def accumulate(p, k):
    out = np.full(p.size, np.nan)
    out[k - 1:] = np.convolve(p, np.ones(k), "valid")
    return out


def low_season(counts, share):
    """Shortest run of calendar months (0-11, may cross December) that holds `share` of the counts."""
    for n in range(1, 13):
        held = [counts[(np.arange(n) + a) % 12].sum() for a in range(12)]
        if max(held) >= share * counts.sum():
            return (np.arange(n) + int(np.argmax(held))) % 12


# DATA
# =======================================================================


class Data:
    def __init__(self, cfg):
        self.cfg = cfg
        self.files = {k: v.replace("{warehouse}", cfg["paths"]["warehouse"]) if isinstance(v, str)
                      else {**v, "path": v["path"].replace("{warehouse}", cfg["paths"]["warehouse"])}
                      for k, v in cfg["data"].items()}
        t, ind, cal = cfg["time"], cfg["indicators"], cfg["calibration"]
        self.y0, self.y1 = t["years"]
        self.epoch, self.cal_end = t["epoch"], t["calibration_end"]
        self.years = np.repeat(np.arange(self.y0, self.y1 + 1), 12)
        self.n = self.years.size
        self.month = np.tile(np.arange(12), self.n // 12)
        self.time = self.y0 + (np.arange(self.n) + .5) / 12
        self.in_epoch = (self.years >= self.epoch[0]) & (self.years <= self.epoch[1])
        self.k0, self.u0, self.windows = ind["window"], ind["threshold"], cal["windows"]
        self.exceed = round(100 * cal["exceedance"])
        a, b, step = cal["thresholds"]
        self.taus = np.round(np.arange(a, b + step / 2, step), 2)

        self.read_areas()
        self.read_rain()
        self.read_flow()
        self.learn_all()

    # ---- areas

    def read_areas(self):
        db, crs = self.files["atlas"], self.files["crs_area"]
        self.intakes, self.gauges = self.cfg["intakes"], self.cfg["gauges"]
        city = self.cfg["city"]
        def clean(g):
            g = g.to_crs(crs)
            return g.set_geometry(g.make_valid())
        catch = clean(gpd.read_file(db, layer="catchments", where="intake_code IN ({})".format(
            ",".join(f"'{i['code']}'" for i in self.intakes)))).set_index("intake_code")
        self.catch = {i["name"]: catch.geometry[i["code"]] for i in self.intakes}
        pts = gpd.read_file(db, layer="intakes", where="intake_code IN ({})".format(
            ",".join(f"'{i['code']}'" for i in self.intakes))).to_crs(crs).set_index("intake_code").centroid
        self.points = {i["name"]: pts[i["code"]] for i in self.intakes}
        wpa = clean(gpd.read_file(db, layer="provisioning_areas", where=f"municipio_code IN ('{city['code']}','{city['compare_code']}')"))
        wpa = wpa.set_index("municipio_code").geometry
        # the plain union keeps slivers where the edges of neighbours do not match; the layer has them closed
        self.union, self.wpa = gpd.GeoSeries(list(self.catch.values()), crs=crs).union_all(), wpa[city["code"]]
        if self.union.symmetric_difference(self.wpa).area > .01 * self.wpa.area:
            raise SystemExit("the catchments of [[intakes]] do not add up to the provisioning area of the city")
        self.compare = wpa[city["compare_code"]]
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        pop = pd.read_sql("SELECT s.source_name, SUM(p.assigned_population_urban_2020) AS n FROM systems_supply s "
                          "JOIN systems_supply_population p ON p.supply_id = s.supply_id WHERE s.municipio_code = ? "
                          "GROUP BY s.source_name", con, params=(city["code"],)).set_index("source_name").n
        con.close()
        self.people = {i["name"]: float(pop[i["sources"]].sum()) for i in self.intakes}
        if not np.isclose(sum(self.people.values()), pop.sum()):
            raise SystemExit("[[intakes]] sources leave out some of the population of the city")

        f = self.files["gauge_catchments"]
        ids = gpd.read_file(f, layer="sites", ignore_geometry=True)
        ids = ids[ids.reference_db == "ana"].drop_duplicates("reference_no")
        ids = ids.set_index(ids.reference_no.astype(str)).name
        want = [ids[g["code"]] for g in self.gauges]
        poly = clean(gpd.read_file(f, layer="catchments", where="name IN ({})".format(",".join(f"'{w}'" for w in want)))).set_index("name")
        codes = [g["code"] for g in self.gauges]
        self.gcatch = {c: poly.geometry[w] for c, w in zip(codes, want)}
        self.dams = {c: int(poly.no_dams[w]) for c, w in zip(codes, want)}
        site = gpd.read_file(self.files["streamflow"], layer="sites", where="name IN ({})".format(",".join(f"'{c}'" for c in codes)))
        self.gpoints = site.to_crs(crs).set_index("name").geometry
        self.relation = {}
        for c, g in self.gcatch.items():
            shared = {n: g.intersection(a).area for n, a in self.catch.items()}
            up = [n for n, s in shared.items() if s > .9 * g.area]
            down = [n for n, s in shared.items() if s > .9 * self.catch[n].area]
            near = g.distance(self.wpa) / 1000 <= self.cfg["calibration"]["neighbour_km"]
            self.relation[c] = ("upstream", up[0]) if up else ("downstream", down[0]) if down else ("neighbour" if near else "distant", "")

    # ---- rainfall

    def read_rain(self):
        """Monthly rainfall of every area: mean of the cells weighted by the area they share with it."""
        areas = {"wpa": self.wpa, "compare": self.compare, **self.catch, **self.gcatch}
        crs = self.files["crs_area"]
        path = lambda i: self.files["rainfall"].format(year=self.years[i], month=f"{self.month[i] + 1:02d}")
        b = gpd.GeoSeries(list(areas.values()), crs=crs).to_crs(4326).total_bounds + np.array([-.2, -.2, .2, .2])
        with rasterio.open(path(0)) as src:
            win = from_bounds(*b, src.transform).round_offsets().round_lengths()
            tf, nodata = src.window_transform(win), src.nodata
        stack = []
        for i in range(self.n):
            with rasterio.open(path(i)) as src:
                stack.append(src.read(1, window=win))
        rain = np.stack(stack).astype(float)
        rain[rain == nodata] = np.nan
        ny, nx = rain.shape[1:]
        cells = gpd.GeoSeries([box(tf.c + i * tf.a, tf.f + (j + 1) * tf.e, tf.c + (i + 1) * tf.a, tf.f + j * tf.e)
                               for j in range(ny) for i in range(nx)], crs=4326).to_crs(crs)
        rain = rain.reshape(self.n, -1)
        self.rain, self.weights = {}, {}
        for key, a in areas.items():
            w = np.zeros(len(cells))
            hit = cells.sindex.query(a, predicate="intersects")
            w[hit] = cells.iloc[hit].intersection(a).area
            use = w > 0
            w /= w.sum()
            self.weights[key] = w
            self.rain[key] = rain[:, use] @ w[use]
            if not np.isfinite(self.rain[key]).all():
                raise SystemExit(f"rainfall has gaps over {key}")
        y, m = self.cfg["rain"]["month"]
        self.at = int((y - self.y0) * 12 + m - 1)
        self.cells = gpd.GeoDataFrame({"rain": rain[self.at], "weight": self.weights["wpa"]}, geometry=cells)
        self.spi = {(key, k): self.index(p, k) for key, p in self.rain.items() for k in {*self.windows, self.k0}}

        codes = self.cfg["rain"]["check"]
        obs = np.stack([self.monthly(self.files["stations"], "ppt_daily_ana", c, "sum") for c in codes])
        count = np.isfinite(obs).sum(0)
        self.obs = np.where(count >= 2, np.nansum(obs, 0) / np.maximum(count, 1), np.nan)
        ok = np.isfinite(self.obs)
        self.rain_months, self.rain_r = int(ok.sum()), np.corrcoef(self.obs[ok], self.rain["wpa"][ok])[0, 1]
        self.rain_bias = 100 * (self.rain["wpa"][ok].sum() / self.obs[ok].sum() - 1)

    def index(self, p, k):
        """Gamma SPI-k, fitted per calendar month on the epoch."""
        acc = accumulate(p, k)
        out = np.full(self.n, np.nan)
        for m in range(12):
            idx = np.arange(m, self.n, 12)
            z = stats.norm.ppf(stats.gamma.cdf(acc[idx], *self.gamma(acc, m)))
            out[idx] = np.clip(z, -SPI_LIMIT, SPI_LIMIT)
        return out

    def gamma(self, acc, m):
        idx = np.arange(m, self.n, 12)
        ref = acc[idx][self.in_epoch[idx] & np.isfinite(acc[idx])]
        assert (ref > 0).all(), "a zero total in the epoch needs a mixed distribution"
        a, loc, b = stats.gamma.fit(ref, floc=0)
        return a, loc, b

    def monthly(self, db, column, code, how):
        """Monthly mean or sum of a daily ANA series (revised values, raw where there are none)."""
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        d = pd.read_sql(f"SELECT datetime, COALESCE({column}_revised, {column}_raw) AS v FROM records WHERE site_id = "
                        "(SELECT id FROM sites WHERE name = ?)", con, params=(code,)).dropna()
        con.close()
        g = d.v.groupby(pd.to_datetime(d.datetime, unit="s").dt.to_period("M"))
        out = g.agg(how)[g.count() >= self.cfg["time"]["min_days"]]
        return out.reindex(pd.period_range(f"{self.y0}-01", periods=self.n, freq="M")).to_numpy()

    # ---- streamflow and rules

    def read_flow(self):
        first = max(self.windows) - 1                                # same months for every window
        self.q, self.qlow, self.low, self.cal, self.val = {}, {}, {}, {}, {}
        for c in self.gcatch:
            q = self.monthly(self.files["streamflow"], "q_daily_ana", c, "mean")
            ok = np.isfinite(q) & (np.arange(self.n) >= first)
            self.q[c] = q
            self.cal[c], self.val[c] = ok & (self.years <= self.cal_end), ok & (self.years > self.cal_end)
            self.qlow[c] = np.quantile(q[self.cal[c]], 1 - self.cfg["calibration"]["exceedance"])
            self.low[c] = np.nan_to_num(q, nan=np.inf) < self.qlow[c]
        self.counts = {c: np.bincount(self.month[self.low[c] & self.cal[c]], minlength=12) for c in self.gcatch}
        self.dry = {c: np.bincount(self.month[(self.spi[c, self.k0] < self.u0) & self.cal[c]], minlength=12) for c in self.gcatch}

    def flag(self, key, rule):
        """Months that a rule (season, window, threshold) calls low flow, with the SPI of one area."""
        season, k, tau = rule
        return np.isin(self.month, season) & (np.nan_to_num(self.spi[key, k], nan=9) < tau)

    def grid(self, codes, season):
        """Mean calibration CSI over the gauges: {window: value per threshold}."""
        return {k: np.mean([[skill(self.low[c][self.cal[c]], self.flag(c, (season, k, u))[self.cal[c]])[2] for u in self.taus]
                            for c in codes], axis=0) for k in self.windows}

    def learn(self, codes, seasonal=True):
        """Season, window and threshold with the best mean CSI over the calibration years of the gauges."""
        season = low_season(sum(self.counts[c] for c in codes), self.cfg["calibration"]["season_share"]) if seasonal else np.arange(12)
        csi = self.grid(codes, season)
        k = max(self.windows, key=lambda w: csi[w].max())
        return season, k, float(self.taus[np.argmax(csi[k])])

    def score(self, c, rule):
        v = self.val[c]
        return skill(self.low[c][v], self.flag(c, rule)[v])

    def learn_all(self):
        codes, year = list(self.gcatch), np.arange(12)
        self.main = codes[0]
        self.rule = self.learn([self.main])
        self.rule_spi = self.learn([self.main], seasonal=False)
        self.fixed = (year, self.k0, self.u0)
        self.season_only = (self.rule[0], self.k0, 99.)
        self.curves = self.grid([self.main], self.rule[0])
        self.scores = {"calibrated": self.score(self.main, self.rule), "spi_only": self.score(self.main, self.rule_spi),
                       "season_only": self.score(self.main, self.season_only), "fixed": self.score(self.main, self.fixed)}
        self.loo = {}
        for c in codes:
            rule = self.learn([o for o in codes if o != c])
            self.loo[c] = {"rule": rule, "transferred": self.score(c, rule), "season_only": self.score(c, (rule[0], self.k0, 99.)),
                           "fixed": self.score(c, self.fixed)}
        self.final = self.learn(codes)
        self.out = {n: self.flag(n, self.final) for n in self.catch}


# MAPS
# =======================================================================


class Map:
    """Map axes placed in inches, window centred on an area; layers in the map CRS."""

    def __init__(self, fig, d, x, y, w, h, bounds, rivers=0.):
        self.d = d
        self.ax = fig.add_axes([x / W, y / H, w / W, h / H], zorder=1)
        x0, y0, x1, y1 = bounds
        s = max((x1 - x0) / w, (y1 - y0) / h)                        # metres per inch
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        self.window = (cx - s * w / 2, cy - s * h / 2, cx + s * w / 2, cy + s * h / 2)
        self.ax.set(xlim=self.window[::2], ylim=self.window[1::2], xticks=[], yticks=[], facecolor=SEA)
        for sp in self.ax.spines.values():
            sp.set(color=MUTED, lw=.8)
        self.layer("land", fc=LAND, ec="none", zorder=0)
        self.layer("water", fc=SEA, ec="none", zorder=.6)
        if rivers:
            self.layer("rivers", min_flow=rivers, color=RIVER, lw=.8, zorder=.7)
        self.scale(s * w)

    def layer(self, key, min_flow=None, **style):
        f = self.d.files[key]
        b = gpd.GeoSeries([box(*self.window)], crs=self.d.files["crs_map"])
        g = gpd.read_file(f["path"], layer=f.get("layer"), bbox=b)
        if min_flow:
            g = g[g.DIS_AV_CMS >= min_flow]
        if len(g):
            self.plot(g.to_crs(self.d.files["crs_map"]), **style)

    def plot(self, g, **style):
        g.plot(ax=self.ax, aspect=None, **style)
        self.ax.set(xlabel="", ylabel="")                            # geopandas writes the names of the CRS axes

    def shape(self, geom, **style):
        g = gpd.GeoSeries([geom], crs=self.d.files["crs_area"]).to_crs(self.d.files["crs_map"])
        self.plot(g, **style)

    def xy(self, point):
        p = gpd.GeoSeries([point], crs=self.d.files["crs_area"]).to_crs(self.d.files["crs_map"]).iloc[0]
        return p.x, p.y

    def mark(self, point, label, offset, gauge=False, size=12):
        x, y = self.xy(point)
        self.ax.plot(x, y, "^" if gauge else "o", ms=10 if gauge else 9, mfc=INK if gauge else "white", mec="white" if gauge else INK,
                     mew=1 if gauge else 1.8, zorder=6)
        if label:
            self.ax.text(x + offset[0] * 1e3, y + offset[1] * 1e3, label, fontsize=size, color=INK, zorder=7, path_effects=HALO,
                         ha="center" if gauge else "left", va="center", weight="bold" if gauge else "normal")

    def scale(self, width):
        """Scale bar at the lower left, a round length near a fifth of the width, with ticks up."""
        km = next(v for v in (200, 100, 50, 20, 10, 5, 2, 1) if v * 1e3 <= .25 * width)
        x0, y0, x1, y1 = self.window
        x, y, t = x0 + .03 * width, y0 + .03 * width, .012 * width
        self.ax.plot([x, x, x + km * 1e3, x + km * 1e3], [y + t, y, y, y + t], color=INK, lw=1.4, zorder=8)
        self.ax.text(x + km * 1e3 + .015 * width, y + t / 2, f"{km} km", fontsize=10.5, color=INK, va="center", zorder=8, path_effects=HALO)


def bounds(d, geoms, margin):
    b = gpd.GeoSeries(list(geoms), crs=d.files["crs_area"]).to_crs(d.files["crs_map"]).total_bounds
    return b + np.array([-1, -1, 1, 1]) * margin * 1e3


def thousands(v):
    return f"{v:,.0f}".replace(",", " ")


def mp_color(v):
    return plt.get_cmap("YlGnBu")(v)


def percent(v):
    return f"{num(100 * v, 0)} %"


def months(i):
    return tr("month_names").split()[i]


def season_text(season):
    return f"{months(season[0])}–{months(season[-1])}"


def rule_text(rule):
    return f"SPI-{rule[1]} < {num(rule[2])}"


def table(ax, x, y, cols, rows, size=12.5, step=.43, head=None):
    """Text table: cols = [(title, x offset, alignment)], rows of texts; `head`: height of the titles row."""
    for title, dx, ha in cols:
        text(ax, x + dx, y, title, size - .5, MUTED, ha=ha, va="baseline", linespacing=1.25)
    for k, row in enumerate(rows):
        for (_, dx, ha), s in zip(cols, row):
            bold = s.startswith("*")
            text(ax, x + dx, y - .28 - step * k, s.lstrip("*"), size, ha=ha, weight="bold" if bold else "normal")


# FIGURES
# =======================================================================


def area_of(g):
    return g.area / 1e6


def topology(d):
    fig, ax = canvas(tr("t1", city=d.cfg["city"]["name"]), tr("s1"))
    b = bounds(d, [d.wpa], 4)
    nested = {n for n, g in d.catch.items() for m, o in d.catch.items() if n != m and g.intersection(o).area > .9 * g.area}
    left = Map(fig, d, .4, 3.55, 6.9, 5.6, b, rivers=.3)
    for n in sorted(d.catch, key=lambda n: -d.catch[n].area):
        left.shape(d.catch[n], fc=DARK if n in nested else LIGHT, ec=INK, lw=1.2, alpha=1, zorder=2 + (n in nested))
    for i in d.intakes:
        left.mark(d.points[i["name"]], i["name"], i["label"])
    right = Map(fig, d, 8.7, 3.55, 6.9, 5.6, b, rivers=.3)
    right.shape(d.wpa, fc=TARGET, ec=INK, lw=2.2, zorder=2)
    for i in d.intakes:
        right.mark(d.points[i["name"]], "", (0, 0))
    wire(ax, (7.42, 6.3), (8.58, 6.3))
    text(ax, 8, 6.55, tr("dissolve"), 12.5)
    total, union, wpa = sum(area_of(g) for g in d.catch.values()), area_of(d.union), area_of(d.wpa)
    people = sum(d.people.values())
    rows = [[n, tr("nested") if n in nested else tr("separate"), num(area_of(d.catch[n])), thousands(d.people[n]),
             percent(d.people[n] / people)] for n in d.catch]
    table(ax, .4, 2.95, [(tr("catchment"), 0, "left"), (tr("position"), 2.5, "left"), ("km²", 5.3, "right"),
                         (tr("people"), 7.4, "right"), (tr("share"), 8.6, "right")], rows, step=.41)
    text(ax, 10.2, 2.67, tr("sum", a=num(total)), 13.5, ha="left")
    text(ax, 10.2, 2.22, tr("overlap", a=num(total - union)), 13.5, ha="left")
    text(ax, 10.2, 1.77, tr("gaps", a=num(wpa - union)), 13.5, ha="left")
    text(ax, 10.2, 1.32, tr("wpa", a=num(wpa)), 13.5, ha="left", weight="bold")
    text(ax, .4, .55, tr("foot1"), 11, MUTED, ha="left")
    return fig


def rainfall(d):
    y, m = d.cfg["rain"]["month"]
    when = f"{months(m - 1)} {y}"
    fig, ax = canvas(tr("t2"), tr("s2", k=d.k0))
    mp = Map(fig, d, .4, 2.35, 6.9, 6.4, bounds(d, [d.wpa], 3))
    cells = d.cells.to_crs(d.files["crs_map"])
    cells = cells[cells.intersects(box(*mp.window))]
    norm = Normalize(0, np.ceil(cells.rain.max() / 10) * 10)
    mp.plot(cells, column="rain", cmap="YlGnBu", norm=norm, ec="white", lw=.5, zorder=1)
    mp.shape(d.wpa, fc="none", ec=INK, lw=2.2, zorder=3)
    for c in cells[cells.weight >= .0005].itertuples():
        p = c.geometry.centroid
        dark = norm(c.rain) > .6
        mp.ax.text(p.x, p.y, num(100 * c.weight), fontsize=8.5, ha="center", va="center", color="white" if dark else INK, zorder=4,
                   path_effects=[withStroke(linewidth=2, foreground=mp_color(norm(c.rain)))])
    text(ax, .4, 9.02, tr("cells", when=when), 12.5, ha="left")
    colorbar(fig, .4, 1.75, 4.2, "YlGnBu", norm, tr("rain_unit"))
    text(ax, 5.0, 1.8, tr("weights", n=int((d.weights["wpa"] > 0).sum())), 11.5, ha="left", va="center", linespacing=1.4)
    text(ax, 5.0, 1.2, tr("zonal", v=num(d.rain["wpa"][d.at], 0)), 13, ha="left", weight="bold")

    x, w = 8.9, 6.7
    span = slice(d.at - 18, d.at + 7)
    a = chart(fig, x, 6.95, w, 1.85, tr("monthly_rain"))
    last = np.arange(d.n)[span]
    used = (last > d.at - d.k0) & (last <= d.at)
    a.bar(d.time[span], d.rain["wpa"][span], width=.07, color=np.where(used, DRY, LIGHT))
    a.xaxis.set_major_locator(plt.MultipleLocator(1))
    a.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}"))
    acc = accumulate(d.rain["wpa"], d.k0)
    ga = d.gamma(acc, m - 1)
    v = acc[d.at]
    prob = stats.gamma.cdf(v, *ga)
    idx = np.arange(m - 1, d.n, 12)
    ref = np.sort(acc[idx][d.in_epoch[idx] & np.isfinite(acc[idx])])
    g = chart(fig, x, 4.0, w, 2.05, tr("gamma", k=d.k0, m=months(m - 1), e0=d.epoch[0], e1=d.epoch[1]))
    xs = np.linspace(0, ref.max() * 1.05, 300)
    g.plot(ref, (np.arange(ref.size) + .5) / ref.size, "o", ms=4.5, color=MUTED)
    g.plot(xs, stats.gamma.cdf(xs, *ga), color=INK, lw=1.4)
    g.plot([v, v, 0], [0, prob, prob], color=DRY, lw=1.2, ls="--")
    g.plot(v, prob, "o", ms=9, mfc="none", mec=DRY, mew=2)
    g.set(xlim=(0, xs[-1]), ylim=(0, 1.02))
    g.text(.97, .12, tr("gamma_read", v=num(v, 0), p=num(100 * prob), z=num(d.spi["wpa", d.k0][d.at]), k=d.k0),
           transform=g.transAxes, ha="right", fontsize=12.5, color=DRY)
    s = chart(fig, x, 1.2, w, 1.95, tr("spi_series", k=d.k0))
    z = d.spi["wpa", d.k0]
    s.plot(d.time, z, color=INK, lw=.8)
    s.axhline(0, color=MUTED, lw=.6)
    s.axvspan(d.epoch[0], d.epoch[1] + 1, color="#000000", alpha=.05, lw=0)
    s.plot(d.time[d.at], z[d.at], "o", ms=9, mfc="none", mec=DRY, mew=2)
    s.set(xlim=(d.y0, d.y1 + 1), ylim=(-SPI_LIMIT, 3.8))
    return fig


def indicators(d):
    u, city = num(d.u0), d.cfg["city"]
    fig, ax = canvas(tr("t3"), tr("s3", k=d.k0, u=u))
    for y, key, name, g in ((5.7, "wpa", city["name"], d.wpa), (1.85, "compare", city["compare_name"], d.compare)):
        z = d.spi[key, d.k0]
        a = chart(fig, .9, y, 9.6, 2.9, tr("wpa_of", city=name, a=num(area_of(g), 0)))
        a.plot(d.time, z, color=INK, lw=.8)
        a.fill_between(d.time, z, d.u0, where=z < d.u0, interpolate=True, color=DRY, lw=0)
        a.axhline(d.u0, color=DRY, lw=1, ls="--")
        a.axhline(0, color=MUTED, lw=.6)
        a.axvspan(d.epoch[0], d.epoch[1] + 1, color="#000000", alpha=.05, lw=0)
        a.set(xlim=(d.y0, d.y1 + 1), ylim=(-SPI_LIMIT, 3.8))
        a.set_ylabel(f"SPI-{d.k0}", fontsize=11.5)
        cols = [(d.in_epoch, f"{d.epoch[0]}–{d.epoch[1]}"), (d.years > d.epoch[1], f"{d.epoch[1] + 1}–{d.y1}")]
        rows = [[tr(k)] for k in ("frequency", "events", "mean_duration", "longest")]
        for sel, _ in cols:
            bad = np.nan_to_num(z[sel], nan=9) < d.u0
            r = runs(bad)
            for row, s in zip(rows, (f"{num(100 * bad.mean())} %", str(r.size), f"{num(r.mean() if r.size else 0)} {tr('mo')}",
                                     f"{r.max() if r.size else 0} {tr('mo')}")):
                row.append(s)
        table(ax, 11.0, y + 2.3, [("", 0, "left"), (cols[0][1], 3.1, "right"), (cols[1][1], 4.6, "right")], rows)
    text(ax, .9, .75, tr("note3", u=u, p=num(100 * stats.norm.cdf(d.u0))), 12.5, ha="left", linespacing=1.5)
    return fig


def gauges(d):
    fig, ax = canvas(tr("t4"), tr("s4"))
    near = [c for c in d.gcatch if d.relation[c][0] in ("upstream", "downstream")]
    views = [(Map(fig, d, .4, 4.15, 6.9, 4.9, bounds(d, [d.wpa, *(d.gcatch[c] for c in near)], 2.5), rivers=.3), near),
             (Map(fig, d, 8.7, 4.15, 6.9, 4.9, bounds(d, [d.wpa, *d.gcatch.values()], 8), rivers=20), [c for c in d.gcatch if c not in near])]
    for j, (mp, own) in enumerate(views):
        mp.shape(d.wpa, fc=TARGET, ec=INK, lw=1, zorder=2)
        for k, g in enumerate(d.gauges, 1):
            if g["code"] in own:
                mp.shape(d.gcatch[g["code"]], fc="none", ec=INK, lw=1.6, ls="--", zorder=4)
                mp.mark(d.gpoints[g["code"]], str(k), g["label"], gauge=True, size=15)
        if j == 0:
            for i in d.intakes:
                mp.mark(d.points[i["name"]], "", (0, 0))
    rows = []
    for k, g in enumerate(d.gauges, 1):
        c = g["code"]
        a = area_of(d.gcatch[c])
        ok = np.isfinite(d.q[c])
        rel, name = d.relation[c]
        rows.append([f"*{k}", f"{g['river']}, {g['name']}", tr(rel, name=name), thousands(a), thousands(d.rain[c].mean() * 12),
                     num(1e3 * d.qlow[c] / a), str(d.dams[c]), str(int(ok.sum()))])
    table(ax, .4, 3.4, [("", 0, "left"), (tr("gauge"), .4, "left"), (tr("relation"), 5.1, "left"), ("km²", 10.2, "right"),
                        (tr("rain_year"), 11.6, "right"), (tr("yield", q=d.exceed), 13.1, "right"), (tr("dams"), 14.2, "right"),
                        (tr("months_data"), 15.2, "right")], rows, step=.39)
    text(ax, .4, .42, tr("foot4"), 11, MUTED, ha="left")
    return fig


def seasons(d):
    q, c, g = d.exceed, d.main, d.gauges[0]
    fig, ax = canvas(tr("t5"), tr("s5", q=q))
    a = chart(fig, .9, 6.1, 14.7, 2.6, tr("flow", river=g["river"], name=g["name"], q=q, v=num(d.qlow[c]), c0=d.y0, c1=d.cal_end))
    a.plot(d.time, d.q[c], color=WATER, lw=.9)
    a.fill_between(d.time, d.q[c], d.qlow[c], where=d.low[c], interpolate=True, color=DRY, lw=0)
    a.axhline(d.qlow[c], color=DRY, ls="--", lw=1)
    a.axvline(d.cal_end + 1, color=INK, lw=1.2)
    a.set_yscale("log")
    a.yaxis.set_major_formatter(FuncFormatter(lec.tick))
    a.yaxis.set_minor_formatter(FuncFormatter(lambda *_: ""))
    a.set_xlim(d.y0, d.y1 + 1)
    top_q = np.nanmax(d.q[c]) * 1.9
    a.set_ylim(top=top_q * 1.5)
    a.text(d.cal_end + .8, top_q / 1.2, tr("calibration"), ha="right", fontsize=11.5)
    a.text(d.cal_end + 1.2, top_q / 1.2, tr("validation"), fontsize=11.5)
    season = d.final[0]
    order = (np.arange(12) + season[-1] + 1) % 12                    # the season at the right, in one piece
    s0 = int(np.flatnonzero(order == season[0])[0])
    top = max(sum(d.counts.values()).max(), sum(d.dry.values()).max())
    for x, counts, title, color in ((.9, d.counts, tr("low_by_month", q=q), WATER), (8.7, d.dry, tr("dry_by_month", k=d.k0, u=num(d.u0)), MUTED)):
        b = chart(fig, x, 2.1, 6.9, 2.8, title)
        total = sum(counts.values())
        b.axvspan(s0 - .5, s0 + season.size - .5, color=TARGET, alpha=.35, lw=0)
        b.bar(np.arange(12), total[order], color=color, width=.75)
        b.set_xticks(np.arange(12), [months(i) for i in order])
        b.set(ylim=(0, top * 1.08), xlim=(-.6, 11.6))
        b.text(s0 + season.size / 2 - .5, -.27, tr("in_season", p=percent(total[season].sum() / total.sum()), s=season_text(season)),
               transform=b.get_xaxis_transform(), ha="center", fontsize=12.5)
    text(ax, .9, .75, tr("note5"), 13, ha="left")
    return fig


def calibration(d):
    c, (season, k, tau) = d.main, d.rule
    c1 = d.cal_end
    fig, ax = canvas(tr("t6"), tr("s6", q=d.exceed, name=d.gauges[0]["name"]))
    z, hit = d.spi[c, k], d.flag(c, d.rule)
    b = chart(fig, .9, 6.35, 14.7, 2.35, tr("spi_cal", k=k, u=num(tau), s=season_text(season)))
    b.plot(d.time, z, color=INK, lw=.8)
    b.axhline(tau, color=DRY, ls="--", lw=1)
    b.vlines(d.time[hit], z[hit], tau, color=DRY, lw=2.2)
    b.set(ylim=(-SPI_LIMIT, 4.4), xlim=(d.y0, d.y1 + 1))
    b.axvline(c1 + 1, color=INK, lw=1.2)
    b.text(c1 + .8, 3.7, tr("calibration"), ha="right", fontsize=11.5)
    b.text(c1 + 1.2, 3.7, tr("validation"), fontsize=11.5)
    # agreement strip: observed and flagged months
    s = chart(fig, .9, 4.55, 14.7, .95, tr("agreement"))
    ok, obs = np.isfinite(d.q[c]), d.low[c]
    s.vlines(d.time[obs & hit], 0, 2, color=INK, lw=2.2)
    s.vlines(d.time[obs & ~hit], 1, 2, color=WATER, lw=2.2)
    s.vlines(d.time[~obs & hit & ok], 0, 1, color=DRY, lw=2.2)
    s.axhline(1, color=MUTED, lw=.5)
    s.axvline(c1 + 1, color=INK, lw=1.2)
    s.set(xlim=(d.y0, d.y1 + 1), ylim=(0, 2), yticks=[.5, 1.5])
    s.set_yticklabels([tr("flagged"), tr("observed")])
    s.tick_params(axis="y", length=0, labelsize=9)
    g = chart(fig, .9, .95, 6.0, 2.55, tr("skill"))
    g.xaxis.set_major_formatter(FuncFormatter(lec.tick))
    for w, color in zip(d.windows, plt.cm.Greys(np.linspace(.3, 1, len(d.windows)))):
        g.plot(d.taus, d.curves[w], color=color, lw=1.6, label=f"SPI-{w}")
    g.plot(tau, d.curves[k].max(), "o", ms=9, mfc="none", mec=DRY, mew=2)
    g.set_ylim(0)
    g.set_xlabel(tr("threshold"), fontsize=11.5)
    g.legend(frameon=False, fontsize=11, loc="center left", bbox_to_anchor=(1, .5))
    x = 9.0
    text(ax, x, 3.5, tr("validation_years", v0=c1 + 1, v1=d.y1), 12.5, ha="left", weight="bold")
    rules = {"calibrated": f"{rule_text(d.rule)}, {season_text(season)}", "spi_only": rule_text(d.rule_spi),
             "season_only": season_text(season), "fixed": rule_text(d.fixed)}
    rows = [[("*" if key == "calibrated" else "") + tr(key), rules[key], percent(v[0]), percent(v[1]), ("*" if key == "calibrated" else "") + num(v[2], 2)]
            for key, v in d.scores.items()]
    table(ax, x, 2.95, [("", 0, "left"), (tr("rule"), 1.75, "left"), (tr("detected"), 4.75, "right"), (tr("false_alarms"), 5.85, "right"),
                        ("CSI", 6.6, "right")], rows, size=12, step=.45)
    return fig


def transfer(d):
    fig, ax = canvas(tr("t7"), tr("s7"))
    n = len(d.gauges)
    a = chart(fig, 4.6, 2.3, 5.0, 6.0, "")
    a.set(ylim=(n - .5, -.5), xlim=(0, .6), yticks=[])
    a.spines["left"].set_visible(False)
    a.xaxis.set_major_formatter(FuncFormatter(lec.tick))
    a.set_xlabel(tr("csi_axis", v0=d.cal_end + 1, v1=d.y1), fontsize=11.5)
    a.grid(axis="x", color="#dddddd", lw=.6)
    a.set_axisbelow(True)
    styles = {"fixed": ("s", "white", MUTED), "season_only": ("D", "white", WATER), "transferred": ("o", DRY, DRY)}
    rows = []
    for j, g in enumerate(d.gauges):
        r = d.loo[g["code"]]
        v = [r[k][2] for k in styles]
        a.plot([min(v), max(v)], [j, j], color="#bbbbbb", lw=1.5, zorder=1)
        for key, (mk, fc, ec) in styles.items():
            a.plot(r[key][2], j, mk, ms=11, mfc=fc, mec=ec, mew=2, zorder=3 if key == "transferred" else 2, label=tr(key) if j == 0 else None)
        y = 2.3 + 6 * (n - .5 - j) / n
        text(ax, .4, y + .14, f"{j + 1}  {g['river']}", 13, ha="left", weight="bold")
        text(ax, .66, y - .16, f"{g['name']}, {thousands(area_of(d.gcatch[g['code']]))} km²", 11, MUTED, ha="left")
        s = r["transferred"]
        for x, t, ha in ((10.1, f"{rule_text(r['rule'])}, {season_text(r['rule'][0])}", "left"), (13.9, percent(s[0]), "right"),
                         (15.0, percent(s[1]), "right"), (15.6, num(s[2], 2), "right")):
            text(ax, x, y, t, 12.5, ha=ha)
    for x, t, ha in ((10.1, tr("rule_others"), "left"), (13.9, tr("detected"), "right"), (15.0, tr("false_alarms"), "right"), (15.6, "CSI", "right")):
        text(ax, x, 8.5, t, 12, MUTED, ha=ha)
    a.legend(frameon=False, fontsize=12, loc="lower left", bbox_to_anchor=(-.02, 1.0), ncol=3, columnspacing=1.2, handletextpad=.3)
    text(ax, .4, .8, tr("note7"), 13, ha="left", linespacing=1.5)
    return fig


def result(d):
    season, k, tau = d.final
    fig, ax = canvas(tr("t8", city=d.cfg["city"]["name"]), tr("s8", rule=rule_text(d.final), s=season_text(season)))
    text(ax, 1.3, 1.45, tr("axis8"), 11, MUTED, ha="left")
    people = sum(d.people.values())
    cross = int(season[0] > season[-1])                              # the season is named by the year it ends in
    first = np.arange(d.y0, d.y1 + 1 + cross)
    for j, (name, f) in enumerate(d.out.items()):
        grid = np.full((season.size, first.size), np.nan)
        for r, m in enumerate(season):
            for i, y in enumerate(first):
                yy = y - 1 if cross and m >= season[0] else y
                t = (yy - d.y0) * 12 + m
                if k - 1 <= t < d.n:
                    grid[r, i] = f[t]
        y = 7.15 - 1.72 * j
        a = chart(fig, 1.3, y, 9.0, 1.2, tr("row8", name=name, n=thousands(d.people[name]), p=percent(d.people[name] / people)))
        a.pcolormesh(np.arange(first.size + 1) + d.y0 - .5, np.arange(season.size + 1), grid, cmap=ListedColormap(["#eeeeee", DRY]),
                     vmin=0, vmax=1, ec="white", lw=.6)
        a.invert_yaxis()
        a.set_yticks(np.arange(season.size) + .5, [months(m) for m in season])
        a.tick_params(axis="y", length=0, labelsize=8.5)
        a.tick_params(axis="x", labelsize=10.5, labelbottom=j == len(d.out) - 1)
        r = runs(f)
        for x, s in zip((11.9, 13.1, 14.35, 15.6), (str(int(f.sum())), str(r.size), f"{num(r.mean())}", str(r.max()))):
            text(ax, x, y + .6, s, 14, ha="right")
    for x, key in zip((11.9, 13.1, 14.35, 15.6), ("months", "events", "mean_months", "longest_months")):
        text(ax, x, 8.55, tr(key), 11.5, MUTED, ha="right", va="bottom", linespacing=1.25)
    d.alike = min(np.corrcoef(d.spi[a, k][k - 1:], d.spi[b, k][k - 1:])[0, 1] for a in d.out for b in d.out)
    text(ax, .4, .75, tr("note8", r=num(d.alike, 2)), 13, ha="left", linespacing=1.5)
    return fig


# MAIN
# =======================================================================


def values(d):
    """Numbers of the text pages (\\val... macros)."""
    s, c = d.scores, d.cfg["city"]
    loo = [r["transferred"][2] for r in d.loo.values()]
    beat = lambda key: sum(r["transferred"][2] > r[key][2] for r in d.loo.values())
    wpa, total = area_of(d.wpa), sum(area_of(g) for g in d.catch.values())
    big = max(d.people, key=d.people.get)
    low = int(np.argmin(np.where(np.isfinite(d.obs), d.rain["wpa"], np.inf)))  # driest month of the grid that the gauges measured
    out = {"City": c["name"], "Compare": c["compare_name"], "First": d.y0, "Last": d.y1, "EpochA": d.epoch[0], "EpochB": d.epoch[1],
           "CalEnd": d.cal_end, "ValStart": d.cal_end + 1, "Q": d.exceed, "Wpa": num(wpa), "Sum": num(total),
           "KFixed": d.k0, "TauFixed": num(d.u0), "Season": season_text(d.rule[0]), "SeasonAll": season_text(d.final[0]),
           "Rule": rule_text(d.rule).replace("<", "$<$"), "RuleAll": rule_text(d.final).replace("<", "$<$"),
           "RuleSpi": rule_text(d.rule_spi).replace("<", "$<$"), "Gauges": len(d.gauges), "Stations": len(d.cfg["rain"]["check"]),
           "RainR": num(d.rain_r, 2), "RainBias": num(d.rain_bias, 0, sign=True), "RainMonths": d.rain_months,
           "LooMin": num(min(loo), 2), "LooMax": num(max(loo), 2), "BeatSeason": beat("season_only"), "BeatFixed": beat("fixed"),
           "Big": big, "BigShare": num(100 * d.people[big] / sum(d.people.values()), 0), "DryMonth": f"{months(d.month[low])} {d.years[low]}", "DryGrid": num(d.rain["wpa"][low], 0), "DryObs": num(d.obs[low], 0),
           "Share": num(100 * d.cfg["calibration"]["season_share"], 0), "MinDays": d.cfg["time"]["min_days"]}
    for key, name in (("calibrated", "Cal"), ("spi_only", "Spi"), ("season_only", "Sea"), ("fixed", "Fix")):
        out |= {f"Det{name}": num(100 * s[key][0], 0), f"FA{name}": num(100 * s[key][1], 0), f"CSI{name}": num(s[key][2], 2)}
    return out


def load(cfg):
    return Data(cfg)


def draw(d, cfg):
    """{file name: figure}, in the current language."""
    steps = (topology, rainfall, indicators, gauges, seasons, calibration, transfer, result)
    return {f"wpa_{n:02d}": make(d) for n, make in enumerate(steps, 1)}
