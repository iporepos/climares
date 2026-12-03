"""
municipio_checks.py
-------------------
Checks of the urban water supply of chosen cities in the Atlas Águas database (T2 GeoPackage).

Steps (all by default; --only to choose):
  tables  data checks: cities.csv (one row per city, with flags), shares.csv (one row per supply
          share), intakes.csv (one row per linked surface intake and its catchment)
  maps    full and zoom map of each city, drawn by plots/plot_municipio_check.py of the
          build-atlasaguas repository (called as it is; nothing is written there). Maps already
          drawn are kept while the options, the script and the database are the same
  pdf     the maps in one PDF, largest city first, by plots/maps_to_pdf.py of the same repository

Cities = the largest by urban population in the database itself (municipios_indicators), of Brazil
or of one state, or a given list; always from the largest to the smallest. The reports in
report-01/documents/ (atlas-capitals, atlas-rs) are built on this script.
Links between intakes and cities, and the rule of the minor direct intakes, are those of the maps.

Run::

    python municipio_checks.py --config municipio_checks.local.toml [--only tables|maps|pdf]
"""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import tomllib
from contextlib import closing
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio

EQUAL_AREA = "ESRI:102033"  # South America Albers, as in the database
KINDS = {"Superficial": "surface", "Subterrânea": "groundwater"}


def query(gpkg, sql, *params):
    with closing(sqlite3.connect(f"file:{gpkg}?mode=ro", uri=True)) as con:
        return pd.read_sql(sql, con, params=params)


def in_list(codes):
    return ", ".join(f"'{c}'" for c in codes) or "NULL"


def select_cities(gpkg, sel):
    """The cities of [cities]: `codes`, or the `n` largest (of the state `uf`); by population."""
    where = f"AND m.municipio_code IN ({in_list(sel['codes'])})" if sel.get("codes") else ""
    where += f" AND m.unidade_alias = '{sel['uf']}'" if sel.get("uf") else ""
    cities = query(gpkg, f"""
        SELECT m.municipio_code, m.municipio_name, m.unidade_alias, m.operator_name,
               i.population_urban, i.demand_urban AS demand_ls, i.supply_coverage, i.water_security_urban,
               p.source_mix, p.n_intakes_groundwater, p.n_intakes_transfer, p.n_transfer_areas, p.topology, p.n_parts,
               p.area_km2 AS provisioning_km2, p.n_intakes_surface_upstream
        FROM municipios m JOIN municipios_indicators i USING (municipio_code)
        LEFT JOIN provisioning_areas p USING (municipio_code)
        WHERE i.year = ? {where} ORDER BY i.population_urban DESC, m.municipio_code LIMIT ?""",
                   sel["year"], sel.get("n") or -1)
    missing = set(sel.get("codes", [])) - set(cities.municipio_code)
    if missing:
        raise SystemExit(f"[cities] codes not in the database: {', '.join(sorted(missing))}")
    cities.insert(0, "rank", range(1, len(cities) + 1))
    return cities


# TABLES
# =======================================================================


def supply_shares(gpkg, codes):
    """Supply shares of the cities, with the number of intakes of the same type linked to the system."""
    return query(gpkg, f"""
        SELECT ss.municipio_code, s.system_id, s.system_name, s.system_type, ss.source_name, ss.intake_type,
               ss.covered_percent,
               (SELECT COUNT(*) FROM intakes_systems x JOIN intakes i USING (intake_code)
                WHERE x.system_id = ss.system_id AND i.intake_type = ss.intake_type) AS n_intakes_same_type
        FROM systems_supply ss JOIN systems s USING (system_id)
        WHERE ss.municipio_code IN ({in_list(codes)}) ORDER BY ss.municipio_code, ss.covered_percent DESC""")


def reservoir_upland(points, cfg):
    """For intakes in (or within near_km of) a reservoir or lake: its name and the largest upstream
    area of the HydroRIVERS reaches that cross it (km2), independent of the Atlas catchments."""
    lakes_file, _, layer = cfg["map"]["water_bodies"]["path"].partition("|layername=")
    rivers_file, lim = cfg["map"]["drainage"]["path"], cfg["limits"]
    kinds = f"tipomassadagua IN ({in_list(lim['reservoir_kinds'])})"
    rows = []
    for p in points.geometry:
        box = gpd.GeoSeries([p.buffer(lim["near_km"] * 1000)], crs=EQUAL_AREA)
        crs = pyogrio.read_info(lakes_file, layer=layer)["crs"]
        lakes = pyogrio.read_dataframe(lakes_file, layer=layer, where=kinds, bbox=tuple(box.to_crs(crs).total_bounds))
        lakes = lakes[lakes.to_crs(EQUAL_AREA).distance(p) <= lim["near_km"] * 1000]
        if lakes.empty:
            rows.append((None, np.nan))
            continue
        lake = lakes.iloc[[lakes.to_crs(EQUAL_AREA).distance(p).argmin()]]
        rivers = pyogrio.read_dataframe(rivers_file, bbox=tuple(lake.to_crs(4326).total_bounds))
        hit = rivers[rivers.intersects(lake.to_crs(4326).geometry.iloc[0])]
        rows.append((lake.nome.iloc[0] or "unnamed", hit.UPLAND_SKM.max() if len(hit) else np.nan))
    return pd.DataFrame(rows, columns=["reservoir_name", "reservoir_upland_km2"], index=points.index)


def surface_intakes(gpkg, codes, shares, cfg):
    """Linked surface intakes of the cities, with their catchment, the distance between both and
    the reservoir they stand in. x_km, y_km: position (equal-area projection)."""
    links = query(gpkg, f"SELECT * FROM provisioning_links WHERE municipio_code IN ({in_list(codes)})")
    where = f"intake_code IN ({in_list(sorted(set(links.intake_code)))})"
    intakes = pyogrio.read_dataframe(gpkg, layer="intakes", where=where + " AND intake_type = 'Superficial'")
    basins = pyogrio.read_dataframe(gpkg, layer="catchments", where=where).to_crs(EQUAL_AREA)
    points = intakes[["intake_code", "intake_name", "intake_tradename", "waterbody_name", "intake_use_status",
                      "location_method", "geometry"]].to_crs(EQUAL_AREA)
    t = points.merge(basins[["intake_code", "catchment_source", "catchment_area_km2", "geometry"]],
                     on="intake_code", how="left", suffixes=("", "_basin"))
    # 0 = the point is inside its catchment; the outlet should be on its edge or very near
    t["outside_km"] = gpd.GeoSeries(t.geometry).distance(gpd.GeoSeries(t.geometry_basin, crs=EQUAL_AREA)).values / 1000
    # distance to the edge: far from it, the catchment goes on downstream of the intake
    t["edge_km"] = gpd.GeoSeries(t.geometry).distance(gpd.GeoSeries(t.geometry_basin, crs=EQUAL_AREA).boundary).values / 1000
    t = pd.concat([t, reservoir_upland(t, cfg)], axis=1)
    centre = gpd.GeoSeries(t.geometry).centroid
    t["x_km"], t["y_km"] = centre.x / 1000, centre.y / 1000
    t = pd.DataFrame(t.drop(columns=["geometry", "geometry_basin"]))
    t = links.merge(t, on="intake_code")
    supplied = set(shares.municipio_code[shares.covered_percent > 0])
    t["minor"] = (t.link_source == "direct") & t.municipio_code.isin(supplied)  # not in any share: gray on the maps
    return t.sort_values(["municipio_code", "catchment_area_km2"], ascending=[True, False])


def same_catchment(main, km):
    """Groups of intakes more than km apart with one and the same catchment, drawn automatically."""
    auto = main[~main.catchment_source.str.startswith("manual", na=False)]
    for area, g in auto.groupby("catchment_area_km2"):
        if len(g) > 1 and np.hypot(np.ptp(g.x_km), np.ptp(g.y_km)) > km:
            yield area, g


def label(i):
    """Name of an intake; the name of its group when it has none ("ND" in the Atlas)."""
    return i.intake_tradename if isinstance(i.intake_tradename, str) and i.intake_tradename != "ND" else i.intake_name


def check(cities, shares, intakes, lim):
    """Summary columns and the list of flags of each city."""
    rows = []
    for c in cities.itertuples():
        s = shares[shares.municipio_code == c.municipio_code]
        i = intakes[intakes.municipio_code == c.municipio_code]
        main = i[~i.minor]
        pct = {k: s.covered_percent[s.intake_type == k].sum() for k in KINDS}
        unlinked = s[(s.covered_percent > 0) & (s.n_intakes_same_type == 0)]
        area = c.provisioning_km2
        m2 = area * 1e6 / c.population_urban if area > 0 else float("nan")
        # water the city takes from its provisioning area, as a yield (other users not counted)
        yield_ls = c.demand_ls * pct["Superficial"] / 100 / area if area > 0 else float("nan")
        flags = []
        if abs(s.covered_percent.sum() - 100) > lim["share_tolerance"]:
            flags.append(f"shares add up to {s.covered_percent.sum():.1f} %")
        for u in unlinked.itertuples():
            flags.append(f"{u.covered_percent:.1f} % from {u.system_name} ({KINDS[u.intake_type]}) without any such intake")
        lost = main[main.catchment_area_km2.isna()]
        if len(lost):
            flags.append(f"{len(lost)} surface intake(s) without catchment")
        far = main[main.outside_km > lim["outside_km"]]
        for f in far.itertuples():
            flags.append(f"{label(f)} is {f.outside_km:.1f} km outside its catchment")
        small = main[main.catchment_area_km2 < lim["small_catchment_km2"]]
        if len(small):
            flags.append(f"{len(small)} catchment(s) under {lim['small_catchment_km2']:g} km²")
        deep = main[(main.edge_km > lim["edge_km"]) & main.reservoir_name.isna() & (main.outside_km == 0)
                    & ~main.catchment_source.str.startswith("manual", na=False)]
        for d in deep.itertuples():
            flags.append(f"{label(d)}: {d.edge_km:.1f} km from the edge of its catchment, which goes on downstream")
        for a, g in same_catchment(main, lim["same_catchment_km"]):
            flags.append(f"one catchment of {a:,.0f} km² for {len(g)} distant intakes: " + ", ".join(map(label, g.itertuples())))
        for r in main[main.reservoir_upland_km2 > lim["reservoir_ratio"] * main.catchment_area_km2].itertuples():
            flags.append(f"{label(r)}: catchment {r.catchment_area_km2:,.0f} km², but the reservoir ({r.reservoir_name}) drains about "
                         f"{r.reservoir_upland_km2:,.0f} km²")
        wells = c.n_intakes_groundwater
        people = c.population_urban * pct["Subterrânea"] / 100
        if wells > 0 and people / wells > lim["people_per_well"]:
            flags.append(f"groundwater share ({pct['Subterrânea']:.0f} %, {people:,.0f} people) on {wells:.0f} registered intake(s)")
        if m2 < lim["m2_per_inhabitant"]:
            flags.append(f"{m2:.0f} m² of provisioning area per inhabitant")
        if yield_ls > lim["yield_ls_km2"]:
            flags.append(f"surface demand = {yield_ls:.1f} L/s per km² of provisioning area")
        status = main[~main.intake_use_status.str.contains("ermanente", na=False)]
        if len(status):
            flags.append(f"{len(status)} surface intake(s) not in permanent use: " + ", ".join(sorted(set(status.intake_use_status.fillna("?")))))
        if i.minor.any():
            flags.append(f"{int(i.minor.sum())} surface intake(s) linked to the city but in none of its supply systems: " + ", ".join(map(label, i[i.minor].itertuples())))
        if not area > 0:
            flags.append("no provisioning area (groundwater only)" if c.source_mix == "groundwater" else "no provisioning area")
        rows.append({"surface_percent": pct["Superficial"], "groundwater_percent": pct["Subterrânea"],
                     "n_surface": len(main), "n_surface_minor": int(i.minor.sum()), "m2_per_inhabitant": m2,
                     "surface_demand_ls_km2": yield_ls, "n_flags": len(flags), "flags": "; ".join(flags)})
    return pd.concat([cities, pd.DataFrame(rows)], axis=1)


# MAPS, PDF
# =======================================================================


def run_tool(cfg, script, config, *options):
    """Run a script of the build-atlasaguas repository with its own Python; no bytecode written there."""
    repo = Path(cfg["paths"]["repo"])
    cmd = [str(repo / cfg["paths"]["python"]), str(repo / "plots" / script), "--config", str(config), *options]
    return subprocess.run(cmd, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, cwd=config.parent).returncode == 0


def draw_maps(cfg, name, data):
    """One view (full or zoom) of every city; drawn again only when options, script or database changed."""
    script = Path(cfg["paths"]["repo"]) / "plots" / "plot_municipio_check.py"
    db = Path(data["gpkg"]).stat()
    stamp = hashlib.sha256(json.dumps([{k: v for k, v in data.items() if k != "municipios"}, db.st_size, int(db.st_mtime)],
                                      sort_keys=True).encode() + script.read_bytes()).hexdigest()
    out = Path(data["output_folder"])
    done = out / f".{name}.stamp"
    current = done.exists() and done.read_text() == stamp
    if not current:
        done.unlink(missing_ok=True)
        for old in out.glob("*.jpeg"):  # none of an older version may survive
            if old.stem.endswith("_ZOOM") == (name == "zoom"):
                old.unlink()
        out.mkdir(parents=True, exist_ok=True)
        done.write_text(stamp)
    return run_tool(cfg, script.name, write_json(out.parent / "configs" / f"{name}.json", data), "--skip-existing")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description="Checks of the water supply of chosen cities.")
    parser.add_argument("--config", required=True, help="TOML config file")
    parser.add_argument("--only", choices=["tables", "maps", "pdf"], help="one step")
    args = parser.parse_args()
    path = Path(args.config).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    gpkg = cfg["paths"]["gpkg"]
    out = (path.parent / cfg["output"]["dir"]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cities = select_cities(gpkg, cfg["cities"])
    codes = list(cities.municipio_code)
    ok = True

    if args.only in (None, "tables"):
        shares = supply_shares(gpkg, codes)
        intakes = surface_intakes(gpkg, codes, shares, cfg)
        table = check(cities, shares, intakes, cfg["limits"])
        names = cities[["rank", "municipio_code", "municipio_name"]]
        for name, t in (("cities", table), ("shares", names.merge(shares, on="municipio_code")),
                        ("intakes", names.merge(intakes, on="municipio_code"))):
            t.to_csv(out / f"{name}.csv", index=False, float_format="%.6g", encoding="utf-8-sig")
        print(f"tables: {out} ({int((table.n_flags > 0).sum())} of {len(table)} cities with flags)")
    if args.only in (None, "maps"):
        base = {**cfg["map"], "gpkg": gpkg, "municipios": codes, "output_folder": str(out / "maps")}
        ok &= draw_maps(cfg, "full", base)
        ok &= draw_maps(cfg, "zoom", {**base, **cfg["zoom"]})
    if args.only in (None, "pdf"):
        ok &= run_tool(cfg, "maps_to_pdf.py", write_json(out / "configs" / "pdf.json", {
            "folder": str(out / "maps"), "municipios": codes, "views": ["full", "zoom"], "gpkg": gpkg,
            "output": str(out / "maps.pdf"), "title": cfg["output"]["title"], "author": cfg["output"]["author"]}), "--overwrite")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
