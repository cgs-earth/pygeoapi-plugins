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

import logging

from enum import Enum
from geoalchemy2.functions import (
    Box2D,
    ST_AsMVTGeom,
    ST_AsMVT,
    ST_Centroid,
    ST_Extent,
    ST_Simplify,
    ST_SimplifyVW,
    ST_SimplifyPreserveTopology,
    ST_SnapToGrid,
    ST_SetSRID,
    ST_SRID,
    ST_Transform,
    ST_X,
    ST_Y,
    ST_XMax,
    ST_XMin,
    ST_YMax,
    ST_YMin,
)

from sqlalchemy import Text, and_, cast, or_, text
from sqlalchemy.sql import select, func
from sqlalchemy.orm import Session
from pygeofilter.parsers.ecql import parse as parse_ecql_text

from pygeoapi.provider.mvt_postgresql import MVTPostgreSQLProvider
from pygeoapi.provider.tile import ProviderTileNotFoundError
from pygeoapi.provider.sql import PostgreSQLProvider
from pygeoapi.crs import get_srid

from pygeoapi.util import url_join, human_size

LOGGER = logging.getLogger(__name__)

# `tile_opts.grid` and `simplify.tolerance_px` count pixels of a tile
# drawn this many pixels wide
TILE_PIXELS = 512


class SimplifyMethods(Enum):
    """Enum for geometry simplification methods"""

    ST_Simplify = ST_Simplify
    ST_SimplifyPreserveTopology = ST_SimplifyPreserveTopology
    ST_SimplifyVW = ST_SimplifyVW
    ST_SnapToGrid = ST_SnapToGrid

    def __call__(self, *args, **kwargs):
        # Extract the function out of the tuple value and execute it
        return self.value(*args, **kwargs)


class MVTPostgreSQLProvider_(MVTPostgreSQLProvider):
    """
    MVT PostgreSQL Provider
    Provider for serving tiles rendered on-the-fly from
    feature tables in PostgreSQL
    """

    db_search_path = ('public',)

    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition

        :returns: pygeoapi_plugins.provider.mvt_postgresql.MVTPostgreSQLProvider_
        """
        MVTPostgreSQLProvider.__init__(self, provider_def)

        self.layer = provider_def.get('layer', self.table)

        # Zooms up to `max_zoom` are filtered by `filter`, then thinned
        # on a `grid` x `grid` grid of each tile. `tile_opts: false`
        # turns this off
        tile_opts: dict = provider_def.get('tile_opts', {})
        if tile_opts is False:
            tile_opts = {'max_zoom': -1}
        self.max_zoom_to_apply = tile_opts.get('max_zoom', 5)
        self.tile_threshold = tile_opts.get('filter')
        self.grid = tile_opts.get('grid', TILE_PIXELS)

        # Simplify by a tolerance in pixels. `simplify: false` turns
        # this off
        simplify = provider_def.get('simplify', {})
        self.simplify_geometry = simplify is not False
        self.tolerance_px = (simplify or {}).get('tolerance_px', 0.5)
        try:
            simplify_method = (simplify or {}).get(
                'method', 'ST_SimplifyPreserveTopology'
            )
            if self.simplify_geometry:
                self.simplify_method = SimplifyMethods[simplify_method]
        except KeyError:
            msg = (
                'Incorrect simplification method provided. Must be one of: '
                + ', '.join(SimplifyMethods._member_names_)
            )
            LOGGER.error(msg)
            raise RuntimeError(msg)

        # Caps on each tile, at every zoom
        limits = provider_def.get('limits', {})
        # Maximum number of features in a tile, keeping the largest
        self.tile_limit = limits.get('features', 50000)
        # Maximum tile size (in MB)
        self.tile_size = limits.get('size_mb', 0) * 1024 * 1024

        # PostGIS functions are costed high, so PostgreSQL compiles tile
        # queries with JIT, which takes longer than running them. Off by
        # default; `jit: true` leaves the database's setting
        self.jit = provider_def.get('jit', False)

        self.min_zoom = provider_def['options']['zoom']['min']
        self.max_zoom = provider_def['options']['zoom']['max']
        # Get the geometry column
        self.geom_column = getattr(self.table_model, self.geom)
        # Get the id column
        self.id = getattr(self.table_model, self.id_field)

    def get_layer(self):
        """
        Use table name as layer name

        :returns: `str` of layer name
        """
        return self.layer

    def get_tiles(
        self, layer=None, tileset=None, z=None, y=None, x=None, *args, **kwargs
    ):
        """
        Gets tile

        :param layer: mvt tile layer
        :param tileset: mvt tileset
        :param z: z index
        :param y: y index
        :param x: x index

        :returns: an encoded mvt tile
        """
        # Validate and convert z, y, x to integers
        z, y, x = map(int, [z, y, x])  # type: ignore

        # Find the tiling scheme for the requested tileset
        [tileset_schema] = [
            schema
            for schema in self.get_tiling_schemes()
            if tileset == schema.tileMatrixSet
        ]
        if not self.is_in_limits(tileset_schema, z, x, y):
            LOGGER.warning(f'Tile {z}/{x}/{y} not found')
            raise ProviderTileNotFoundError

        # Get the tile envelope from the tiling scheme
        LOGGER.debug(f'Querying {self.table} for MVT tile {z}/{x}/{y}')
        envelope = self.get_envelope(z, y, x, tileset_schema.tileMatrixSet)
        envelope_srid = get_srid(tileset_schema.crs)
        mvt_cte = self._get_mvt_cte(
            envelope, envelope_srid, z, self.tile_limit
        )
        mvt_query = select(ST_AsMVT(mvt_cte, self.layer))

        # Log the compiled query
        compiled_query = mvt_query.compile(
            self._engine, compile_kwargs={'literal_binds': True}
        )
        LOGGER.debug(f'Compiled query for {z}/{x}/{y}:\n{compiled_query}')

        # Execute the query
        with Session(self._engine) as session:
            if not self.jit:
                session.execute(text('SET LOCAL jit = off'))

            result = session.execute(mvt_query).scalar()
            if result is None:
                return

            result_bytes = bytes(result)
            result_size = len(result_bytes)
            if self.tile_size and self.tile_size < result_size:
                LOGGER.debug(
                    'Tile exceeds configured size\n'
                    f'Provider maximum size: {human_size(self.tile_size)}\n'
                    f'Tile size: {human_size(result_size)}'
                )

                matched = session.query(func.count(mvt_cte)).scalar()
                new_limit = int(matched * (self.tile_size / result_size))

                new_mvt_cte = self._get_mvt_cte(
                    envelope, envelope_srid, z, new_limit
                )

                new_mvt_query = select(ST_AsMVT(new_mvt_cte, self.layer))
                new_result = session.execute(new_mvt_query).scalar()
                if new_result is None:
                    return

                result_bytes = bytes(new_result)
                result_size = len(result_bytes)

        LOGGER.debug(f'Returning tile of size: {human_size(result_size)}')
        return result_bytes

    def get_vendor_metadata(
        self,
        dataset,
        server_url,
        layer=None,
        tileset=None,
        title=None,
        description=None,
        keywords=None,
        **kwargs,
    ):
        """Create TileJSON 3.0.0 representation"""
        service_url = url_join(
            server_url, f'collections/{dataset}/tiles/{tileset}'
        )
        # OGC tile paths are {tileMatrix}/{tileRow}/{tileCol}, which is
        # z/y/x. TileJSON tokens are named, so the order is kept
        tiles_url = url_join(service_url, '{z}/{y}/{x}?f=mvt')
        tilejson_url = url_join(service_url, 'metadata?f=tilejson')

        metadata = {
            'tilejson': '3.0.0',
            'name': title,
            'description': description,
            'tiles': [tiles_url],
            'tilejson_url': tilejson_url,
            'minzoom': self.min_zoom,
            'maxzoom': self.max_zoom,
        }

        # TileJSON bounds are in WGS84 longitude and latitude
        extent = ST_Extent(self.geom_column)
        storage_srid = get_srid(self.storage_crs)
        if storage_srid != 4326:
            extent = ST_Transform(ST_SetSRID(extent, storage_srid), 4326)
        extent = select(extent.label('extent')).subquery().c.extent
        stmt = select(
            ST_XMin(extent), ST_YMin(extent), ST_XMax(extent), ST_YMax(extent)
        )
        with Session(self._engine) as session:
            bbox = session.execute(stmt).one()

        # An empty table has no extent
        if None not in bbox:
            minx, miny, maxx, maxy = map(float, bbox)
            metadata['bounds'] = [minx, miny, maxx, maxy]
            metadata['center'] = [
                (minx + maxx) / 2,
                (miny + maxy) / 2,
                self.min_zoom,
            ]

        # List every column, then restore the provider's own fields. They
        # are kept, not copied: copied columns bring a copy of their table,
        # which breaks later tile queries
        _fields = self._fields
        self._fields = {}
        metadata['vector_layers'] = [
            {
                'id': layer,
                'description': '',
                'minzoom': self.min_zoom,
                'maxzoom': self.max_zoom,
                'fields': {
                    c: v['type']
                    for c, v in PostgreSQLProvider.get_fields(self).items()
                },
            }
        ]
        self._fields = _fields

        return metadata

    def get_metadata(self, *args, **kwargs):
        """Create Tile Metadata"""
        metadata = MVTPostgreSQLProvider.get_metadata(self, *args, **kwargs)
        if kwargs.get('metadata_format') == 'html':
            metadata['metadata'] = self.get_vendor_metadata(*args, **kwargs)
            metadata['tilejson_url'] = metadata['metadata']['tilejson_url']

        return metadata

    def _get_mvt_cte(self, envelope, envelope_srid, z, tile_limit):
        """
        Gets tile MVT Query

        :param envelope: the tile envelope
        :param envelope_srid: the SRID of the tile envelope
        :param z: the zoom level
        :param tile_limit: limit tiles based on number of features

        :returns: a SQLAlchemy CTE query that returns the MVT tile features
        """

        # Store envelope in geometry column's SRID
        storage_srid = get_srid(self.storage_crs)
        same_srid = envelope_srid == storage_srid
        LOGGER.debug(
            f'out_srid: {envelope_srid}, storage_srid: {storage_srid}'
        )
        src_envelope = (
            envelope if same_srid else ST_Transform(envelope, storage_srid)
        )

        low_zoom = z <= self.max_zoom_to_apply
        if low_zoom:
            # Draw only the features kept
            kept = self._thin(z, src_envelope, envelope, envelope_srid)
            geom, size, feature_id = kept.c._geom, kept.c._size, kept.c.id
            fields = [kept.c[field.name] for field in self.fields.values()]
        else:
            geom, size, feature_id = self.geom_column, self._size(), self.id
            fields = list(self.fields.values())

        # Simplify geometry
        if self.simplify_geometry:
            tolerance = self._tile_width(src_envelope) / TILE_PIXELS
            geom = self.simplify_method(geom, tolerance * self.tolerance_px)

        # Transform geometry to tile CRS if needed
        if same_srid is False:
            geom = ST_Transform(geom, envelope_srid)

        # Build the query
        query = select(ST_AsMVTGeom(geom, envelope).label('mvtgeom'), *fields)
        if not low_zoom:
            # _thin filters the features it keeps
            query = query.filter(self.geom_column.intersects(src_envelope))

        # Apply tile limit if set, keeping the largest features
        if tile_limit:
            query = query.order_by(size.desc(), self._hash(feature_id))
            query = query.limit(tile_limit)

        # Return as CTE
        return query.cte('mvtcte').table_valued()

    def _thin(self, z, src_envelope, envelope, envelope_srid):
        """
        Thins the features of a tile on a `grid` x `grid` grid.

        Features at least a cell wide or tall are kept. Of the smaller
        ones, points included, only the largest in each cell is kept,
        placed by the centre of its bounding box. A small feature only
        belongs to the tile holding its centre, and the cells run from
        one tile edge to the next, so whether a feature is kept never
        depends on the rest of the tile and tile edges do not show.

        :returns: a subquery of the features kept, with their fields,
                  stored geometry `_geom` and size `_size`
        """
        # The features in the tile, filtered by `tile_opts.filter`
        filters = [
            self.geom_column.intersects(src_envelope),
            *self._handle_z_filter(z),
        ]
        features = self._measure(filters, envelope_srid)
        ranked = self._rank(features, src_envelope, envelope)

        kept = or_(ranked.c._large, ranked.c._rank == 1)
        return select(*ranked.c).where(kept).subquery()

    def _measure(self, filters, envelope_srid):
        """
        The features of a tile, with the size of their bounding box and
        its centre in the tile's CRS. These are cheap to compute, unlike
        the features' drawn geometries.

        :returns: a subquery of the features
        """
        bbox = Box2D(self.geom_column)
        centre = ST_SetSRID(ST_Centroid(bbox), ST_SRID(self.geom_column))
        if envelope_srid != get_srid(self.storage_crs):
            centre = ST_Transform(centre, envelope_srid)

        # OFFSET 0 keeps PostgreSQL from computing each feature's size
        # and centre again wherever they are used
        return (
            select(
                *self.fields.values(),
                self.geom_column.label('_geom'),
                self._size().label('_size'),
                centre.label('_centre'),
            )
            .filter(*filters)
            .offset(0)
            .subquery()
        )

    def _rank(self, features, src_envelope, envelope):
        """
        Marks the features at least a cell in size as `_large`, and ranks
        the smaller ones in their cell, largest first, as `_rank`.

        :returns: a subquery of the large features and the smaller ones
                  whose centre is in the tile
        """
        f = features.c
        cell_width = self._tile_width(src_envelope) / self.grid
        large = f._size >= cell_width
        in_tile, cell = self._cell(f._centre, envelope)

        rank = func.row_number().over(
            partition_by=(large, *cell),
            order_by=(f._size.desc(), self._hash(f.id)),
        )
        return (
            select(*f, large.label('_large'), rank.label('_rank'))
            .filter(or_(large, in_tile))
            .subquery()
        )

    def _cell(self, point, envelope):
        """
        Where a point is on the tile's grid. The top and left edges of a
        tile belong to it, the bottom and right ones to its neighbours.

        :returns: whether the point is in the tile, and its grid
                  `(column, row)`, counting rows down from the top
        """
        x, y = ST_X(point), ST_Y(point)
        xmin, xmax = ST_XMin(envelope), ST_XMax(envelope)
        ymin, ymax = ST_YMin(envelope), ST_YMax(envelope)

        in_tile = and_(x >= xmin, x < xmax, y > ymin, y <= ymax)
        column = func.floor((x - xmin) / (xmax - xmin) * self.grid)
        row = func.floor((ymax - y) / (ymax - ymin) * self.grid)
        return in_tile, (column, row)

    @staticmethod
    def _tile_width(src_envelope):
        """
        A tile's width in the geometry column's units. Unlike its height
        in a geographic CRS, it is the same for every tile of a zoom.
        """
        return ST_XMax(src_envelope) - ST_XMin(src_envelope)

    def _size(self):
        """The longer side of a feature's bounding box"""
        bbox = Box2D(self.geom_column)
        return func.greatest(
            ST_XMax(bbox) - ST_XMin(bbox), ST_YMax(bbox) - ST_YMin(bbox)
        )

    @staticmethod
    def _hash(feature_id):
        """
        Breaks ties between features the same way on every request.
        An integer: md5 text sorts by collation, several times slower.
        """
        return func.hashtext(cast(feature_id, Text))

    def _handle_z_filter(self, z) -> list:
        """
        Handles zoom level filters for the MVT query.

        :param z: the zoom level of the tile

        :returns: a list of SQLAlchemy filter expressions to apply to the query
        """

        LOGGER.debug(f'Filtering features at zoom level {z}')
        filters = []
        if self.tile_threshold:
            # Filter features based on tile_threshold CQL expression
            tile_threshold = parse_ecql_text(
                self.tile_threshold.format(z=z or 1)
            )
            filters.append(self._get_cql_filters(tile_threshold))

        return filters
