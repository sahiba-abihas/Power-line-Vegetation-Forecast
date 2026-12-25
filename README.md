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
