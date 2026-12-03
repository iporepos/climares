# atlas-aguas — checks of the Atlas Águas database

`municipio_checks.py` checks the urban water supply of chosen cities: the largest of Brazil or of one
state, or a list of IBGE codes. It writes the tables `cities.csv` (with flags), `shares.csv` and
`intakes.csv`, a full and a zoom map of each city, and one PDF of the maps.

```bash
cp municipio_checks.example.toml municipio_checks.local.toml    # then edit
python municipio_checks.py --config municipio_checks.local.toml [--only tables|maps|pdf]
```

The maps come from the separate build-atlasaguas repository, whose scripts are called and never
changed. A flag is a reason to look at a map, not a proven error.

The documents built on this tool are in `report-01/documents/` (`atlas-capitals/`, `atlas-rs/`).
