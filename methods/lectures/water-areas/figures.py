"""
figures.py
----------
Synthetic data and figures of the lecture (mockup): drought hazard over Water Provision Areas
(WPA), from the intake catchments to a rule transferred from gauged rivers. Five figures. Run
through build.py.
"""

import sys
from pathlib import Path

import numpy as np
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import lecture as lec  # noqa: E402
from lecture import INK, MUTED, canvas, chart, num, text, tr, wire  # noqa: E402

LIGHT, DARK, TARGET, DRY, WATER = "#9ecae1", "#3182bd", "#fdbf6f", "#c0392b", "#2166ac"


# SYNTHETIC HYDROLOGY
# =======================================================================


def runs(flag):
    """Length of each event: consecutive months below the threshold."""
    d = np.diff(np.r_[0, flag.astype(int), 0])
    return np.flatnonzero(d == -1) - np.flatnonzero(d == 1)


def skill(obs, sim):
    """Detected share, false-alarm ratio and critical success index."""
    hit, miss, false = (obs & sim).sum(), (obs & ~sim).sum(), (~obs & sim).sum()
    return hit / max(hit + miss, 1), false / max(hit + false, 1), hit / max(hit + miss + false, 1)


class Data:
    def __init__(self, cfg):
        t, syn, ind, cal = (cfg[k] for k in ("time", "synthetic", "indicators", "calibration"))
        self.y0, self.y1 = t["years"]
        self.epoch, self.cal_end = t["epoch"], t["calibration_end"]
        years = np.repeat(np.arange(self.y0, self.y1 + 1), 12)
        self.n = years.size
        self.time = self.y0 + (np.arange(self.n) + .5) / 12
        self.in_epoch = (years >= self.epoch[0]) & (years <= self.epoch[1])
        self.in_cal = years <= self.cal_end

        self.k0, self.u0 = ind["window"], ind["threshold"]
        self.cities = {}
        for key in ("city_a", "city_b"):
            z = self.spi(self.rain(**syn[key]), self.k0)
            ok = np.isfinite(z) & self.in_epoch
            bad = ok & (np.nan_to_num(z) < self.u0)
            self.cities[key] = (z, bad.sum() / ok.sum(), runs(bad[self.in_epoch]))

        p = self.rain(**syn["gauged"])
        self.q = self.discharge(p, syn["discharge_seed"])
        self.exceed = round(100 * cal["exceedance"])
        self.qlow = np.quantile(self.q[self.in_cal], 1 - cal["exceedance"])
        self.low = self.q < self.qlow
        self.windows = cal["windows"]
        a, b, step = cal["thresholds"]
        self.taus = np.round(np.arange(a, b + step / 2, step), 2)
        self.index = {k: self.spi(p, k) for k in {*self.windows, self.k0}}
        use = np.arange(self.n) >= max(self.windows) - 1            # same months for every window
        c, v = use & self.in_cal, ~self.in_cal
        self.csi = {k: np.array([skill(self.low[c], self.index[k][c] < u)[2] for u in self.taus]) for k in self.windows}
        self.k = max(self.windows, key=lambda k: self.csi[k].max())
        self.best = int(np.argmax(self.csi[self.k]))
        self.tau = self.taus[self.best]
        self.val = skill(self.low[v], self.index[self.k][v] < self.tau)
        self.ref = skill(self.low[v], self.index[self.k0][v] < self.u0)

    def rain(self, seed, persistence):
        rng = np.random.default_rng(seed)
        e = rng.standard_normal(self.n)
        for k in range(1, self.n):
            e[k] = persistence * e[k - 1] + np.sqrt(1 - persistence ** 2) * e[k]
        mean = 120 + 40 * np.cos(2 * np.pi * np.arange(self.n) / 12)
        return stats.gamma.ppf(stats.norm.cdf(e), a=3, scale=mean / 3)

    def discharge(self, p, seed):
        rng = np.random.default_rng(seed)
        s, q = 300., np.empty(self.n)
        for k in range(self.n):                                     # one linear reservoir
            s += .45 * p[k]
            q[k] = .22 * s * np.exp(rng.normal(0, .12))
            s *= .78
        return q

    def spi(self, p, k):
        """Gamma SPI-k, fitted per calendar month on the epoch."""
        acc = np.full(self.n, np.nan)
        acc[k - 1:] = np.convolve(p, np.ones(k), "valid")
        out = np.full(self.n, np.nan)
        for m in range(12):
            idx = np.arange(m, self.n, 12)
            ref = acc[idx][self.in_epoch[idx] & np.isfinite(acc[idx])]
            a, _, b = stats.gamma.fit(ref, floc=0)
            out[idx] = stats.norm.ppf(stats.gamma.cdf(acc[idx], a, scale=b))
        return out


# CATCHMENTS ON A PIXEL GRID
# =======================================================================


def cells(rows):
    """{row: (first, last column)}, row 0 at the bottom (outlet side)."""
    return {(i, r) for r, (a, b) in rows.items() for i in range(a, b + 1)}


def shape(ax, cs, x, y, c, fc=None, lw=2, ls="-"):
    for i, r in cs:
        if fc:
            ax.add_patch(Rectangle((x + i * c, y + r * c), c, c, fc=fc, ec=fc, lw=.3, zorder=1))
        for (di, dr), (xs, ys) in {(1, 0): ((1, 1), (0, 1)), (-1, 0): ((0, 0), (0, 1)),
                                   (0, 1): ((0, 1), (1, 1)), (0, -1): ((0, 1), (0, 0))}.items():
            if (i + di, r + dr) not in cs:
                ax.plot([x + (i + v) * c for v in xs], [y + (r + v) * c for v in ys], color=INK, lw=lw, ls=ls,
                        zorder=2, solid_capstyle="projecting")


def mark(ax, x, y, gauge=False):
    ax.plot(x, y, "^" if gauge else "o", ms=12 if gauge else 10, mfc=INK if gauge else "white", mec=INK, mew=1.8, zorder=6)


# FIGURES
# =======================================================================


def topology(d):
    fig, ax = canvas(tr("t1"), tr("s1"))
    c = .36
    big = cells({0: (3, 4), 1: (2, 5), 2: (1, 6), 3: (0, 7), 4: (0, 7), 5: (1, 6), 6: (2, 4)})
    left = cells({1: (1, 1), 2: (0, 2), 3: (0, 3), 4: (0, 3), 5: (1, 2)})
    right = cells({0: (6, 6), 1: (5, 7), 2: (5, 8), 3: (5, 8), 4: (6, 7)})
    inner = cells({3: (1, 4), 4: (1, 5), 5: (2, 5), 6: (2, 4)})
    t1 = cells({3: (0, 2), 4: (0, 3), 5: (1, 3), 6: (2, 2)})
    t2 = cells({3: (5, 7), 4: (4, 7), 5: (4, 6), 6: (4, 4)})
    assert inner <= big and t1 <= big and t2 <= big and not t1 & t2 and not left & right
    # catchments, and the intakes at the bottom edge of their outlet cells
    cases = [("single", [(big, LIGHT)], [(4, 0)]),
             ("disjoint", [(left, LIGHT), (right, LIGHT)], [(1.5, 1), (6.5, 0)]),
             ("nested", [(big, LIGHT), (inner, DARK)], [(4, 0), (3, 3)]),
             ("tree", [(big, LIGHT), (t1, DARK), (t2, DARK)], [(4, 0), (1.5, 3), (6.5, 3)])]
    for j, (name, parts, intakes) in enumerate(cases):
        union = set().union(*(cs for cs, _ in parts))
        half = (max(i for i, _ in union) + 1) * c / 2               # centre of the drawing
        x = .5 + j * 3.95
        text(ax, x + half, 8.35, tr(name), 14.5, weight="bold")
        for cs, fc in parts:
            shape(ax, cs, x, 5.1, c, fc=fc, lw=1.2)
        for px, py in intakes:
            mark(ax, x + px * c, 5.1 + py * c)
        wire(ax, (x + half, 4.75), (x + half, 4.1))
        text(ax, x + half + .15, 4.45, tr("dissolve"), 12, ha="left")
        shape(ax, union, x, 1.25, c, fc=TARGET, lw=2.4)
        text(ax, x + half, .85, tr("wpa_one") if len(parts) == 1 else tr("wpa_many", n=len(parts)), 13)
    text(ax, 15.6, .3, tr("foot1"), 11, MUTED, ha="right")
    return fig


def indicators(d):
    u = num(d.u0, 0 if d.u0 == int(d.u0) else 1)
    fig, ax = canvas(tr("t2"), tr("s2", k=d.k0, u=u))
    for y, (key, (z, freq, r)) in zip((5.7, 1.85), d.cities.items()):
        a = chart(fig, .9, y, 11.3, 2.9, tr(key))
        a.plot(d.time, z, color=INK, lw=.8)
        a.fill_between(d.time, z, d.u0, where=z < d.u0, interpolate=True, color=DRY, lw=0)
        a.axhline(d.u0, color=DRY, lw=1, ls="--")
        a.axhline(0, color=MUTED, lw=.6)
        a.axvspan(d.epoch[0], d.epoch[1] + 1, color="#000000", alpha=.05, lw=0)
        a.set(xlim=(d.y0, d.y1 + 1), ylim=(-3.8, 3.5))
        a.set_ylabel(f"SPI-{d.k0}", fontsize=11.5)
        text(ax, 12.7, y + 2.65, tr("epoch", e0=d.epoch[0], e1=d.epoch[1]), 13, ha="left", weight="bold")
        rows = [("frequency", f"{num(100 * freq)} %"), ("months", str(r.sum())), ("events", str(r.size)),
                ("mean_duration", f"{num(r.mean() if r.size else 0)} {tr('mo')}"),
                ("longest", f"{r.max() if r.size else 0} {tr('mo')}")]
        for k, (lab, v) in enumerate(rows):
            text(ax, 12.7, y + 2.15 - .42 * k, tr(lab), 13, ha="left")
            text(ax, 15.6, y + 2.15 - .42 * k, v, 13, ha="right")
    text(ax, .9, .75, tr("note2", u=u, p=num(100 * stats.norm.cdf(d.u0))), 12.5, ha="left", linespacing=1.5)
    return fig


def gauges(d):
    fig, ax = canvas(tr("t3"), tr("s3"))
    c, x, y = .46, .8, .9
    target = cells({5: (6, 7), 6: (5, 8), 7: (4, 9), 8: (4, 9), 9: (5, 9), 10: (5, 8), 11: (6, 7)})
    up = cells({8: (4, 6), 9: (5, 7), 10: (5, 7), 11: (6, 7)})
    down = target | cells({1: (8, 9), 2: (7, 10), 3: (6, 11), 4: (5, 11), 5: (8, 11), 6: (9, 10)})
    neigh = cells({3: (1, 2), 4: (0, 3), 5: (0, 4), 6: (0, 3), 7: (1, 2)})
    far = cells({1: (24, 25), 2: (23, 26), 3: (23, 26), 4: (24, 25)})
    assert up <= target <= down and not neigh & down
    shape(ax, target, x, y, c, fc=TARGET, lw=1)
    for cs in (down, up, neigh, far):
        shape(ax, cs, x, y, c, lw=1.6, ls="--")
    at = lambda i, r: (x + i * c, y + r * c)
    mark(ax, *at(7, 5))
    for i, r in [(5.5, 8), (9, 1), (2, 3), (25, 1)]:
        mark(ax, *at(i, r), gauge=True)
    for i, r0, r1, key in [(6.5, 12, 13.2, "upstream"), (2, 8, 9.4, "neighbour"), (25, 5, 6.4, "distant")]:
        wire(ax, at(i, r0), at(i, r1), head=False, lw=.9)
        text(ax, *at(i, r1 + .5), tr(key), 13.5)
    wire(ax, at(12, 3.5), at(13, 3.5), head=False, lw=.9)
    text(ax, *at(13.2, 3.5), tr("downstream"), 13.5, ha="left")
    kx, ky = 10.9, 8.5
    mark(ax, kx, ky)
    mark(ax, kx, ky - .45, gauge=True)
    ax.add_patch(Rectangle((kx - .17, ky - 1.02), .34, .24, fc=TARGET, ec=INK, lw=1))
    ax.add_patch(Rectangle((kx - .17, ky - 1.47), .34, .24, fc="none", ec=INK, lw=1.4, ls="--"))
    for k, key in enumerate(("key_intake", "key_gauge", "key_fill", "key_dash")):
        text(ax, kx + .4, ky - .45 * k, tr(key), 13, ha="left")
    text(ax, kx - .17, 6.35, tr("screening"), 13.5, ha="left", weight="bold")
    text(ax, kx - .17, 6.1, tr("screening_list"), 13, ha="left", va="top", linespacing=1.5)
    return fig


def calibration(d):
    q, u = d.exceed, num(d.tau)
    c0, c1 = d.y0, d.cal_end
    fig, ax = canvas(tr("t4"), tr("s4", q=q))
    a = chart(fig, .9, 6.65, 14.7, 2.1, tr("discharge", q=q, c0=c0, c1=c1))
    a.plot(d.time, d.q, color=WATER, lw=.9)
    a.axhline(d.qlow, color=DRY, ls="--", lw=1)
    a.fill_between(d.time, d.q, d.qlow, where=d.low, interpolate=True, color=DRY, lw=0)
    b = chart(fig, .9, 3.85, 14.7, 2.0, tr("spi_cal", k=d.k, u=u))
    z = d.index[d.k]
    b.plot(d.time, z, color=INK, lw=.8)
    b.axhline(d.tau, color=DRY, ls="--", lw=1)
    b.fill_between(d.time, z, d.tau, where=z < d.tau, interpolate=True, color=DRY, lw=0)
    b.set_ylim(-3.5, 4.2)
    for p in (a, b):
        p.set_xlim(d.y0, d.y1 + 1)
        p.axvline(c1 + 1, color=INK, lw=1.2)
    b.text(c1 + .8, 3.5, tr("calibration"), ha="right", fontsize=11.5)
    b.text(c1 + 1.2, 3.5, tr("validation"), fontsize=11.5)
    c = chart(fig, .9, .85, 7.0, 2.2, tr("skill"))
    c.xaxis.set_major_formatter(FuncFormatter(lec.tick))
    for k, color in zip(d.windows, ["#bdbdbd", "#969696", "#636363", "#000000"]):
        c.plot(d.taus, d.csi[k], color=color, lw=1.6, label=f"SPI-{k}")
    c.plot(d.tau, d.csi[d.k][d.best], "o", ms=9, mfc="none", mec=DRY, mew=2)
    c.axvline(d.u0, color=MUTED, ls=":")
    c.set_ylim(0)
    c.set_xlabel(tr("threshold"), fontsize=11.5)
    c.legend(frameon=False, fontsize=11, loc="center left", bbox_to_anchor=(1, .5))
    x, cols = 9.6, (13.0, 14.65, 15.6)
    text(ax, x, 2.65, tr("validation_years", v0=c1 + 1, v1=d.y1), 12.5, ha="left", weight="bold")
    for cx, s in zip(cols, (tr("detected"), tr("false_alarms"), "CSI")):
        text(ax, cx, 2.2, s, 12.5, MUTED, ha="right")
    for y, key, v in [(1.75, "calibrated", d.val), (1.3, "fixed", d.ref)]:
        text(ax, x, y, tr(key), 12.5, ha="left")
        for cx, s in zip(cols, (f"{num(100 * v[0], 0)} %", f"{num(100 * v[1], 0)} %", num(v[2], 2))):
            text(ax, cx, y, s, 12.5, ha="right")
    text(ax, x, .7, f"{tr('calibrated')}: SPI-{d.k} < {u}  ·  {tr('fixed')}: SPI-{d.k0} < {num(d.u0)}", 12, MUTED, ha="left")
    return fig


def regional(d):
    fig, ax = canvas(tr("t5"), tr("s5"))
    X, top, bot, w, h = [2.2, 6.07, 9.93, 13.8], 6.9, 3.1, 1.55, .62

    def box(x, y, s, fc="white"):
        ax.add_patch(Rectangle((x - w, y - h), 2 * w, 2 * h, fc=fc, ec=INK, lw=1.5, zorder=2))
        text(ax, x, y, s, 13.5, zorder=3, linespacing=1.4)

    text(ax, X[0] - w, top + 1.1, tr("gauged"), 13.5, ha="left", weight="bold")
    text(ax, X[0] - w, bot - 1.1, tr("ungauged"), 13.5, ha="left", weight="bold")
    for x, s, fc in zip(X, (tr("box_rain_g"), "SPI-k", tr("box_cal"), tr("box_flow", q=d.exceed)), ("white", "white", TARGET, "white")):
        box(x, top, s, fc)
    for x, s, fc in zip(X, (tr("box_rain_u"), "SPI-k*", "SPI-k* < τ*", tr("box_out")), ("white", "white", TARGET, "white")):
        box(x, bot, s, fc)
    for y in (top, bot):
        wire(ax, (X[0] + w, y), (X[1] - w, y))
        wire(ax, (X[1] + w, y), (X[2] - w, y))
    wire(ax, (X[3] - w, top), (X[2] + w, top))
    wire(ax, (X[2] + w, bot), (X[3] - w, bot))
    wire(ax, (X[2], top - h), (X[2], bot + h))
    text(ax, X[2] + .2, (top + bot) / 2, tr("transfer"), 13.5, ha="left", linespacing=1.4)
    text(ax, 8, .9, tr("note5"), 13.5)
    return fig


# MAIN
# =======================================================================


def values(d):
    return {"First": d.y0, "Last": d.y1, "EpochA": d.epoch[0], "EpochB": d.epoch[1], "CalEnd": d.cal_end,
            "ValStart": d.cal_end + 1, "Q": d.exceed, "K": d.k, "Tau": num(d.tau), "KFixed": d.k0, "TauFixed": num(d.u0),
            "Det": num(100 * d.val[0], 0), "FA": num(100 * d.val[1], 0), "CSI": num(d.val[2], 2),
            "DetFixed": num(100 * d.ref[0], 0), "FAFixed": num(100 * d.ref[1], 0), "CSIFixed": num(d.ref[2], 2)}


def load(cfg):
    return Data(cfg)


def draw(d, cfg):
    """{file name: figure}, in the current language."""
    return {f"wpa_{n:02d}": make(d) for n, make in enumerate((topology, indicators, gauges, calibration, regional), 1)}
