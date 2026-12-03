# urban-dependency — who depends on each piece of land for water

```bash
cp urban_dependency.example.toml urban_dependency.local.toml    # then edit: database, year, cell
python urban_dependency.py --config urban_dependency.local.toml [--force]
```

From the Atlas Águas database (ANA 2021, harmonized T2), surface water only:

1. the urban population of each supply system is split equally among its surface intakes;
2. the contributing area of an intake is its catchment and the areas transferred into it;
3. the population of each intake is spread evenly over the cells of its area;
4. all intakes are summed, so the cells add up to the population served (the run stops if not).

| Result (in `outputs/`, git-ignored) | Holds |
|---|---|
| `<name>.tif` | Inhabitants per cell (float32, 0 = no data), South America Albers, 1 km |
| `<name>.gpkg` | `intakes` (points) and `areas` (contributing areas), with the population served |
| `<name>.meta.json` | Database, options and code it was computed from; totals |

A value is a share of people, not a head count on the spot: a city that drinks from a large basin adds
little to each cell. Errors in the catchments of the database pass to the raster.

The maps are drawn by `report-01/urban_supply.py`, for `report-01/documents/urban-supply-catalog/`.
