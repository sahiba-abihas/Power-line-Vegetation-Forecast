"""List the county's tree species and map their density against the power lines.

Sources:
- US Forest Service BIGMAP 2018: modeled live tree biomass per species, 30 m
- City of Pittsburgh Trees: city-managed trees only, not updated since 2020

"Density" here means live tree biomass in tons per acre, not a count of trees.

Run stages 1 and 2 first, then: python -m pipeline.tree_species [--force]
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
import requests
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from rasterio.features import geometry_mask

from pipeline.common import DATA_INTERIM, DATA_PROCESSED, DATA_RAW

BIGMAP = (
    "https://imagery.geoplatform.gov/iipp/rest/services/Vegetation/"
    "USFS_FIA_BIGMAP_AboveGroundBiomass/ImageServer"
)
CITY_API = "https://data.wprdc.org/api/3/action/datastore_search_sql"
CITY_TABLE = "1515a93c-73e3-4425-9b35-1cd11b2196da"
NOT_TREES = ("vacant", "stump", "unknown", "other")

CACHE = DATA_RAW / "tree_species"
SPECIES_TXT = DATA_PROCESSED / "allegheny_tree_species.txt"
OVERLAY_PNG = DATA_PROCESSED / "tree_density_vs_wires.png"
SPECIES_PNG = DATA_PROCESSED / "species_density_vs_wires.png"

TOTAL = 0  # BIGMAP species code for all species together
SCREEN_M, DETAIL_M = 90, 30
N_MAPS = 6
NOTE = (
    "Trees: US Forest Service BIGMAP 2018, modeled at 30 m. It maps forest, so pale areas "
    "can still have street and yard trees.\n"
    "Lines: OpenStreetMap; distribution lines are mostly unmapped."
)
GREENS = LinearSegmentedColormap.from_list(
    "trees", ["#f7f7f4", "#cfe5cb", "#8fc48d", "#469a50", "#12682c", "#04401a"]
)
WIRES = {"transmission": "#e8590c", "distribution": "#1d6fb8"}


def get(url, params):
    """GET with a few retries, since these are shared public servers."""
    for wait in (3, 10, None):
        try:
            response = requests.get(url, params=params, timeout=60)
            response.raise_for_status()
            # These servers can report an error with a normal status code.
            if response.content[:9] == b'{"error":':
                raise requests.RequestException(response.text[:300])
            return response
        except requests.RequestException as err:
            if wait is None:
                sys.exit(f"Download failed. Try again later.\n{err}")
            time.sleep(wait)


def species_catalog() -> pd.DataFrame:
    path = CACHE / "catalog.json"
    if not path.exists():
        params = {
            "where": "1=1",
            "outFields": "objectid,spcd,genus,species,common_name",
            "returnGeometry": "false",
            "resultRecordCount": 2000,
            "f": "json",
        }
        path.write_text(get(f"{BIGMAP}/query", params).text)
    rows = [f["attributes"] for f in json.loads(path.read_text())["features"]]
    return pd.DataFrame(rows).set_index("spcd").sort_index()


def fetch_raster(code, object_id, bounds, res):
    """Download one species layer for the county's bounding box."""
    path = CACHE / f"{code:04d}_{res}m.tif"
    if path.exists():
        return path
    x0, y0, x1, y1 = bounds
    params = {
        "bbox": f"{x0},{y0},{x1},{y1}",
        "bboxSR": 32617,
        "imageSR": 32617,
        "size": f"{round((x1 - x0) / res)},{round((y1 - y0) / res)}",
        "format": "tiff",
        "pixelType": "F32",
        "compression": "LZ77",
        "interpolation": "RSP_NearestNeighbor",
        "mosaicRule": json.dumps(
            {"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [int(object_id)]}
        ),
        "renderingRule": json.dumps({"rasterFunction": "None"}),
        "f": "image",
    }
    response = get(f"{BIGMAP}/exportImage", params)
    if "tiff" not in response.headers.get("content-type", ""):
        sys.exit(f"The Forest Service server did not return a map: {response.text[:200]}")
    path.write_bytes(response.content)
    return path


def read_raster(path, boundary):
    """Return tons per acre as an array, with cells outside the county as NaN."""
    with rasterio.open(path) as src:
        data = np.nan_to_num(src.read(1).astype("float64"))
        outside = geometry_mask(boundary.geometry, data.shape, src.transform)
        return np.where(outside, np.nan, np.clip(data, 0, None)), src.transform, src.bounds


def city_counts() -> pd.DataFrame:
    path = CACHE / "city_trees.json"
    if not path.exists():
        sql = (
            "SELECT common_name, scientific_name, COUNT(*) AS n "
            f'FROM "{CITY_TABLE}" GROUP BY 1, 2'
        )
        path.write_text(get(CITY_API, {"sql": sql}).text)
    table = pd.DataFrame(json.loads(path.read_text())["result"]["records"])
    table["n"] = table["n"].astype(int)
    names = table["common_name"].fillna("unknown")
    table = table[~names.str.lower().str.startswith(NOT_TREES)]
    return table.sort_values(["n", "common_name"], ascending=[False, True])


def sample_lines(segments, step=30.0) -> pd.DataFrame:
    """Points every ~30 m along the segments, tagged with the line type."""
    xs, ys, kinds = [], [], []
    for row in segments.itertuples():
        n = max(1, round(row.length_m / step))
        for distance in (np.arange(n) + 0.5) * row.length_m / n:
            point = row.geometry.interpolate(distance)
            xs.append(point.x)
            ys.append(point.y)
            kinds.append(row.line_type)
    return pd.DataFrame({"x": xs, "y": ys, "line_type": kinds})


def at_points(data, transform, points):
    rows, cols = rasterio.transform.rowcol(transform, points["x"], points["y"])
    rows = np.clip(rows, 0, data.shape[0] - 1)
    cols = np.clip(cols, 0, data.shape[1] - 1)
    return data[rows, cols]


def draw_wires(ax, segments, width):
    for kind, color in WIRES.items():
        subset = segments[segments["line_type"] == kind]
        subset.plot(ax=ax, color="white", linewidth=width * 2.4)
    for kind, color in WIRES.items():
        subset = segments[segments["line_type"] == kind]
        subset.plot(ax=ax, color=color, linewidth=width)


def frame(ax, boundary, title):
    boundary.boundary.plot(ax=ax, color="#666", linewidth=0.8)
    x0, y0, x1, y1 = boundary.total_bounds
    ax.set_xlim(x0 - 500, x1 + 500)
    ax.set_ylim(y0 - 500, y1 + 500)
    ax.set_title(title, loc="left", fontsize=12, color="#191919")
    ax.set_axis_off()


def wire_legend(fig, y):
    handles = [Line2D([], [], color=c, linewidth=2.5, label=k) for k, c in WIRES.items()]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.03, y), ncols=2,
               frameon=False, fontsize=11)


def plot_overlay(total, bounds, segments, boundary):
    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
    fig, axes = plt.subplots(1, 2, figsize=(17, 8.6))
    boundary.plot(ax=axes[0], color="#f7f7f4")
    draw_wires(axes[0], segments, 0.9)
    frame(axes[0], boundary, "Power lines only")
    top = np.nanpercentile(total, 99)
    image = axes[1].imshow(total, extent=extent, cmap=GREENS, vmin=0, vmax=top)
    draw_wires(axes[1], segments, 0.9)
    frame(axes[1], boundary, "Tree density, all species, with power lines on top")
    fig.subplots_adjust(left=0.02, right=0.98, top=0.9, bottom=0.12, wspace=0.03)
    bar = fig.colorbar(image, cax=fig.add_axes((0.62, 0.075, 0.26, 0.018)),
                       orientation="horizontal", extend="max")
    bar.set_label("Live tree biomass (tons per acre)")
    bar.outline.set_visible(False)
    wire_legend(fig, 0.05)
    fig.suptitle("Tree density and power lines, Allegheny County", x=0.02, ha="left",
                 fontsize=17)
    fig.text(0.02, 0.008, NOTE,
             fontsize=10, color="#666")
    fig.savefig(OVERLAY_PNG, dpi=170, facecolor="white")
    plt.close(fig)


def plot_species(maps, segments, boundary):
    fig, axes = plt.subplots(2, 3, figsize=(17, 12.2))
    top = max(np.nanpercentile(data, 99) for _, data, _ in maps)
    for ax, (title, data, bounds) in zip(axes.flat, maps):
        extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)
        image = ax.imshow(data, extent=extent, cmap=GREENS, vmin=0, vmax=top)
        draw_wires(ax, segments, 0.55)
        frame(ax, boundary, title)
    fig.subplots_adjust(left=0.02, right=0.98, top=0.91, bottom=0.09, wspace=0.03, hspace=0.1)
    bar = fig.colorbar(image, cax=fig.add_axes((0.62, 0.06, 0.26, 0.013)),
                       orientation="horizontal", extend="max")
    bar.set_label("Live tree biomass (tons per acre), same scale on every map")
    bar.outline.set_visible(False)
    wire_legend(fig, 0.04)
    fig.suptitle("Where the most common tree species grow, with power lines on top",
                 x=0.02, ha="left", fontsize=17)
    fig.text(0.02, 0.006, NOTE,
             fontsize=10, color="#666")
    fig.savefig(SPECIES_PNG, dpi=150, facecolor="white")
    plt.close(fig)


def write_text(table, city, near, coverage):
    lines = [
        "TREE SPECIES IN ALLEGHENY COUNTY, PA",
        "",
        "1. WHOLE COUNTY (US Forest Service BIGMAP, 2014-2018 data)",
        "Modeled from forest plots and satellite images, not a tree-by-tree survey.",
        "It maps forest, so street and yard trees are mostly missing. Ash may be overstated,",
        "since many ash trees have been killed by the emerald ash borer.",
        "Species near the bottom may not really be present. Share is the percentage of",
        "live tree biomass (weight), so big trees count for more than small ones.",
        "'Near lines' is the same share at mapped transmission lines (top species only).",
        "",
        f"{'Common name':<30}{'Scientific name':<32}{'Type':<11}{'Share':>8}{'Near lines':>12}",
    ]
    for code, row in table.iterrows():
        share = f"{row['share']:.2f}%" if row["share"] >= 0.01 else "<0.01%"
        kind = "evergreen*" if code < 300 else "hardwood"
        close = f"{near[code]:.1f}%" if code in near else ""
        lines.append(f"{row['common_name']:<30}{row['scientific']:<32}{kind:<11}{share:>8}{close:>12}")
    lines += [
        "",
        "* Conifers. A few, such as larch and baldcypress, drop their needles.",
        f"Species listed: {len(table)}",
        "",
        "Average tree density (tons per acre):",
        *[f"  {name:<26}{value:>6.1f}" for name, value in coverage.items()],
        "",
        "2. CITY OF PITTSBURGH TREES (city-managed trees, not updated since 2020)",
        "Counted trees, but mostly street and park trees inside the city only.",
        "Empty planting sites and stumps are left out.",
        "",
        f"{'Common name':<36}{'Scientific name':<40}{'Trees':>7}",
    ]
    for row in city.itertuples():
        lines.append(f"{row.common_name:<36}{row.scientific_name or '':<40}{row.n:>7,}")
    lines += ["", f"Entries listed: {len(city)}   Trees: {city['n'].sum():,}", ""]
    SPECIES_TXT.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="download and redo everything")
    args = parser.parse_args()
    outputs = [SPECIES_TXT, OVERLAY_PNG, SPECIES_PNG]
    if all(p.exists() for p in outputs) and not args.force:
        print(f"Output already exists, skipping: {SPECIES_TXT} (use --force to redo)")
        return
    for needed in (DATA_INTERIM / "boundary.gpkg", DATA_INTERIM / "segments.gpkg"):
        if not needed.exists():
            sys.exit(f"{needed.name} is missing. Run stages 1 and 2 first.")
    CACHE.mkdir(exist_ok=True)
    if args.force:
        for old in [*CACHE.glob("*.tif"), *CACHE.glob("*.json")]:
            old.unlink()

    boundary = gpd.read_file(DATA_INTERIM / "boundary.gpkg")
    segments = gpd.read_file(DATA_INTERIM / "segments.gpkg")
    bounds = boundary.total_bounds
    catalog = species_catalog()

    # Check every species at low resolution, four at a time to go easy on the server.
    with ThreadPoolExecutor(4) as pool:
        paths = list(pool.map(
            lambda item: fetch_raster(item[0], item[1], bounds, SCREEN_M),
            catalog["objectid"].items(),
        ))
    means = {c: np.nanmean(read_raster(p, boundary)[0]) for c, p in zip(catalog.index, paths)}
    catalog["mean"] = pd.Series(means)
    table = catalog[(catalog.index != TOTAL) & (catalog["mean"] > 0)].copy()
    table["share"] = 100 * table["mean"] / table["mean"].sum()
    table["scientific"] = table["genus"] + " " + table["species"]
    table = table.sort_values("mean", ascending=False)
    print(f"Species sum / Forest Service total: {table['mean'].sum() / means[TOTAL]:.3f}")

    # Full detail for the total and the top species.
    top_codes = list(table.index[:N_MAPS])
    with ThreadPoolExecutor(4) as pool:
        detail = dict(zip([TOTAL, *top_codes], pool.map(
            lambda c: fetch_raster(c, catalog.loc[c, "objectid"], bounds, DETAIL_M),
            [TOTAL, *top_codes],
        )))
    total, transform, extent = read_raster(detail[TOTAL], boundary)
    points = sample_lines(segments)
    line_total = at_points(total, transform, points)
    on_transmission = (points["line_type"] == "transmission").to_numpy()
    coverage = {
        "Whole county": np.nanmean(total),
        "At transmission lines": np.nanmean(line_total[on_transmission]),
        "At distribution lines": np.nanmean(line_total[~on_transmission]),
    }
    near, maps = {}, []
    for code in top_codes:
        data, species_transform, species_extent = read_raster(detail[code], boundary)
        values = at_points(data, species_transform, points)[on_transmission]
        near[code] = 100 * np.nanmean(values) / coverage["At transmission lines"]
        name = table.loc[code, "common_name"].capitalize()
        maps.append((f"{name} ({table.loc[code, 'share']:.0f}% of biomass)", data, species_extent))

    city = city_counts()
    write_text(table, city, near, coverage)
    plot_overlay(total, extent, segments, boundary)
    plot_species(maps, segments, boundary)

    print(f"County species: {len(table)}; city entries: {len(city)}, {city['n'].sum():,} trees")
    print(table[["common_name", "share"]].head(12).round(1).to_string())
    for name, value in coverage.items():
        print(f"{name}: {value:.1f} tons per acre")
    for path in outputs:
        print(f"Saved: {path}")


if __name__ == "__main__":
    main()
