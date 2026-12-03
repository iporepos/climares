"""
urban_dependency.py
-------------------
Dependency raster of the urban water supply: how many people depend on each cell of land for
their water, from the Atlas Águas database (ANA 2021, T2 GeoPackage).

Method, for surface water only (wells have no drainage area):

1. The urban population of each supply system (its surface rows) is split equally among the
   surface intakes of the system, and summed over the systems that an intake feeds. Nobody is
   counted twice.
2. The contributing area of an intake is its catchment united with the areas transferred into it.
3. The population of each intake is spread evenly over the cells of its contributing area (cells
   whose centre is inside; an area smaller than a cell takes the cell of an inner point).
4. All intakes are summed. The cells add up to the population served by the intakes that have an
   area, otherwise the run stops.

Results, in [output] dir:

  <name>.tif         inhabitants per cell, float32, 0 = no data
  <name>.gpkg        layers "intakes" (points) and "areas" (contributing areas, area_km2), both
                     with population_served
  <name>.meta.json   what they were computed from, and the totals

Nothing is done when the results are current: same database, options and code (--force to redo).

Run::

    python urban_dependency.py --config urban_dependency.local.toml [--force]
"""

import argparse
import hashlib
import json
import math
import sqlite3
import tomllib
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from rasterio.transform import Affine

SURFACE = "Superficial"


def load_config(path):
    """The config, with the paths made absolute (relative ones start at its folder)."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["input"]["database"] = str((path.parent / cfg["input"]["database"]).resolve())
    cfg["output"]["dir"] = str((path.parent / cfg["output"]["dir"]).resolve())
    return cfg


def results(cfg):
    """Paths of the raster, the layers and the metadata."""
    out = Path(cfg["output"]["dir"])
    return tuple(out / f"{cfg['output']['name']}{ext}" for ext in (".tif", ".gpkg", ".meta.json"))


def population_served(db, year):
    """Urban population served by each surface intake (step 1)."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return pd.read_sql(f"""
            WITH sys_pop AS (SELECT p.system_id, SUM(p.assigned_population_urban_{int(year)}) AS pop
                             FROM systems_supply_population p JOIN systems_supply s ON s.supply_id = p.supply_id
                             WHERE s.intake_type = '{SURFACE}' GROUP BY p.system_id),
                 sys_n AS (SELECT x.system_id, COUNT(*) AS n FROM intakes_systems x
                           JOIN intakes i ON i.intake_code = x.intake_code
                           WHERE i.intake_type = '{SURFACE}' GROUP BY x.system_id)
            SELECT x.intake_code, SUM(sp.pop / sn.n) AS population_served
            FROM intakes_systems x JOIN intakes i ON i.intake_code = x.intake_code
            JOIN sys_pop sp ON sp.system_id = x.system_id JOIN sys_n sn ON sn.system_id = x.system_id
            WHERE i.intake_type = '{SURFACE}' GROUP BY x.intake_code""", con)
    finally:
        con.close()


def supply_layers(db, year, crs):
    """Surface intakes (points) and contributing areas (step 2), with the population served."""
    served = population_served(db, year)
    intakes = gpd.read_file(db, layer="intakes").to_crs(crs)
    intakes = intakes[intakes.intake_type == SURFACE].merge(served, on="intake_code", how="left")
    intakes["population_served"] = intakes.population_served.fillna(0)
    points = intakes[["intake_code", "population_served", "geometry"]].copy()
    points["geometry"] = points.geometry.centroid  # stored as multipoints
    parts = []
    for layer in ("catchments", "catchments_transfers"):
        g = gpd.read_file(db, layer=layer)[["intake_code", "geometry"]].to_crs(crs)
        parts.append(g.set_geometry(g.make_valid()))
    areas = pd.concat(parts).dissolve("intake_code").reset_index()
    areas = areas.merge(served[served.population_served > 0], on="intake_code")
    areas["area_km2"] = areas.area / 1e6
    return points, areas


def cells_of(geom, x0, y1, shape, res):
    """Window and mask of the cells whose centre is in geom (at least the one of an inner point)."""
    bx0, by0, bx1, by1 = geom.bounds
    c0, r0 = int((bx0 - x0) // res), int((y1 - by1) // res)
    c1, r1 = min(math.ceil((bx1 - x0) / res), shape[1]), min(math.ceil((y1 - by0) / res), shape[0])
    size = (max(r1 - r0, 1), max(c1 - c0, 1))
    mask = features.rasterize([(geom, 1)], out_shape=size, dtype="uint8",
                              transform=Affine(res, 0, x0 + c0 * res, 0, -res, y1 - r0 * res)).astype(bool)
    if not mask.any():
        pt = geom.representative_point()
        mask[int((y1 - pt.y) // res) - r0, int((pt.x - x0) // res) - c0] = True
    return (slice(r0, r0 + size[0]), slice(c0, c0 + size[1])), mask


def dependency(areas, res):
    """Inhabitants per cell (steps 3 and 4) and the transform; the grid starts at multiples of res."""
    bx0, by0, bx1, by1 = areas.total_bounds
    x0, y1 = math.floor(bx0 / res) * res, math.ceil(by1 / res) * res
    people = np.zeros((math.ceil((y1 - by0) / res), math.ceil((bx1 - x0) / res)))
    for geom, n in zip(areas.geometry, areas.population_served):
        window, mask = cells_of(geom, x0, y1, people.shape, res)
        people[window][mask] += n / mask.sum()
    total = areas.population_served.sum()
    if not np.isclose(people.sum(), total):
        raise RuntimeError(f"the raster adds up to {people.sum():,.0f}, the population served is {total:,.0f}")
    return people, Affine(res, 0, x0, 0, -res, y1)


def main():
    parser = argparse.ArgumentParser(description="Dependency raster of the urban water supply.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--force", action="store_true", help="compute again even when the results are current")
    args = parser.parse_args()
    cfg = load_config(args.config)
    db, year = Path(cfg["input"]["database"]), cfg["input"]["year"]
    crs, res = cfg["grid"]["crs"], cfg["grid"]["cell_m"]
    tif, gpkg, meta = results(cfg)
    key = {"database": {"file": db.name, "bytes": db.stat().st_size, "modified": int(db.stat().st_mtime)}, "year": year,
           "cell_m": res, "crs": crs, "code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    fingerprint = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    if not args.force and all(f.exists() for f in (tif, gpkg, meta)) \
            and json.loads(meta.read_text(encoding="utf-8"))["fingerprint"] == fingerprint:
        print(f"up to date: {tif}")
        return

    tif.parent.mkdir(parents=True, exist_ok=True)
    for f in (meta, tif, gpkg):  # the metadata, written last, marks a complete run
        f.unlink(missing_ok=True)
    points, areas = supply_layers(db, year, crs)
    print(f"{len(points):,} surface intakes, {len(areas):,} with population and a contributing area", flush=True)
    points.to_file(gpkg, layer="intakes")
    areas.to_file(gpkg, layer="areas")
    people, transform = dependency(areas, res)
    with rasterio.open(tif, "w", driver="GTiff", height=people.shape[0], width=people.shape[1], count=1, dtype="float32",
                       nodata=0, crs=crs, transform=transform, compress="lzw", tiled=True) as dst:
        dst.write(people.astype("float32"), 1)
        dst.set_band_description(1, f"urban population {year} that depends on the cell")
        dst.update_tags(1, units=f"inhabitants per {res / 1000:g} km cell")
        dst.update_tags(source=cfg["output"]["source"], year=year, method="population of each surface intake spread evenly over "
                        "its contributing area (catchment and transfers), summed over the intakes")
    totals = {"intakes": len(points), "areas": len(areas), "population_served": float(points.population_served.sum()),
              "population_in_raster": float(people.sum()), "cells": int((people > 0).sum()), "largest_cell": float(people.max())}
    meta.write_text(json.dumps({"fingerprint": fingerprint, "key": key, "totals": totals}, indent=1), encoding="utf-8")
    print(f"{totals['population_in_raster']:,.0f} inhabitants on {totals['cells']:,} cells\n{tif}\n{gpkg}\n{meta}")


if __name__ == "__main__":
    main()
