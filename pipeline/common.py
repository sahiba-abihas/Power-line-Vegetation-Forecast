"""Shared config, paths and projection helpers for every pipeline stage."""

from pathlib import Path

import geopandas as gpd
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_RAW = ROOT / "data" / "raw"
DATA_INTERIM = ROOT / "data" / "interim"
DATA_PROCESSED = ROOT / "data" / "processed"

for _folder in (DATA_RAW, DATA_INTERIM, DATA_PROCESSED):
    _folder.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    """Read config.yaml from the repo root."""
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def to_metric(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Reproject to the metric CRS from the config (UTM 17N), for work in meters."""
    return gdf.to_crs(load_config()["crs_metric"])


def to_latlon(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Reproject to lat/lon (EPSG:4326), for export and lat/lon queries."""
    return gdf.to_crs("EPSG:4326")
