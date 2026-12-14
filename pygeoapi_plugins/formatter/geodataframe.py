# =================================================================
#
# Authors: Benjamin Webb <bwebb@lincolninst.edu>
#
# Copyright (c) 2026 Lincoln Institute of Land Policy
#
# Permission is hereby granted, free of charge, to any person
# obtaining a copy of this software and associated documentation
# files (the "Software"), to deal in the Software without
# restriction, including without limitation the rights to use,
# copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the
# Software is furnished to do so, subject to the following
# conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
# OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
# HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
# WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
# FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
# OTHER DEALINGS IN THE SOFTWARE.
#
# =================================================================
"""GeoDataFrame construction for formatters written by GeoPandas

A faster `geopandas.GeoDataFrame.from_features`, for feature collections
from any provider, and in particular the unread `GeoJSONFeature` text
from `PostgreSQLGeoJSONProvider`.
"""

import itertools
from collections import defaultdict

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely import GeometryType
from shapely.errors import GEOSException
from shapely.geometry import shape

from pygeoapi_plugins.formatter.json_ import gc_paused, read_feature

# GeoJSON geometry types that shapely builds from ragged coordinate arrays,
# with the number of list levels between each geometry and its positions
_RAGGED = {
    'Point': (GeometryType.POINT, 0),
    'LineString': (GeometryType.LINESTRING, 1),
    'MultiPoint': (GeometryType.MULTIPOINT, 1),
    'Polygon': (GeometryType.POLYGON, 2),
    'MultiLineString': (GeometryType.MULTILINESTRING, 2),
    'MultiPolygon': (GeometryType.MULTIPOLYGON, 3),
}


def from_features(data: dict, crs=None) -> gpd.GeoDataFrame:
    """
    Build a GeoDataFrame from a GeoJSON FeatureCollection, as
    `geopandas.GeoDataFrame.from_features` does.

    Unread `GeoJSONFeature` objects are parsed straight from their text,
    and geometries are built in bulk, one geometry type at a time.

    :param data: `dict` of GeoJSON FeatureCollection
    :param crs: CRS of the geometries, optional

    :returns: `geopandas.GeoDataFrame`
    """
    with gc_paused():
        features = [read_feature(f) for f in data['features']]
        geometries = _geometries([f['geometry'] for f in features])
        rows = [
            {'geometry': None, **(f['properties'] or {})} for f in features
        ]

    frame = pd.DataFrame(rows)
    frame['geometry'] = gpd.GeoSeries(geometries, index=frame.index)
    return gpd.GeoDataFrame(frame, geometry='geometry', crs=crs)


def _geometries(geometries: list) -> np.ndarray:
    """
    Shapely geometries for GeoJSON geometries, built together by type

    :param geometries: `list` of GeoJSON geometry `dict` or `None`

    :returns: `numpy.ndarray` of shapely geometries or `None`
    """
    by_type = defaultdict(list)
    for i, geometry in enumerate(geometries):
        if geometry:
            by_type[geometry['type']].append(i)

    output = np.full(len(geometries), None, dtype=object)
    for type_, indices in by_type.items():
        group = [geometries[i] for i in indices]
        try:
            output[indices] = _ragged(type_, group)
        except (KeyError, TypeError, ValueError, GEOSException):
            # Other types, mixed dimensions or empty geometries
            output[indices] = [shape(geometry) for geometry in group]

    return output


def _ragged(type_: str, geometries: list) -> np.ndarray:
    """
    Shapely geometries of one GeoJSON type, from one array of all their
    positions and the offsets that divide it

    :param type_: GeoJSON geometry type
    :param geometries: `list` of GeoJSON geometry `dict` of that type

    :returns: `numpy.ndarray` of shapely geometries
    """
    geometry_type, depth = _RAGGED[type_]
    parts = [geometry['coordinates'] for geometry in geometries]

    # Offsets from the outermost list inwards; shapely wants them innermost
    # first
    offsets = []
    for _ in range(depth):
        lengths = [len(part) for part in parts]
        offsets.append(np.cumsum([0, *lengths]))
        parts = list(itertools.chain.from_iterable(parts))

    coords = np.array(parts, dtype=float)
    if coords.ndim != 2 or coords.shape[1] not in (2, 3):
        raise ValueError('Positions must have 2 or 3 coordinates')

    return shapely.from_ragged_array(
        geometry_type, coords, tuple(reversed(offsets)) or None
    )
