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

Run stages from the repo root. Settings are in `config.yaml`.

1. **County boundary** (`pipeline/s01_boundary.py`, planned): gets the Allegheny County outline that later stages clip to.
2. **Power lines to segments** (`pipeline/s02_lines_segments.py`, planned): downloads power lines from OpenStreetMap, cuts them into segments of about 100 m with stable ids, and builds a 10 m corridor around each.
