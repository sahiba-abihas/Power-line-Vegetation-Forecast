"""Stage 1: save the county outline that later stages clip to.

Run from the repo root: python -m pipeline.s01_boundary [--force]
"""

import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import osmnx as ox

from pipeline.common import DATA_INTERIM, load_config, to_latlon, to_metric

OUT = DATA_INTERIM / "boundary.gpkg"
PLOT = DATA_INTERIM / "boundary.png"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="redo existing output")
    args = parser.parse_args()

    if OUT.exists() and not args.force:
        print(f"Output already exists, skipping: {OUT} (use --force to redo)")
        return

    ox.settings.use_cache = False  # avoid a cache/ folder; --force gets fresh data
    place = load_config()["place"]
    boundary = to_metric(ox.geocode_to_gdf(place)[["geometry"]])
    boundary.to_file(OUT, driver="GPKG")

    latlon = to_latlon(boundary)
    west, south, east, north = latlon.total_bounds
    print(f"Place: {place}")
    print(f"Area: {boundary.area.sum() / 1e6:,.1f} km²")
    print(f"Bounding box: lon {west:.4f} to {east:.4f}, lat {south:.4f} to {north:.4f}")
    print(f"Saved: {OUT}")

    ax = latlon.plot(facecolor="#dde7ee", edgecolor="#22495e", figsize=(8, 8))
    ax.set(title=place, xlabel="Longitude", ylabel="Latitude")
    plt.savefig(PLOT, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved: {PLOT}")


if __name__ == "__main__":
    main()
