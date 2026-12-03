"""
figures.py
----------
Synthetic data and figures of the lecture (mockup): drought hazard over Water Provision Areas
(WPA), from the intake catchments to a rule transferred from gauged rivers. Five sections; the fourth,
the calibration, is walked through in eight figures. Run through build.py.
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
MISS = "#3182bd"
COLORS = {"hit": INK, "miss": MISS, "false": DRY}                     # outcome of one month
CURVES = ["#bdbdbd", "#969696", "#636363", "#000000"]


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
        self.use_cal = c
        self.trials, self.zoom = cal["trials"], cal["zoom"]
        self.first_try = (self.k0, self.trials[1])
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


def outcomes(d, k, tau, where):
    """Hits, misses and false alarms of the rule SPI-k < tau, as months, inside `where`."""
    flag = np.nan_to_num(d.index[k], nan=9) < tau
    return {"hit": d.low & flag & where, "miss": d.low & ~flag & where, "false": ~d.low & flag & where}


def counts(o):
    n = {key: int(v.sum()) for key, v in o.items()}
    return n, n["hit"] / max(sum(n.values()), 1)


def strip(a, d, o, y=0, h=1):
    """One coloured bar per month: hit, miss, false alarm."""
    for key, v in o.items():
        a.bar(d.time[v], h, bottom=y, width=1 / 12, color=COLORS[key], lw=0)


def legend(ax, x, y, gap=3.4):
    for n, key in enumerate(COLORS):
        ax.add_patch(Rectangle((x + n * gap, y - .12), .24, .24, fc=COLORS[key], ec="none"))
        text(ax, x + n * gap + .36, y, tr(key), 12.5, ha="left")


def two_series(d, step):
    """Steps 1 to 3: discharge above, SPI below, in the calibration years; the rest is set aside."""
    q, (k, tau) = d.exceed, d.first_try
    fig, ax = canvas(tr(f"c{step}_t"), tr(f"c{step}_s", q=q, k=k, u=num(tau)))
    for n, (y, key, v, color) in enumerate(((5.55, "c_flow", d.q, WATER), (2.2, "c_spi", d.index[k], INK))):
        a = chart(fig, .9, y, 14.7, 2.75, tr(key, k=k))
        a.plot(d.time, np.where(d.in_cal, v, np.nan), color=color, lw=1)
        a.set_xlim(d.y0, d.y1 + 1)
        a.set_ylim((0, d.q.max() * 1.05) if n == 0 else (-3.5, 4.2))
        a.axvspan(d.cal_end + 1, d.y1 + 1, color="#000000", alpha=.06, lw=0)
        a.text((d.cal_end + 2 + d.y1) / 2, np.mean(a.get_ylim()), tr("aside", v0=d.cal_end + 1, v1=d.y1), ha="center", va="center",
               fontsize=12.5, color=MUTED, linespacing=1.5)
        line, bad = ((d.qlow, d.low) if n == 0 else (tau, np.nan_to_num(d.index[k], nan=9) < tau))
        if step >= 2 + n:
            a.plot([d.y0, d.cal_end + 1], [line, line], color=(MISS, DRY)[n], lw=1.2, ls="--")
            for b in d.time[bad & (d.in_cal if n == 0 else d.use_cal)]:
                a.axvspan(b - 1 / 24, b + 1 / 24, color=(MISS, DRY)[n], alpha=.45, lw=0)
            a.text(d.cal_end + 1.1, line, f"Q{q}" if n == 0 else f"τ = {num(tau)}", va="center", fontsize=12, color=(MISS, DRY)[n], weight="bold")
    n_cal, n_low = int(d.in_cal.sum()), int((d.low & d.in_cal).sum())
    n_flag = int(((np.nan_to_num(d.index[k], nan=9) < tau) & d.use_cal).sum())
    text(ax, .9, 1.0, tr(f"c{step}_n", q=q, n=n_cal, low=n_low, k=k, u=num(tau), flag=n_flag, p=100 - q), 14, ha="left", linespacing=1.6)
    return fig


def month_by_month(d):
    """Step 4: the two lists of months compared, in a short window and then in all the calibration years."""
    k, tau = d.first_try
    fig, ax = canvas(tr("c4_t"), tr("c4_s", k=k, u=num(tau)))
    y0, y1 = d.zoom
    w = np.flatnonzero((d.time > y0) & (d.time < y1 + 1))
    x, c = 3.1, 12.5 / w.size
    o = outcomes(d, k, tau, d.use_cal)
    flag = np.nan_to_num(d.index[k], nan=9) < tau
    for y, v, line, color, label in ((6.95, d.q, d.qlow, MISS, tr("c4_flow", q=d.exceed)), (5.05, d.index[k], tau, DRY, tr("c4_spi", k=k, u=num(tau)))):
        a = fig.add_axes([x / lec.W, y / lec.H, c * w.size / lec.W, 1.5 / lec.H])
        a.plot(np.arange(w.size) + .5, v[w], "-o", color=INK, lw=1, ms=4)
        a.axhline(line, color=color, lw=1.2, ls="--")
        a.set(xlim=(0, w.size), xticks=[], yticks=[])
        a.spines[["top", "right", "bottom"]].set_visible(False)
        text(ax, x - .2, y + .75, label, 13, ha="right", linespacing=1.4)
    names = tr("month_letters")
    rows = ((4.35, d.low, MISS, "c4_low"), (3.75, flag, DRY, "c4_flag"))
    for n, t in enumerate(w):
        for y, v, color, _ in rows:
            ax.add_patch(Rectangle((x + n * c + .03, y), c - .06, .45, fc=color if v[t] else "#f0f0f0", ec="none"))
        key = next((key for key, v in o.items() if v[t]), None)
        ax.add_patch(Rectangle((x + n * c + .03, 2.95), c - .06, .5, fc=COLORS[key] if key else "white", ec="#d0d0d0", lw=.8))
        if key:
            text(ax, x + (n + .5) * c, 3.2, tr(f"{key}_letter"), 13, "white", weight="bold")
        text(ax, x + (n + .5) * c, 2.72, names[t % 12], 10, MUTED)
    for y, _, _, key in rows:
        text(ax, x - .2, y + .22, tr(key), 13, ha="right")
    text(ax, x - .2, 3.2, tr("c4_out"), 13, ha="right", weight="bold")
    for n, yr in enumerate(range(y0, y1 + 1)):
        text(ax, x + (12 * n + 6) * c, 2.42, str(yr), 11, MUTED)
    n, csi = counts(o)
    text(ax, .4, 1.7, tr("c4_all", c0=d.y0, c1=d.cal_end), 13.5, ha="left", weight="bold")
    for m, key in enumerate(COLORS):
        ax.add_patch(Rectangle((.4 + 2.5 * m, .95), .42, .42, fc=COLORS[key], ec="none"))
        text(ax, .61 + 2.5 * m, 1.16, tr(f"{key}_letter"), 13, "white", weight="bold")
        text(ax, .95 + 2.5 * m, 1.16, f"{n[key]} {tr(key + '_n')}", 13.5, ha="left")
    text(ax, 8.9, 1.16, f"CSI = {tr('csi_words')} = {n['hit']} ÷ ({n['hit']} + {n['miss']} + {n['false']}) = {num(csi, 2)}", 13.5, ha="left", weight="bold")
    text(ax, .4, .45, tr("c4_foot", m=max(d.windows) - 1, w=max(d.windows)), 11.5, MUTED, ha="left", linespacing=1.4)
    return fig


def move_threshold(d):
    """Step 5: the same SPI series with a strict, a middle and a loose threshold."""
    k = d.first_try[0]
    fig, ax = canvas(tr("c5_t"), tr("c5_s", k=k))
    z = np.where(d.in_cal, d.index[k], np.nan)
    for x, key in ((11.5, "hit"), (12.65, "miss"), (13.95, "false"), (15.5, None)):
        text(ax, x, 8.85, tr(key + "_n") if key else "CSI", 12.5, COLORS.get(key, INK), ha="right" if not key else "center", weight="bold")
    for n, (tau, name) in enumerate(zip(d.trials, ("strict", "try", "loose"))):
        y = 6.45 - 2.4 * n
        o = outcomes(d, k, tau, d.use_cal)
        a = chart(fig, .9, y, 9.6, 1.75, tr(name, k=k, u=num(tau)))
        a.plot(d.time, z, color=INK, lw=.8)
        a.axhline(tau, color=DRY, lw=1.4, ls="--")
        strip(a, d, o, y=-4.6, h=1)
        a.set(xlim=(d.y0, d.cal_end + 1), ylim=(-4.6, 3.6), yticks=[-2, 0, 2], xticks=range(d.y0 // 5 * 5 + 5, d.cal_end + 1, 5))
        m, csi = counts(o)
        for x, key in ((11.5, "hit"), (12.65, "miss"), (13.95, "false")):
            text(ax, x, y + .85, str(m[key]), 19, COLORS[key], weight="bold")
        text(ax, 15.5, y + .85, num(csi, 2), 19, ha="right", weight="bold")
    legend(ax, .9, 1.05)
    text(ax, .9, .5, tr("c5_n"), 14, ha="left")
    return fig


def skill_curves(d, step):
    """Steps 6 and 7: the score of every threshold, for one window and then for all."""
    k0 = d.first_try[0]
    fig, ax = canvas(tr(f"c{step}_t"), tr(f"c{step}_s", k=k0, n=len(d.taus), m=len(d.windows)))
    a = chart(fig, 1.2, 2.3, 9.3, 6.2, "")
    a.xaxis.set_major_formatter(FuncFormatter(lec.tick))
    a.set(xlim=(d.taus[0], d.taus[-1]), ylim=(0, 1.15 * max(v.max() for v in d.csi.values())))
    a.set_xlabel(tr("c_axis"), fontsize=13)
    a.set_ylabel(tr("c_score"), fontsize=13)
    if step == 7:
        for k, color in zip(d.windows, CURVES):
            a.plot(d.taus, d.csi[k], color=color, lw=1.8)
            top = int(np.argmax(d.csi[k]))
            a.plot(d.taus[top], d.csi[k][top], "o", ms=8, mfc=color, mec="white", zorder=4)
    else:
        a.plot(d.taus, d.csi[k0], "-o", color=INK, lw=1.8, ms=4)
        for tau in d.trials:
            v = d.csi[k0][np.argmin(abs(d.taus - tau))]
            a.plot(tau, v, "o", ms=12, mfc="white", mec=INK, mew=2, zorder=4)
            a.annotate(num(v, 2), (tau, v), (12, -14), textcoords="offset points", ha="left", fontsize=12.5)
    k = d.k if step == 7 else k0
    b = int(np.argmax(d.csi[k]))
    a.plot(d.taus[b], d.csi[k][b], "o", ms=17, mfc="none", mec=DRY, mew=2.5, zorder=5)
    a.annotate(f"SPI-{k} < {num(d.taus[b])}", (d.taus[b], d.csi[k][b]), (0, 16), textcoords="offset points", ha="center",
               fontsize=14, color=DRY, weight="bold")
    x = 11.2
    if step == 6:
        text(ax, x, 8.0, tr("c6_read"), 13.5, ha="left", va="top", linespacing=1.7)
        text(ax, x, 3.3, tr("c6_dots"), 12.5, MUTED, ha="left", va="top", linespacing=1.5)
    else:
        text(ax, x, 8.2, tr("c7_head"), 13.5, ha="left", weight="bold")
        for cx, s in ((x + 2.9, "τ"), (x + 4.2, "CSI")):
            text(ax, cx, 7.7, s, 13, MUTED, ha="right")
        for n, (k, color) in enumerate(zip(d.windows, CURVES)):
            y, b = 7.2 - .55 * n, int(np.argmax(d.csi[k]))
            best = k == d.k
            ax.plot([x, x + .5], [y, y], color=color, lw=3)
            for cx, s, ha in ((x + .7, f"SPI-{k}", "left"), (x + 2.9, num(d.taus[b]), "right"), (x + 4.2, num(d.csi[k][b], 2), "right")):
                text(ax, cx, y, s, 13.5, DRY if best else INK, ha=ha, weight="bold" if best else "normal")
        text(ax, x, 4.4, tr("c7_read"), 13.5, ha="left", va="top", linespacing=1.7)
    text(ax, 1.2, .9, tr(f"c{step}_n", k=d.k, u=num(d.tau)), 14, ha="left", weight="bold" if step == 7 else "normal")
    return fig


def validation(d):
    """Step 8: the chosen rule, unchanged, on the years set aside."""
    v0, rule = d.cal_end + 1, f"SPI-{d.k} < {num(d.tau)}"
    fig, ax = canvas(tr("c8_t"), tr("c8_s", rule=rule, v0=v0, v1=d.y1))
    o = outcomes(d, d.k, d.tau, ~d.in_cal)
    sel = ~d.in_cal
    for y, v, line, color, label in ((6.75, d.q, d.qlow, MISS, tr("c8_flow", q=d.exceed, c0=d.y0, c1=d.cal_end)),
                                     (4.5, d.index[d.k], d.tau, DRY, tr("c8_spi", rule=rule))):
        a = chart(fig, .9, y, 14.7, 1.6, label)
        a.plot(d.time[sel], v[sel], color=INK, lw=1)
        a.axhline(line, color=color, lw=1.3, ls="--")
        a.set_xlim(v0, d.y1 + 1)
    s = chart(fig, .9, 3.35, 14.7, .4, "")
    strip(s, d, o)
    s.set(xlim=(v0, d.y1 + 1), ylim=(0, 1), yticks=[], xticks=[])
    s.spines[["left", "bottom"]].set_visible(False)
    legend(ax, .9, 2.95)
    x = [.9, 6.6, 8.0, 9.8, 11.6, 13.6, 15.6]
    heads = (tr("hit_n"), tr("miss_n"), tr("false_n"), tr("detected"), tr("false_alarms"), "CSI")
    for cx, h in zip(x[1:], heads):
        text(ax, cx, 2.35, h, 12.5, MUTED, ha="right")
    for y, name, k, tau, bold in ((1.9, "calibrated", d.k, d.tau, "bold"), (1.45, "fixed", d.k0, d.u0, "normal")):
        n, csi = counts(outcomes(d, k, tau, sel))
        det, fa, _ = d.val if name == "calibrated" else d.ref
        text(ax, x[0], y, f"{tr(name)}: SPI-{k} < {num(tau)}", 13.5, ha="left", weight=bold)
        for cx, t in zip(x[1:], (n["hit"], n["miss"], n["false"], f"{num(100 * det, 0)} %", f"{num(100 * fa, 0)} %", num(csi, 2))):
            text(ax, cx, y, str(t), 13.5, ha="right", weight=bold)
    text(ax, .9, .7, tr("c8_n", cal=num(d.csi[d.k][d.best], 2), val=num(d.val[2], 2)), 13.5, ha="left", linespacing=1.5)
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
            "DetFixed": num(100 * d.ref[0], 0), "FAFixed": num(100 * d.ref[1], 0), "CSIFixed": num(d.ref[2], 2), "Tests": len(d.taus) * len(d.windows),
            "CalMonths": int(d.in_cal.sum()), "LowMonths": int((d.low & d.in_cal).sum())}


def load(cfg):
    return Data(cfg)


def draw(d, cfg):
    """{file name: figure}, in the current language."""
    figs = {"wpa_01": topology(d), "wpa_02": indicators(d), "wpa_03": gauges(d)}
    steps = [two_series(d, 1), two_series(d, 2), two_series(d, 3), month_by_month(d), move_threshold(d), skill_curves(d, 6),
             skill_curves(d, 7), validation(d)]
    return figs | {f"wpa_04_{n}": fig for n, fig in enumerate(steps, 1)} | {"wpa_05": regional(d)}
