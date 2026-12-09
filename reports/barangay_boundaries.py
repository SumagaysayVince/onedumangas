import json
from dataclasses import dataclass
from functools import lru_cache
from math import cos, radians
from pathlib import Path


BOUNDARY_FILE = Path(__file__).parent / 'static' / 'reports' / 'data' / 'dumangas-barangays.geojson'
BOUNDARY_MARGIN_METERS = 25
METERS_PER_DEGREE = 111_195.08


@dataclass(frozen=True)
class BarangayMatch:
    status: str
    barangay: str | None
    features: tuple[dict, ...]


@lru_cache(maxsize=1)
def barangay_boundaries():
    with BOUNDARY_FILE.open(encoding='utf-8') as source:
        return json.load(source)['features']


def _ring_relation(ring, longitude, latitude, longitude_scale, radius_squared):
    """Find containment and proximity to a ring in local meter coordinates."""
    inside = near = False
    previous_x = (ring[0][0] - longitude) * longitude_scale
    previous_y = (ring[0][1] - latitude) * METERS_PER_DEGREE
    for ring_longitude, ring_latitude in ring[1:]:
        x = (ring_longitude - longitude) * longitude_scale
        y = (ring_latitude - latitude) * METERS_PER_DEGREE
        dx, dy = x - previous_x, y - previous_y
        if (y > 0) != (previous_y > 0) and previous_x - dx * previous_y / dy > 0:
            inside = not inside

        if not near:
            length_squared = dx * dx + dy * dy
            projection = -(previous_x * dx + previous_y * dy) / length_squared if length_squared else 0
            projection = max(0, min(1, projection))
            distance_squared = (previous_x + projection * dx) ** 2 + (previous_y + projection * dy) ** 2
            near = distance_squared <= radius_squared

        previous_x, previous_y = x, y

    return inside, near


def _polygon_relation(polygon, longitude, latitude, longitude_scale, radius_squared):
    outer, *holes = polygon
    inside, near = _ring_relation(outer, longitude, latitude, longitude_scale, radius_squared)
    for hole in holes:
        in_hole, near_hole = _ring_relation(hole, longitude, latitude, longitude_scale, radius_squared)
        inside = inside and not in_hole
        near = near or near_hole
    return inside, near


def locate_barangay(latitude, longitude, accuracy=None):
    latitude, longitude = float(latitude), float(longitude)
    radius = max(BOUNDARY_MARGIN_METERS, accuracy or 0)
    longitude_scale = METERS_PER_DEGREE * cos(radians(latitude))
    search_lng = radius / longitude_scale
    search_lat = radius / METERS_PER_DEGREE
    candidates = []
    containing = []
    near_boundary = False

    for feature in barangay_boundaries():
        west, south, east, north = feature['bbox']
        if not (west - search_lng <= longitude <= east + search_lng
                and south - search_lat <= latitude <= north + search_lat):
            continue
        geometry = feature['geometry']
        polygons = geometry['coordinates'] if geometry['type'] == 'MultiPolygon' else [geometry['coordinates']]
        relations = [
            _polygon_relation(polygon, longitude, latitude, longitude_scale, radius * radius)
            for polygon in polygons
        ]
        inside = any(in_polygon for in_polygon, _ in relations)
        near = any(near_polygon for _, near_polygon in relations)
        if inside or near:
            candidates.append(feature)
        if inside:
            containing.append(feature['properties']['barangay'])
        near_boundary = near_boundary or near

    if len(containing) == 1 and not near_boundary:
        return BarangayMatch('matched', containing[0], tuple(candidates))
    if candidates:
        return BarangayMatch('ambiguous', None, tuple(candidates))
    return BarangayMatch('outside', None, ())
