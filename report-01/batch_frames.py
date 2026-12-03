"""
batch_frames.py
---------------
Temporal batches of maps (frames for animations): runs a figure script (view_map.py or
month_anomaly.py: maps 1, 2 and 3; not the seasonal normals figure) once per period,
on an existing config, changing only the period (and any fixed overrides) through the
script's --set option. Then assembles the frames into a GIF.

Each frame is a normal output of the script (details + clean JPG and a config copy that
records the overrides), written to the batch's own folder.

Keep colour ranges fixed across frames (e.g. month_style.vmin / vmax in `set`):
otherwise every frame gets its own auto range and colours jump in the animation.

Run::

    python batch_frames.py --config configs/batch_frames.local.toml [--gif-only]
"""

import argparse
import re
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

SAVED_RE = re.compile(r"^(/\S+\.jpg)\s*$", re.M)


def periods(cfg):
    """Periods from an explicit list, or monthly ("YYYY-MM") / yearly ("YYYY") ranges."""
    p = cfg["periods"]
    if p.get("list"):
        return [str(v) for v in p["list"]]
    start, end = str(p["start"]), str(p["end"])
    if re.fullmatch(r"\d{4}", start):
        return [str(y) for y in range(int(start), int(end) + 1)]
    y, m = map(int, start.split("-"))
    y1, m1 = map(int, end.split("-"))
    out = []
    while (y, m) <= (y1, m1):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def toml_value(v):
    """A Python value as TOML text for --set."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    return '"' + str(v).replace('"', '\\"') + '"'


def make_gif(frames, path, width, duration_ms, loop):
    """Frames (same size) to an animated GIF, scaled to `width` pixels."""
    imgs = []
    for f in frames:
        im = Image.open(f).convert("RGB")
        if width and im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        imgs.append(im.quantize(colors=256, method=Image.Quantize.MEDIANCUT))
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=duration_ms, loop=loop,
                 optimize=True)


def main():
    parser = argparse.ArgumentParser(description="Temporal batch of maps and an animated GIF.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--gif-only", action="store_true", help="reuse existing frames, only make the GIF")
    args = parser.parse_args()
    file_config = Path(args.config).resolve()
    with open(file_config, "rb") as f:
        cfg = tomllib.load(f)
    base = file_config.parent
    script = (base / cfg["script"]).resolve()
    if script.name not in ("view_map.py", "month_anomaly.py"):
        raise ValueError("script must be view_map.py or month_anomaly.py")
    config = (base / cfg["config"]).resolve()
    out_dir = (base / cfg["frames_dir"]).resolve()
    key = cfg.get("period_key", "product.period")
    fixed = [f"{k}={toml_value(v)}" for k, v in cfg.get("set", {}).items()]
    langs = cfg.get("langs", ["en"])
    todo = periods(cfg)

    def run(period, lang):
        sets = [f"{key}={toml_value(cfg.get('period_format', '{period}').format(period=period))}",
                f"output.dir={toml_value(str(out_dir))}"] + fixed
        cmd = [sys.executable, str(script), "--config", str(config), "--lang", lang]
        for s in sets:
            cmd += ["--set", s]
        t = time.perf_counter()
        done = subprocess.run(cmd, cwd=script.parent, capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"{period} {lang} failed:\n{done.stderr[-2000:]}")
        print(f"frame  {period} {lang} ({time.perf_counter() - t:.0f} s)", flush=True)
        return SAVED_RE.findall(done.stdout)

    gif_cfg = cfg.get("gif", {})
    which = gif_cfg.get("version", "clean")  # "clean" or "details"
    for lang in langs:
        if args.gif_only:
            suffix = "" if lang == "en" else f"_{lang}"
            frames = []
            for period in todo:
                hits = sorted(p for p in out_dir.glob(f"*{period}*{suffix}_clean.jpg")
                              if (lang != "en" or not re.search(r"_[a-z]{2}_clean\.jpg$", p.name)))
                frames += hits[:1]
        else:
            t = time.perf_counter()
            with ThreadPoolExecutor(max_workers=int(cfg.get("jobs", 4))) as pool:
                saved = list(pool.map(lambda p: run(p, lang), todo))
            print(f"{len(todo)} frames ({lang}) in {time.perf_counter() - t:.0f} s")
            pick = (lambda f: f.endswith("_clean.jpg")) if which == "clean" else (lambda f: not f.endswith("_clean.jpg"))
            frames = [next(f for f in s if pick(f)) for s in saved]
        if gif_cfg.get("make", True) and frames:
            suffix = "" if lang == "en" else f"_{lang}"
            gif = out_dir / f"{gif_cfg.get('name', 'animation')}{suffix}.gif"
            make_gif(frames, gif, gif_cfg.get("width", 1600), gif_cfg.get("duration_ms", 800),
                     gif_cfg.get("loop", 0))
            print(f"gif    {gif} ({len(frames)} frames, {gif.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
