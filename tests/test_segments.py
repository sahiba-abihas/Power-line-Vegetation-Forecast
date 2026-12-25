"""Checks on the stage 2 output. Run stages 1 and 2 first, then: pytest -q"""

import geopandas as gpd
import pytest
from shapely import LineString

from pipeline.common import DATA_INTERIM, DATA_RAW, load_config, to_metric
from pipeline.s02_lines_segments import MIN_TAIL_M, cut

STEP = load_config()["segment_length_m"]


def read(path):
    if not path.exists():
        pytest.skip(f"{path.name} is missing: run stages 1 and 2 first")
    return gpd.read_file(path)


@pytest.fixture(scope="module")
def segments():
    return read(DATA_INTERIM / "segments.gpkg")


def test_segment_lengths(segments):
    assert segments.length.min() > 0
    assert segments.length.max() <= STEP + MIN_TAIL_M


def test_ids_are_unique(segments):
    assert segments["segment_id"].is_unique


def test_total_length_matches_clipped_lines(segments):
    """Recompute the clipped length from the raw download, not from stage 2 code."""
    boundary = read(DATA_INTERIM / "boundary.gpkg").union_all()
    raw = read(DATA_RAW / "osm_power_lines.gpkg")
    raw = raw[raw.geom_type.isin(["LineString", "MultiLineString"])]
    lines = to_metric(raw).geometry
    lines = lines[~lines.normalize().to_wkb().duplicated()]
    expected = lines.intersection(boundary).length.sum()
    assert segments.length.sum() == pytest.approx(expected, rel=0.01)


def test_corridors_match_segments(segments):
    corridors = read(DATA_INTERIM / "corridors.gpkg")
    assert list(corridors["segment_id"]) == list(segments["segment_id"])
    assert corridors.is_valid.all() and not corridors.is_empty.any()


@pytest.mark.parametrize(
    "length, expected",
    [(50, [50]), (100, [100]), (110, [110]), (120, [100, 20]), (315, [100, 100, 115])],
)
def test_cut(length, expected):
    parts = cut(LineString([(0, 0), (length, 0)]))
    assert [part.length for part in parts] == pytest.approx(expected)
