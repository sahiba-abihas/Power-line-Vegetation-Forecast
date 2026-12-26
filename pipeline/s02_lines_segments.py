"""Stage 2: cut the county's OpenStreetMap power lines into ~100 m segments.

Run from the repo root: python -m pipeline.s02_lines_segments [--force]
"""

import argparse
import sys
import time

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import osmnx as ox
import pandas as pd
import requests
from osmnx._errors import ResponseStatusCodeError
from shapely import Point
from shapely.ops import substring

from pipeline.common import DATA_INTERIM, DATA_RAW, load_config, to_latlon, to_metric

BOUNDARY = DATA_INTERIM / "boundary.gpkg"
RAW = DATA_RAW / "osm_power_lines.gpkg"
SEGMENTS = DATA_INTERIM / "segments.gpkg"
CORRIDORS = DATA_INTERIM / "corridors.gpkg"
PLOT = DATA_INTERIM / "segments.png"

LINE_TYPES = {"line": "transmission", "minor_line": "distribution"}
COLORS = {"transmission": "#c2410c", "distribution": "#1d6fb8"}
MIN_TAIL_M = 20.0
RETRY_WAITS_S = [15, 30, 60]  # the public OSM server is sometimes at capacity


def cut(line, step=100.0, min_tail=MIN_TAIL_M):
    """Cut a line every `step` meters, merging a short tail into the previous piece."""
    edges = list(np.arange(0, line.length, step)) + [line.length]
    parts = [substring(line, a, b) for a, b in zip(edges[:-1], edges[1:])]
    if len(parts) > 1 and parts[-1].length < min_tail:
        parts[-2] = substring(line, edges[-3], line.length)
        parts.pop()
    return parts


def download_lines(boundary: gpd.GeoDataFrame) -> None:
    """Save every OSM power line that touches the county, with all its tags."""
    ox.settings.use_cache = False  # avoid a cache/ folder; --force gets fresh data
    polygon = to_latlon(boundary).union_all()
    for wait in [*RETRY_WAITS_S, None]:
        try:
            raw = ox.features_from_polygon(polygon, tags={"power": list(LINE_TYPES)})
            break
        except (ResponseStatusCodeError, requests.RequestException) as err:
            reason = str(err).splitlines()[0]
            if wait is None:
                sys.exit(f"OpenStreetMap download failed. Try again later.\n{reason}")
            print(f"Download failed ({reason}). Retrying in {wait} s.", flush=True)
            time.sleep(wait)
    raw = raw.reset_index().rename(columns={"id": "osm_id"})
    # GeoPackage column names ignore case, so FIXME and fixme would collide.
    raw = raw.loc[:, ~raw.columns.str.lower().duplicated()]
    raw.to_file(RAW, driver="GPKG")


def clean_lines(raw: gpd.GeoDataFrame, boundary: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Return single-part lines in meters, clipped to the county, in a stable order."""
    lines = raw[raw.geom_type.isin(["LineString", "MultiLineString"])].copy()
    lines["line_type"] = lines["power"].map(LINE_TYPES)
    if "voltage" not in lines:
        lines["voltage"] = ""
    lines["voltage"] = lines["voltage"].fillna("").astype(str)
    lines = lines[["osm_id", "line_type", "voltage", "geometry"]]
    lines = to_metric(lines.explode(ignore_index=True))

    # Number the original parts, so clipped pieces can be put back in line order.
    lines["part"] = lines.groupby("osm_id").cumcount()
    originals = lines.geometry
    clipped = gpd.clip(lines, boundary, keep_geom_type=True)
    clipped = clipped.explode(index_parts=False)
    clipped["start"] = [
        originals.loc[i].project(Point(geom.coords[0]))
        for i, geom in clipped.geometry.items()
    ]
    clipped = clipped.sort_values(["osm_id", "part", "start"], ignore_index=True)

    # normalize() makes the same line drawn in the opposite direction match too.
    duplicate = clipped.normalize().to_wkb().duplicated()
    return clipped.loc[~duplicate].drop(columns=["part", "start"]).reset_index(drop=True)


def make_segments(lines: gpd.GeoDataFrame, step: float) -> gpd.GeoDataFrame:
    """Cut ordered lines into segments and number them."""
    segments = pd.DataFrame(lines)
    segments["geometry"] = [cut(line, step) for line in lines.geometry]
    segments = segments.explode("geometry", ignore_index=True)
    segments = gpd.GeoDataFrame(segments, geometry="geometry", crs=lines.crs)
    segments["segment_id"] = [f"SEG-{n:05d}" for n in range(1, len(segments) + 1)]
    segments["length_m"] = segments.length
    return segments[
        ["segment_id", "line_type", "voltage", "osm_id", "length_m", "geometry"]
    ]


def print_summary(raw, lines, segments) -> None:
    raw_type = raw["power"].map(LINE_TYPES)
    summary = pd.DataFrame(
        {
            "raw_lines": raw.groupby(raw_type).size(),
            "raw_km": to_metric(raw).length.groupby(raw_type).sum() / 1000,
            "clipped_km": lines.length.groupby(lines["line_type"]).sum() / 1000,
            "segments": segments.groupby("line_type").size(),
        }
    ).reindex(list(COLORS)).fillna(0)
    summary = summary.astype({"raw_lines": int, "segments": int})
    print(summary.round(1).to_string())
    before, after = lines.length.sum(), segments["length_m"].sum()
    print(f"Total length before cutting: {before / 1000:,.3f} km")
    print(f"Total length after cutting:  {after / 1000:,.3f} km")
    print(f"Longest segment: {segments['length_m'].max():.2f} m")


def save_plot(segments, boundary) -> None:
    ax = to_latlon(boundary).plot(facecolor="#f5f5f2", edgecolor="#888", figsize=(11, 11))
    latlon = to_latlon(segments)
    for line_type, color in COLORS.items():
        subset = latlon[latlon["line_type"] == line_type]
        if len(subset):
            label = f"{line_type} ({len(subset):,} segments)"
            subset.plot(ax=ax, color=color, linewidth=1.1, label=label)
    ax.legend(loc="lower left")
    ax.set(title="Power line segments", xlabel="Longitude", ylabel="Latitude")
    plt.savefig(PLOT, dpi=180, bbox_inches="tight")
    plt.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--force", action="store_true", help="download again and redo existing output"
    )
    args = parser.parse_args()

    outputs = [SEGMENTS, CORRIDORS, PLOT]
    if all(path.exists() for path in outputs) and not args.force:
        print(f"Output already exists, skipping: {SEGMENTS} (use --force to redo)")
        return
    if not BOUNDARY.exists():
        sys.exit("No county boundary yet. Run python -m pipeline.s01_boundary first.")

    config = load_config()
    boundary = gpd.read_file(BOUNDARY)
    if RAW.exists() and not args.force:
        print(f"Using existing download: {RAW}")
    else:
        download_lines(boundary)
        print(f"Saved: {RAW}")
    raw = gpd.read_file(RAW)

    lines = clean_lines(raw, boundary)
    segments = make_segments(lines, config["segment_length_m"])
    corridors = segments.copy()
    corridors["geometry"] = segments.buffer(
        config["corridor_buffer_m"], cap_style="flat"
    )

    segments.to_file(SEGMENTS, driver="GPKG")
    corridors.to_file(CORRIDORS, driver="GPKG")
    save_plot(segments, boundary)
    print_summary(raw, lines, segments)
    for path in outputs:
        print(f"Saved: {path}")


if __name__ == "__main__":
    main()
