# =================================================================
#
# Authors: Benjamin Webb <bwebb@lincolninst.edu>
#
# Copyright (c) 2025 Center for Geospatial Solutions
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

import math
import os

import pytest
from geoalchemy2.functions import ST_Transform
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from pygeoapi_plugins.provider.mvt_postgresql import MVTPostgreSQLProvider_

PASSWORD = os.environ.get('POSTGRESQL_PASSWORD', 'postgres')
SERVER_URL = 'http://localhost'
DATASET = 'hotosm_bdi_waterways'


@pytest.fixture()
def config():
    return {
        'name': 'MVT-postgresql',
        'type': 'tile',
        'data': {
            'host': '127.0.0.1',
            'dbname': 'test',
            'user': 'postgres',
            'password': PASSWORD,
            'search_path': ['osm', 'public'],
        },
        'id_field': 'osm_id',
        'table': 'hotosm_bdi_waterways',
        'geom_field': 'foo_geom',
        'simplify': False,
        'options': {'zoom': {'min': 0, 'max': 15}},
        'format': {
            'name': 'pbf',
            'mimetype': 'application/vnd.mapbox-vector-tile',
        },
        'storage_crs': 'http://www.opengis.net/def/crs/EPSG/0/4326',
    }


def test_tile_opts(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74047, 0.1)

    config['tile_opts'] = {'max_zoom': 10}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(69732, 0.1)
    assert len(tile2) < len(tile)


def test_tile_filter(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74047, 0.1)

    config['tile_opts'] = {'max_zoom': 11, 'filter': "waterway = 'river'"}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(7612, 0.1)
    assert len(tile2) < len(tile)


def test_tile_filter_with_z(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74047, 0.1)

    config['tile_opts'] = {'max_zoom': 11, 'filter': "z_index = '-{z}'"}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    # The filter, then the grid
    assert len(tile2) == pytest.approx(511, 0.1)
    assert len(tile2) < len(tile)


def test_tile_limit(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74047, 0.5)

    config['limits'] = {'features': 1000}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(74047, 0.5)

    config['limits'] = {'features': 500}
    p = MVTPostgreSQLProvider_(config)
    tile3 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile3 is not None
    assert len(tile3) == pytest.approx(59142, 0.5)
    assert len(tile3) < len(tile)
    assert len(tile3) < len(tile2)

    config['limits'] = {'features': 100}
    p = MVTPostgreSQLProvider_(config)
    tile4 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile4 is not None
    assert len(tile4) == pytest.approx(18408, 1)
    assert len(tile4) < len(tile)
    assert len(tile4) < len(tile2)
    assert len(tile4) < len(tile3)


def test_tile_size(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74047, 0.1)

    config['limits'] = {'size_mb': 0.05}
    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(0.05 * 1024 * 1024, 0.25)


def test_tile_simplify(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 10, 595, 521

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(74043, 0.1)

    # Simplified geometry
    config['simplify'] = {}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(32350, 0.1)
    assert len(tile2) < len(tile)

    # Additional filters + simplified geometry
    config['tile_opts'] = {'max_zoom': 11}
    p = MVTPostgreSQLProvider_(config)
    tile3 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile3 is not None
    assert len(tile3) == pytest.approx(31778, 0.1)
    assert len(tile3) < len(tile)
    assert len(tile3) < len(tile2)


def test_simplify_low_zoom(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 4, 9, 8

    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(86237, 0.1)

    config['simplify'] = {}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(56476, 0.1)
    assert len(tile2) < len(tile)


def test_simplify_alt_methods(config):
    tileset = 'WebMercatorQuad'
    z, x, y = 4, 9, 8

    config['simplify'] = {'method': 'ST_SimplifyPreserveTopology'}
    p = MVTPostgreSQLProvider_(config)
    tile = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile is not None
    assert len(tile) == pytest.approx(56476, 0.1)

    config['simplify'] = {'method': 'ST_Simplify'}
    p = MVTPostgreSQLProvider_(config)
    tile2 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile2 is not None
    assert len(tile2) == pytest.approx(56476, 0.1)
    assert len(tile) >= len(tile2)

    config['simplify'] = {'method': 'ST_SimplifyVW'}
    p = MVTPostgreSQLProvider_(config)
    tile3 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile3 is not None
    assert len(tile3) == pytest.approx(56247, 0.1)
    assert len(tile) >= len(tile3)

    config['simplify'] = {'method': 'ST_SnapToGrid'}
    p = MVTPostgreSQLProvider_(config)
    tile4 = p.get_tiles(
        tileset=tileset,
        z=z,
        x=x,
        y=y,
    )
    assert tile4 is not None
    assert len(tile4) == pytest.approx(61400, 0.1)
    assert len(tile) <= len(tile4)

    config['simplify'] = {'method': 'ST_FakeSimplify'}
    with pytest.raises(RuntimeError):
        p = MVTPostgreSQLProvider_(config)


TILESET = 'WebMercatorQuad'
METADATA_ARGS = {
    'dataset': DATASET,
    'server_url': SERVER_URL,
    'tileset': TILESET,
    'title': 'Waterways',
    'description': 'Burundi waterways',
}
TILES_URL = (
    f'{SERVER_URL}/collections/{DATASET}/tiles/{TILESET}'
    '/{z}/{y}/{x}?f=mvt'
)


def test_get_metadata_tilejson(config):
    p = MVTPostgreSQLProvider_(config)
    fields = list(p.get_fields())

    metadata = p.get_metadata(
        layer=p.get_layer(), metadata_format='tilejson', **METADATA_ARGS
    )

    assert metadata['tilejson'] == '3.0.0'
    assert metadata['name'] == 'Waterways'
    assert metadata['description'] == 'Burundi waterways'
    assert metadata['tiles'] == [TILES_URL]
    assert 'attribution' not in metadata
    assert metadata['tilejson_url'] == (
        f'{SERVER_URL}/collections/{DATASET}/tiles/{TILESET}'
        '/metadata?f=tilejson'
    )
    assert metadata['minzoom'] == 0
    assert metadata['maxzoom'] == 15

    # Extent of the waterways table
    minx, miny, maxx, maxy = metadata['bounds']
    assert [minx, miny, maxx, maxy] == pytest.approx(
        [28.984538, -4.481743, 30.866397, -2.309680], abs=1e-6
    )

    # The middle of the extent
    assert metadata['center'] == pytest.approx(
        [(minx + maxx) / 2, (miny + maxy) / 2, 0]
    )

    [layer] = metadata['vector_layers']
    assert layer['id'] == p.get_layer()
    assert layer['minzoom'] == 0
    assert layer['maxzoom'] == 15
    assert layer['fields']['osm_id'] == 'integer'
    assert layer['fields']['name'] == 'string'

    # The provider's own fields are put back, so tiles still render
    assert list(p.get_fields()) == fields
    tile = p.get_tiles(tileset=TILESET, z=10, x=595, y=521)
    assert isinstance(tile, bytes) and len(tile) > 0


POINTS_TABLE = 'hotosm_bdi_waterway_vertices'


@pytest.fixture(scope='module')
def points_table():
    """
    A dense point layer: every vertex of the waterways. The compose
    database already has it; it is made here, and then dropped, when not
    """
    engine = create_engine(
        f'postgresql://postgres:{PASSWORD}@127.0.0.1:5432/test'
    )
    with engine.begin() as conn:
        exists = conn.execute(
            text(f"SELECT to_regclass('osm.{POINTS_TABLE}')")
        ).scalar()
        if not exists:
            conn.execute(
                text(
                    f"""
                    CREATE TABLE osm.{POINTS_TABLE} AS
                    SELECT (row_number() OVER ())::integer AS id,
                           w.osm_id, w.waterway,
                           d.geom::geometry(Point, 4326) AS geom
                    FROM osm.hotosm_bdi_waterways w,
                         LATERAL ST_DumpPoints(w.foo_geom) d;
                    ALTER TABLE osm.{POINTS_TABLE} ADD PRIMARY KEY (id);
                    CREATE INDEX {POINTS_TABLE}_geom
                    ON osm.{POINTS_TABLE} USING gist (geom);
                    """
                )
            )
    yield POINTS_TABLE
    if not exists:
        with engine.begin() as conn:
            conn.execute(text(f'DROP TABLE osm.{POINTS_TABLE}'))
    engine.dispose()


@pytest.fixture()
def points_config(config, points_table):
    config['table'] = points_table
    config['id_field'] = 'id'
    config['geom_field'] = 'geom'
    return config


def tile_rows(p, z, x, y):
    """The features of a tile, with their tile coordinates"""
    envelope = p.get_envelope(z, y, x, TILESET)
    cte = p._get_mvt_cte(envelope, 3857, z, p.tile_limit)
    with Session(p._engine) as session:
        rows = session.execute(select(func.to_jsonb(cte))).scalars()
        return {
            r['id']: r['mvtgeom']['coordinates'] for r in rows if r['mvtgeom']
        }


def point_cells(z, x, y, grid):
    """
    The grid cell and tie-break hash of every point whose centre is in
    the tile, from the tile bounds and the points' Web Mercator positions
    """
    engine = create_engine(
        f'postgresql://postgres:{PASSWORD}@127.0.0.1:5432/test'
    )
    with engine.connect() as conn:
        xmin, ymin, xmax, ymax = conn.execute(
            text(
                """
                SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e)
                FROM ST_TileEnvelope(:z, :x, :y) e
                """
            ),
            {'z': z, 'x': x, 'y': y},
        ).one()
        points = conn.execute(
            text(
                f"""
                SELECT id, ST_X(p), ST_Y(p), hashtext(id::text)
                FROM (
                    SELECT id, ST_Transform(geom, 3857) AS p
                    FROM osm.{POINTS_TABLE}
                    WHERE geom && ST_Transform(
                        ST_TileEnvelope(:z, :x, :y), 4326
                    )
                ) t
                """
            ),
            {'z': z, 'x': x, 'y': y},
        ).all()
    engine.dispose()

    cells = {}
    for id_, px, py, hash_ in points:
        # The top and left edges belong to the tile
        if xmin <= px < xmax and ymin < py <= ymax:
            column = math.floor((px - xmin) / (xmax - xmin) * grid)
            row = math.floor((ymax - py) / (ymax - ymin) * grid)
            cells[id_] = ((column, row), hash_)
    return cells


@pytest.mark.parametrize(
    'z,x,y',
    [
        (10, 595, 521),  # covered by the layer
        (10, 594, 520),  # on the edge of the layer
        (6, 37, 32),  # the whole layer
    ],
)
def test_point_thinning_by_cell(points_config, z, x, y):
    """Whether a point is kept depends only on its own cell"""
    grid = 128

    # The point of each cell with the lowest hash: points have no size
    expected = {}
    for id_, (c, hash_) in point_cells(z, x, y, grid).items():
        if c not in expected or hash_ < expected[c][1]:
            expected[c] = (id_, hash_)
    expected = {id_ for id_, _ in expected.values()}
    assert expected

    points_config['tile_opts'] = {'max_zoom': 15, 'grid': grid}
    p = MVTPostgreSQLProvider_(points_config)
    assert set(tile_rows(p, z, x, y)) == expected

    # The same points, request after request
    assert set(tile_rows(p, z, x, y)) == expected


def test_threshold_then_thinning(points_config):
    """tile_opts.filter picks the features that tile_opts.grid thins"""
    z, x, y = 10, 595, 521
    grid = 128

    engine = create_engine(
        f'postgresql://postgres:{PASSWORD}@127.0.0.1:5432/test'
    )
    with engine.connect() as conn:
        rivers = set(
            conn.execute(
                text(
                    f'SELECT id FROM osm.{POINTS_TABLE} '
                    "WHERE waterway = 'river'"
                )
            ).scalars()
        )
    engine.dispose()

    # The river point of each cell with the lowest hash
    expected = {}
    for id_, (c, hash_) in point_cells(z, x, y, grid).items():
        if id_ in rivers and (c not in expected or hash_ < expected[c][1]):
            expected[c] = (id_, hash_)
    expected = {id_ for id_, _ in expected.values()}
    assert expected

    points_config['tile_opts'] = {
        'max_zoom': 10,
        'grid': grid,
        'filter': "waterway = 'river'",
    }
    kept = set(tile_rows(MVTPostgreSQLProvider_(points_config), z, x, y))
    assert kept == expected

    # Fewer than with either rule alone
    del points_config['tile_opts']['filter']
    thinned = set(tile_rows(MVTPostgreSQLProvider_(points_config), z, x, y))
    assert len(kept) < len(thinned)
    assert len(kept) < len(rivers & set(point_cells(z, x, y, grid)))


def test_point_thinning_tile_limit(points_config):
    z, x, y = 10, 595, 521
    points_config['tile_opts'] = {'max_zoom': 10, 'grid': 128}
    thinned = tile_rows(MVTPostgreSQLProvider_(points_config), z, x, y)

    points_config['limits'] = {'features': 100}
    limited = tile_rows(MVTPostgreSQLProvider_(points_config), z, x, y)
    assert len(limited) == 100
    assert set(limited) <= set(thinned)


@pytest.mark.parametrize(
    'z,a,b',
    [
        (10, (595, 521), (596, 521)),  # side by side
        (10, (595, 521), (595, 522)),  # one above the other
        (8, (148, 130), (149, 130)),
    ],
)
def test_thinning_across_tiles(config, z, a, b):
    """Neighbouring tiles agree on the lines that cross between them"""
    grid = 128

    def kept(tile_opts, x, y):
        p = MVTPostgreSQLProvider_({**config, 'tile_opts': tile_opts})
        return set(tile_rows(p, z, x, y))

    crossing = kept(False, *a) & kept(False, *b)
    assert crossing

    # A feature is large if its bounding box spans a cell either way
    cell_width = 360 / 2**z / grid
    engine = create_engine(
        f'postgresql://postgres:{PASSWORD}@127.0.0.1:5432/test'
    )
    with engine.connect() as conn:
        large = set(
            conn.execute(
                text(
                    """
                    SELECT osm_id FROM osm.hotosm_bdi_waterways
                    WHERE osm_id = ANY(:ids)
                    AND greatest(
                        ST_XMax(Box2D(foo_geom)) - ST_XMin(Box2D(foo_geom)),
                        ST_YMax(Box2D(foo_geom)) - ST_YMin(Box2D(foo_geom))
                    ) >= :cell_width
                    """
                ),
                {'ids': list(crossing), 'cell_width': cell_width},
            ).scalars()
        )
    engine.dispose()

    tile_opts = {'max_zoom': 15, 'grid': grid}
    kept_a, kept_b = kept(tile_opts, *a), kept(tile_opts, *b)
    # Large features are drawn in every tile they cross
    assert large and large <= kept_a and large <= kept_b
    # Small ones only in the tile that holds their centre
    assert not (crossing - large) & kept_a & kept_b


def test_simplify_tolerance_px(config):
    """The tolerance counts pixels, so more pixels give smaller tiles"""
    z, x, y = 8, 148, 130
    sizes = []
    for tolerance_px in (0.5, 2, 8):
        config['simplify'] = {'tolerance_px': tolerance_px}
        p = MVTPostgreSQLProvider_(config)
        sizes.append(len(p.get_tiles(tileset=TILESET, z=z, x=x, y=y)))
    assert sizes[0] > sizes[1] > sizes[2]

    # Pixels and cells are fractions of the tile's width, which is the
    # same for every tile row, even though rows far from the equator
    # are shorter in degrees
    def tile_width(z, x, y):
        envelope = ST_Transform(p.get_envelope(z, y, x, TILESET), 4326)
        with Session(p._engine) as session:
            return session.execute(select(p._tile_width(envelope))).scalar()

    rows = [tile_width(4, 0, y) for y in (1, 4, 6, 8)]
    assert rows == pytest.approx([360 / 2**4] * len(rows))


def test_jit(config):
    """JIT is off for tile queries unless turned on"""
    z, x, y = 10, 595, 521
    off = MVTPostgreSQLProvider_(config)
    on = MVTPostgreSQLProvider_({**config, 'jit': True})
    assert not off.jit and on.jit

    # The same features, though parallel workers may order them apart
    tile = off.get_tiles(tileset=TILESET, z=z, x=x, y=y)
    assert len(tile) == len(on.get_tiles(tileset=TILESET, z=z, x=x, y=y))
