# Power-line-Vegetation-Forecast

Predicts where trees may grow into power lines in Allegheny County (Pittsburgh) and uses an AI agent to create a weekly trimming plan. The data pipeline cuts the county's mapped power lines into segments of about 100 m, so that each segment can be given its own forecast and the agent can plan trimming around the ones at risk.

## Setup

```bash
mamba env create -f environment.yml   # or: conda env create -f environment.yml
conda activate powerline-veg
cp .env.example .env                  # then fill in your own values
earthengine authenticate              # opens a browser sign-in
```

`.env` holds API keys and project IDs, and `data/` holds downloaded and generated files. Neither is in git.

## Pipeline stages

Run stages from the repo root, in order. Settings are in `config.yaml`. A stage skips its work if its output already exists; add `--force` to redo it. If you redo stage 1, redo stage 2 as well.

1. **County boundary** (`python -m pipeline.s01_boundary`): saves the Allegheny County outline that later stages clip to, in `data/interim/boundary.gpkg`.
2. **Power lines to segments** (`python -m pipeline.s02_lines_segments`): downloads power lines from OpenStreetMap and cuts them into segments of about 100 m (`data/interim/segments.gpkg`), with a corridor reaching 10 m either side of each (`data/interim/corridors.gpkg`).

After stage 2, check the output with `pytest -q`.

### Tree species

`python -m pipeline.tree_species` (after stages 1 and 2) downloads about 70 MB of tree data and saves to `data/processed/`:

- `allegheny_tree_species.txt`: species in the county, plus the City of Pittsburgh's own tree counts
- `tree_density_vs_wires.png`: power lines beside a map of tree density with the lines on top
- `species_density_vs_wires.png`: the same overlay for the six most common species

Density is modeled live tree biomass in tons per acre, not a count of trees. The 30 m maps are too coarse to show whether a tree is close to a wire.
