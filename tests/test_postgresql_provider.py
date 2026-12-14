# =================================================================
#
# Authors: Just van den Broecke <justb4@gmail.com>
#          Tom Kralidis <tomkralidis@gmail.com>
#          John A Stevenson <jostev@bgs.ac.uk>
#          Colin Blackburn <colb@bgs.ac.uk>
#          Francesco Bartoli <xbartolone@gmail.com>
#
# Copyright (c) 2019 Just van den Broecke
# Copyright (c) 2024 Tom Kralidis
# Copyright (c) 2022 John A Stevenson and Colin Blackburn
# Copyright (c) 2023 Francesco Bartoli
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

# Needs to be run like: python3 -m pytest
# See pygeoapi/provider/sql.py for instructions on setting up
# test database in Docker

import os

import pytest
from pygeoapi.crs import create_crs_transform_spec
from pygeoapi.provider.base import (
    ProviderItemNotFoundError,
    ProviderQueryError,
)
from pygeoapi.provider.sql import PostgreSQLProvider
from pygeofilter.parsers.ecql import parse
from sqlalchemy.engine import Connection
from sqlalchemy.exc import ProgrammingError

from pygeoapi_plugins.provider.postgresql import (
    PostgreSQLGeoJSONProvider,
    PseudoPostgreSQLProvider,
)

PASSWORD = os.environ.get('POSTGRESQL_PASSWORD', 'postgres')
DEFAULT_CRS = 'http://www.opengis.net/def/crs/OGC/1.3/CRS84'


@pytest.fixture()
def config():
    return {
        'name': 'PostgreSQL',
        'type': 'feature',
        'data': {
            'host': '127.0.0.1',
            'dbname': 'test',
            'user': 'postgres',
            'password': PASSWORD,
            'search_path': ['osm', 'public'],
        },
        'options': {'connect_timeout': 10},
        'id_field': 'osm_id',
        'table': 'hotosm_bdi_waterways',
        'geom_field': 'foo_geom',
    }


def test_valid_connection_options(config):
    if config.get('options'):
        keys = list(config['options'].keys())
        for key in keys:
            assert key in [
                'connect_timeout',
                'tcp_user_timeout',
                'keepalives',
                'keepalives_idle',
                'keepalives_count',
                'keepalives_interval',
            ]


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query(config, provider_class):
    """Testing query for a valid JSON object with geometry"""
    p = provider_class(config)
    feature_collection = p.query()
    assert feature_collection.get('type') == 'FeatureCollection'
    features = feature_collection.get('features')
    assert features is not None
    feature = features[0]
    properties = feature.get('properties')
    assert properties is not None
    geometry = feature.get('geometry')
    assert geometry is not None


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_materialised_view(config, provider_class):
    """Testing query using a materialised view"""
    config_materialised_view = config.copy()
    config_materialised_view['table'] = 'hotosm_bdi_drains'
    provider = provider_class(config_materialised_view)

    # Only ID, width and depth properties should be available
    assert set(provider.get_fields().keys()) == {'osm_id', 'width', 'depth'}


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_with_property_filter(config, provider_class):
    """Test query valid features when filtering by property"""
    p = provider_class(config)
    feature_collection = p.query(properties=[('waterway', 'stream')])
    features = feature_collection.get('features')
    stream_features = list(
        filter(
            lambda feature: feature['properties']['waterway'] == 'stream',
            features,
        )
    )
    assert len(features) == len(stream_features)

    feature_collection = p.query(limit=50)
    features = feature_collection.get('features')
    stream_features = list(
        filter(
            lambda feature: feature['properties']['waterway'] == 'stream',
            features,
        )
    )
    other_features = list(
        filter(
            lambda feature: feature['properties']['waterway'] != 'stream',
            features,
        )
    )
    assert len(features) != len(stream_features)
    assert len(other_features) != 0
    assert feature_collection['numberMatched'] == 14776
    assert feature_collection['numberReturned'] == 50


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_with_paging(config, provider_class):
    """Test query valid features with paging"""
    p = provider_class(config)
    feature_collection = p.query(limit=50)

    assert feature_collection['numberMatched'] == 14776
    assert feature_collection['numberReturned'] == 50

    offset = feature_collection['numberMatched'] - 10

    feature_collection = p.query(offset=offset)
    assert feature_collection['numberMatched'] == 14776
    assert feature_collection['numberReturned'] == 10


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_with_config_properties(config, provider_class):
    """
    Test that query is restricted by properties in the config.
    No properties should be returned that are not requested.
    Note that not all requested properties have to exist in the query result.
    """
    properties_subset = ['name', 'waterway', 'width', 'does_not_exist']
    config.update({'properties': properties_subset})
    properties_subset.append('osm_id')
    provider = provider_class(config)
    assert provider.properties == properties_subset
    result = provider.query()
    feature = result.get('features')[0]
    properties = feature.get('properties')
    for property_name in properties:
        assert property_name in config['properties']


@pytest.mark.parametrize(
    'property_filter, expected',
    [
        ([], 14776),
        ([('waterway', 'stream')], 13930),
        ([('waterway', 'this does not exist')], 0),
    ],
)
@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_hits_with_property_filter(
    config, provider_class, property_filter, expected
):
    """Test query resulttype=hits"""
    provider = provider_class(config)
    results = provider.query(properties=property_filter, resulttype='hits')
    assert results['numberMatched'] == expected


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_count_disabled(config, provider_class):
    """Test numberMatched is omitted when count is disabled"""
    config['count'] = False
    provider = provider_class(config)

    results = provider.query(limit=5)
    assert 'numberMatched' not in results
    assert results['numberReturned'] == 5

    # hits always counts
    results = provider.query(resulttype='hits')
    assert results['numberMatched'] == 14776


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_bbox(config, provider_class):
    """Test query with a specified bounding box"""
    psp = provider_class(config)
    boxed_feature_collection = psp.query(
        bbox=[29.3373, -3.4099, 29.3761, -3.3924]
    )
    assert len(boxed_feature_collection['features']) == 5


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_sortby(config, provider_class):
    """Test query with sorting"""
    psp = provider_class(config)
    up = psp.query(sortby=[{'property': 'osm_id', 'order': '+'}])
    assert up['features'][0]['id'] == 13990765
    down = psp.query(sortby=[{'property': 'osm_id', 'order': '-'}])
    assert down['features'][0]['id'] == 620735702

    name = psp.query(sortby=[{'property': 'name', 'order': '+'}])
    assert name['features'][0]['properties']['name'] == 'Agasasa'


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_skip_geometry(config, provider_class):
    """Test query without geometry"""
    provider = provider_class(config)
    result = provider.query(skip_geometry=True)
    feature = result['features'][0]
    assert feature['geometry'] is None


@pytest.mark.parametrize(
    'properties',
    [
        ['name'],
        ['name', 'waterway'],
        ['name', 'waterway', 'this does not exist'],
    ],
)
@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_select_properties(config, provider_class, properties):
    """Test query with selected properties"""
    provider = provider_class(config)
    result = provider.query(select_properties=properties)
    feature = result['features'][0]

    expected = set(provider.get_fields().keys()).intersection(properties)
    assert set(feature['properties'].keys()) == expected


@pytest.mark.parametrize(
    'id_, prev, next_',
    [
        (29701937, 29698243, 29704504),
        (13990765, 13990765, 25469515),  # First item, prev should be id_
        (620735702, 620420337, 620735702),  # Last item, next should be id_
    ],
)
@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_get_simple(config, provider_class, id_, prev, next_):
    """Testing query for a specific object and identifying prev/next"""
    p = provider_class(config)
    result = p.get(id_)
    assert result['id'] == id_
    assert result['geometry']['type'] == 'MultiLineString'
    assert 'properties' in result
    assert result['type'] == 'Feature'
    assert 'foo_geom' not in result['properties']  # geometry is separate

    assert result['prev'] == prev
    assert result['next'] == next_


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_get_with_config_properties(config, provider_class):
    """
    Test that get is restricted by properties in the config.
    No properties should be returned that are not requested.
    Note that not all requested properties have to exist in the query result.
    """
    properties_subset = ['name', 'waterway', 'width', 'does_not_exist']
    config.update({'properties': properties_subset})
    provider = provider_class(config)
    assert provider.properties == properties_subset
    result = provider.get(80835483)
    properties = result.get('properties')
    for property_name in properties:
        assert property_name in config['properties']


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_get_not_existing_item_raise_exception(config, provider_class):
    """Testing query for a not existing object"""
    p = provider_class(config)
    with pytest.raises(ProviderItemNotFoundError):
        p.get(-1)


@pytest.mark.parametrize(
    'cql, expected_ids',
    [
        (
            'osm_id BETWEEN 80800000 AND 80900000',
            [
                80827787,
                80827793,
                80835468,
                80835470,
                80835472,
                80835474,
                80835475,
                80835478,
                80835483,
                80835486,
            ],
        ),
        (
            "osm_id BETWEEN 80800000 AND 80900000 AND waterway = 'stream'",
            [80835470],
        ),
        (
            "osm_id BETWEEN 80800000 AND 80900000 AND waterway ILIKE 'sTrEam'",
            [80835470],
        ),
        (
            "osm_id BETWEEN 80800000 AND 80900000 AND waterway LIKE 's%'",
            [80835470],
        ),
        (
            "osm_id BETWEEN 80800000 AND 80900000 AND name IN ('Muhira', 'Mpanda')",
            [80835468, 80835472, 80835475, 80835478],
        ),
        (
            'osm_id BETWEEN 80800000 AND 80900000 AND name IS NULL',
            [80835474, 80835483],
        ),
        (
            'osm_id BETWEEN 80800000 AND 80900000 AND BBOX(foo_geom, 29, -2.8, 29.2, -2.9)',
            [80827793, 80835470, 80835472, 80835483, 80835489],
        ),
        (
            (
                'osm_id BETWEEN 80800000 AND 80900000 AND '
                'CROSSES(foo_geom,  LINESTRING(29.091 -2.731, 29.253 -2.845))'
            ),
            [80835470, 80835472, 80835489],
        ),
    ],
)
@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_cql(config, provider_class, cql, expected_ids):
    """Test a variety of CQL queries"""
    ast = parse(cql)
    provider = provider_class(config)

    feature_collection = provider.query(filterq=ast)
    assert feature_collection.get('type') == 'FeatureCollection'

    features = feature_collection.get('features')
    ids = [feature['id'] for feature in features]
    assert ids == expected_ids


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_query_cql_properties_bbox_filters(config, provider_class):
    """Test query with CQL, properties and bbox filters"""
    # Arrange
    properties = [('waterway', 'stream')]
    bbox = [29, -2.8, 29.2, -2.9]
    filterq = parse('osm_id BETWEEN 80800000 AND 80900000')
    expected_ids = [80835470]

    # Act
    provider = provider_class(config)
    feature_collection = provider.query(
        filterq=filterq, properties=properties, bbox=bbox
    )

    # Assert
    ids = [feature['id'] for feature in feature_collection.get('features')]
    assert ids == expected_ids


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_get_fields(config, provider_class):
    # Arrange
    expected_fields = {
        'blockage': {'type': 'string', 'format': None},
        'covered': {'type': 'string', 'format': None},
        'depth': {'type': 'string', 'format': None},
        'layer': {'type': 'string', 'format': None},
        'name': {'type': 'string', 'format': None},
        'natural': {'type': 'string', 'format': None},
        'osm_id': {'type': 'integer', 'format': None},
        'tunnel': {'type': 'string', 'format': None},
        'water': {'type': 'string', 'format': None},
        'waterway': {'type': 'string', 'format': None},
        'width': {'type': 'string', 'format': None},
        'z_index': {'type': 'string', 'format': None},
    }

    # Act
    provider = provider_class(config)

    # Assert
    assert provider.get_fields() == expected_fields
    assert provider.fields == expected_fields  # API uses .fields attribute


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_instantiation(config, provider_class):
    """Test attributes are correctly set during instantiation."""
    # Act
    provider = provider_class(config)

    # Assert
    assert provider.name == 'PostgreSQL'
    assert provider.table == 'hotosm_bdi_waterways'
    assert provider.id_field == 'osm_id'


@pytest.mark.parametrize(
    'provider_class', [PseudoPostgreSQLProvider, PostgreSQLGeoJSONProvider]
)
def test_engine_and_table_model_stores(config, provider_class):
    provider0 = provider_class(config)

    # Same config should return same engine and table_model
    provider1 = provider_class(config)
    assert repr(provider1._engine) == repr(provider0._engine)
    assert provider1._engine is provider0._engine
    assert provider1.table_model is provider0.table_model

    # Same database connection details, but different table
    different_table = config.copy()
    different_table.update(table='hotosm_bdi_drains')
    provider2 = provider_class(different_table)
    assert repr(provider2._engine) == repr(provider0._engine)
    assert provider2._engine is provider0._engine
    assert provider2.table_model is not provider0.table_model

    # Although localhost is 127.0.0.1, this should get different engine
    # and also a different table_model, as two databases may have different
    # tables with the same name
    different_host = config.copy()
    different_host['data']['host'] = 'localhost'
    provider3 = provider_class(different_host)
    assert provider3._engine is not provider0._engine
    assert provider3.table_model is not provider0.table_model


def _max_decimals(coordinates):
    """Most decimal places in any coordinate of a geometry"""
    if isinstance(coordinates, (int, float)):
        text = repr(coordinates)
        return len(text.split('.')[1]) if '.' in text else 0
    return max(_max_decimals(c) for c in coordinates)


def test_max_decimal_digits(config):
    default = PostgreSQLGeoJSONProvider(config)
    assert default.max_decimal_digits == 9

    rounded = PostgreSQLGeoJSONProvider({**config, 'max_decimal_digits': 3})
    assert rounded.max_decimal_digits == 3

    def decimals(provider):
        results = provider.query(limit=10)
        return _max_decimals(
            [f['geometry']['coordinates'] for f in results['features']]
        )

    # Providers share the table model, but each keeps its own precision.
    # The test data is stored to 7 decimal places.
    assert decimals(rounded) == 3
    assert decimals(default) == 7

    with pytest.raises(ValueError):
        PostgreSQLGeoJSONProvider({**config, 'max_decimal_digits': -1})


def _flatten(coordinates):
    """Every number in a geometry's coordinates, in order"""
    if isinstance(coordinates, (int, float)):
        return [coordinates]
    return [n for c in coordinates for n in _flatten(c)]


@pytest.mark.parametrize('always_xy', [False, True])
@pytest.mark.parametrize(
    'crs',
    [
        'http://www.opengis.net/def/crs/EPSG/0/4326',  # northing first
        'http://www.opengis.net/def/crs/EPSG/0/3857',
        'http://www.opengis.net/def/crs/EPSG/0/32735',
    ],
)
def test_query_crs_transform(config, crs, always_xy):
    """PostGIS reprojects as the core provider's pyproj transform does"""
    config = {**config, 'crs': [DEFAULT_CRS, crs], 'always_xy': always_xy}
    spec = create_crs_transform_spec(config, crs)

    expected = PostgreSQLProvider(config).query(crs_transform_spec=spec)
    result = PostgreSQLGeoJSONProvider(config).query(crs_transform_spec=spec)

    assert len(result['features']) == len(expected['features']) == 10
    for feature, core in zip(result['features'], expected['features']):
        assert feature['id'] == core['id']
        assert feature['properties'] == core['properties']
        assert feature['geometry']['type'] == core['geometry']['type']
        assert _flatten(feature['geometry']['coordinates']) == pytest.approx(
            _flatten(core['geometry']['coordinates']), abs=1e-8
        )


def test_query_skip_geometry_without_properties(config):
    """A feature with no geometry and no properties is still GeoJSON"""
    provider = PostgreSQLGeoJSONProvider(config)
    result = provider.query(
        limit=1, skip_geometry=True, select_properties=['does not exist']
    )
    feature = result['features'][0]

    assert feature['id'] == 13990765
    assert feature['geometry'] is None
    assert feature['properties'] == {}


def test_query_requires_postgis_3_5(config, monkeypatch):
    """Before PostGIS 3.5, ST_AsGeoJSON(record) has no id_column argument"""

    class UndefinedFunction(Exception):
        pgcode = '42883'

    execute = Connection.execute

    def older_postgis(self, statement, *args, **kwargs):
        if 'ST_AsGeoJSON' in str(statement):
            raise ProgrammingError(
                str(statement),
                {},
                UndefinedFunction('function st_asgeojson does not exist'),
            )
        return execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(Connection, 'execute', older_postgis)

    provider = PostgreSQLGeoJSONProvider(config)
    with pytest.raises(ProviderQueryError, match='PostGIS 3.5'):
        provider.query()
