# =================================================================
#
# Authors: Ben Webb <bwebb@lincolninst.edu>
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

import gc

import geopandas as gpd
import orjson
import pandas as pd
import pytest

from pygeoapi_plugins.formatter.geodataframe import from_features
from pygeoapi_plugins.formatter.json_ import (
    GeoJSONFeature,
    GeoJSONGeometry,
    gc_paused,
    read_feature,
)

RING = [[0, 0], [1, 0], [1, 1], [0, 0]]
HOLE = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.2]]

GEOMETRIES = [
    {'type': 'Point', 'coordinates': [125.6, 10.1]},
    {'type': 'Point', 'coordinates': [1, 2, 3]},
    {'type': 'Point', 'coordinates': []},
    {'type': 'LineString', 'coordinates': [[0, 0], [1.5, 2.5]]},
    {'type': 'LineString', 'coordinates': []},
    {'type': 'MultiPoint', 'coordinates': [[0, 0], [1, 1]]},
    {'type': 'Polygon', 'coordinates': [RING, HOLE]},
    {'type': 'Polygon', 'coordinates': []},
    {
        'type': 'MultiLineString',
        'coordinates': [[[0, 0], [1, 1]], [[2, 2], [3, 3], [4, 4]]],
    },
    {'type': 'MultiPolygon', 'coordinates': [[RING], [RING, HOLE]]},
    {
        'type': 'GeometryCollection',
        'geometries': [{'type': 'Point', 'coordinates': [0, 0]}],
    },
    None,
]


@pytest.fixture()
def features():
    return [
        {
            'type': 'Feature',
            'id': i,
            'geometry': geometry,
            # One feature with null properties, as from_features allows
            'properties': None if i == 3 else {'n': i, 'name': f'f{i}'},
        }
        for i, geometry in enumerate(GEOMETRIES)
    ]


def _assert_matches_geopandas(features, data):
    expected = gpd.GeoDataFrame.from_features(
        {'type': 'FeatureCollection', 'features': features}, crs='OGC:CRS84'
    )
    result = from_features(data, crs='OGC:CRS84')

    assert list(result.columns) == list(expected.columns)
    assert result.crs == expected.crs
    pd.testing.assert_frame_equal(
        result.drop(columns='geometry'), expected.drop(columns='geometry')
    )
    for got, want in zip(result.geometry, expected.geometry):
        if want is None:
            assert got is None
        else:
            assert got.geom_type == want.geom_type
            assert got.equals_exact(want, 0) or (
                got.is_empty and want.is_empty
            )


def _collection(features):
    return {'type': 'FeatureCollection', 'features': features}


def test_from_features_dicts(features):
    _assert_matches_geopandas(features, _collection(features))


def test_from_features_geojson_feature(features):
    lazy = [GeoJSONFeature(orjson.dumps(f)) for f in features]
    _assert_matches_geopandas(features, _collection(lazy))

    # Read straight from the text, leaving the features unread
    assert not any(f._loaded for f in lazy)


def test_from_features_read_geojson_feature(features):
    lazy = [GeoJSONFeature(orjson.dumps(f)) for f in features]
    lazy[0]['properties']['name'] = 'changed'
    features[0]['properties']['name'] = 'changed'

    _assert_matches_geopandas(features, _collection(lazy))


def test_from_features_geojson_geometry(features):
    data = _collection(
        [
            {**f, 'geometry': GeoJSONGeometry(orjson.dumps(f['geometry']))}
            if f['geometry']
            else f
            for f in features
        ]
    )
    _assert_matches_geopandas(features, data)


def test_from_features_mixed_dimensions():
    features = [
        {
            'type': 'Feature',
            'geometry': {'type': 'LineString', 'coordinates': coordinates},
            'properties': {},
        }
        for coordinates in ([[0, 0], [1, 1]], [[0, 0, 0], [1, 1, 1]])
    ]
    _assert_matches_geopandas(features, _collection(features))


def test_read_feature():
    feature = {'type': 'Feature', 'geometry': None, 'properties': {'a': 1}}
    assert read_feature(feature) is feature

    lazy = GeoJSONFeature(orjson.dumps(feature))
    assert read_feature(lazy) == feature
    assert not lazy._loaded


def test_gc_paused():
    assert gc.isenabled()
    with gc_paused():
        assert not gc.isenabled()
    assert gc.isenabled()

    gc.disable()
    try:
        with gc_paused():
            pass
        assert not gc.isenabled()
    finally:
        gc.enable()
