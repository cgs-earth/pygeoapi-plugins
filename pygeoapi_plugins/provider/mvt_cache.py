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

import functools
import logging
from pathlib import Path

from pygeoapi.provider.tile import ProviderTileNotFoundError
from redis import Redis
from sqlalchemy import (
    Column,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
)
from sqlalchemy.orm import Session
from sqlalchemy.sql import select

from pygeoapi_plugins.provider.mvt_postgresql import MVTPostgreSQLProvider_

LOGGER = logging.getLogger(__name__)


class MVTCacheProvider(MVTPostgreSQLProvider_):
    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition
        """
        super().__init__(provider_def)

        self.disable_cache_at_z = provider_def.get('disable_cache_at_z', 6)
        self.cache_empty_tiles = provider_def.get('cache_empty_tiles', False)

    def get_tiles(
        self,
        layer: str | None = 'default',
        tileset: str | None = None,
        z: int | None = None,
        y: int | None = None,
        x: int | None = None,
        format_: str = 'pbf',
    ) -> bytes | None:
        """
        Gets tile

        :param layer: mvt tile layer
        :param tileset: mvt tileset
        :param z: z index
        :param y: y index
        :param x: x index
        :param format_: tile format

        :returns: an encoded mvt tile
        """
        z, y, x = map(int, [z, y, x])  # type: ignore
        layer = layer or self.get_layer()

        if z < self.disable_cache_at_z:
            LOGGER.debug('Checking for cached tile')
            tile = self.get_tiles_from_cache(layer, tileset, z, y, x)

            if tile is not None:
                LOGGER.debug('Returning cached tile')
                return tile

        LOGGER.debug('Tile not found in cache, rendering tile')
        tile = MVTPostgreSQLProvider_.get_tiles(
            self, layer=layer, tileset=tileset, z=z, y=y, x=x, format_=format_
        )
        tile2 = self.get_tiles_from_cache(layer, tileset, z, y, x)

        cache_tile_conditions = [
            z < self.disable_cache_at_z,  # Only cache configured zoom levels
            tile is not None,  # Only cache if tile was rendered successfully
            tile2 is None,  # Avoid caching if tile was cached while rendering
        ]
        if all(cache_tile_conditions):
            LOGGER.debug('Caching tile')
            assert self.save_tiles_to_cache(tile, layer, tileset, z, y, x)

        return tile

    def run_pre_cache(self, schema):
        """
        Render and cache every tile of a tiling scheme, from the minimum
        zoom up to (not including) `disable_cache_at_z`. Skipped if the
        first tile is already cached.

        Run with `pygeoapi plugins mvt-cache pre-cache CONFIG_FILE`.

        :param schema: tiling scheme to pre-cache
        """
        min_zoom = max(self.options['zoom']['min'], 0)
        max_zoom = min(
            self.options['zoom']['max'],
            self.disable_cache_at_z,
            len(schema.tileMatrices),
        )
        layers = [
            (self.get_layer(), schema.tileMatrixSet, z, y, x)
            for z in range(min_zoom, max_zoom)
            for y in range(schema.tileMatrices[z]['matrixHeight'])
            for x in range(schema.tileMatrices[z]['matrixWidth'])
        ]

        first_layer = layers[0]
        if self.get_tiles_from_cache(*first_layer) is not None:
            LOGGER.debug('Pre-cache skipped, tiles already exist in cache')
            return

        for layer in layers:
            try:
                self.get_tiles(*layer)
            except ProviderTileNotFoundError:
                continue

    def get_tiles_from_cache(
        self,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
    ):
        """
        Gets tile from cache

        :param layer: mvt tile layer
        :param tileset: mvt tileset
        :param z: z index
        :param y: y index
        :param x: x index

        :returns: an encoded mvt tile or None
        """
        raise NotImplementedError()

    def save_tiles_to_cache(
        self,
        tile,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
    ):
        """
        Saves tile to cache

        :param tile: an encoded mvt tile
        :param layer: mvt tile layer
        :param tileset: mvt tileset
        :param z: z index
        :param y: y index
        :param x: x index
        """
        raise NotImplementedError()


class MVTPostgresFilesystem(MVTCacheProvider):
    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition

        :returns: pygeoapi_plugins.provider.mvt_cache.MVTPostgresFilesystem
        """
        super().__init__(provider_def)

        self.cache_directory = Path(
            provider_def.get('cache_directory', '/tmp/mvt_cache')
        )

    def get_tiles_from_cache(
        self,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
        format_='pbf',
    ):
        tile_ = self._get_tile_path(layer, tileset, z, y, x, format_)

        if tile_.exists() and tile_.is_file():
            with open(tile_, 'rb') as fh:
                return fh.read()

    def save_tiles_to_cache(
        self,
        tile,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
        format_='pbf',
    ):
        tile_ = self._get_tile_path(layer, tileset, z, y, x, format_)

        if isinstance(tile, bytes) and (tile or self.cache_empty_tiles):
            tile_.parent.mkdir(parents=True, exist_ok=True)

            LOGGER.debug(f'Saving tile to {tile_}')
            with open(tile_, 'wb') as fh:
                try:
                    fh.write(tile)
                except TypeError as e:
                    LOGGER.error(f'Error while writing tile: {e}')
                    return False

        return True

    def _get_tile_path(self, layer, tileset, z, y, x, format_):
        z, y, x = map(str, [z, y, x])
        return (
            self.cache_directory / layer / tileset / z / y / x
        ).with_suffix(f'.{format_}')


class MVTPostgresRedis(MVTCacheProvider):
    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition

        :returns: pygeoapi_plugins.provider.mvt_cache.MVTPostgresRedis
        """
        super().__init__(provider_def)

        host = provider_def.get('redis_host', 'localhost')
        port = provider_def.get('redis_port', 6379)
        self.db = Redis(host=host, port=port)

    def get_tiles_from_cache(
        self,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
        format_='pbf',
    ):
        tile_ = self._get_tile_key(layer, tileset, z, y, x, format_)
        LOGGER.debug(f'Checking for cached tile with key {tile_}')
        if self.db.exists(tile_):
            return self.db.get(tile_)

    def save_tiles_to_cache(
        self,
        tile,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
        format_='pbf',
    ):
        tile_ = self._get_tile_key(layer, tileset, z, y, x, format_)

        if isinstance(tile, bytes) and (tile or self.cache_empty_tiles):
            LOGGER.debug(f'Saving tile to {tile_}')
            if self.db.set(tile_, tile) is False:
                LOGGER.error('Error while saving tile to Redis')
                return False

        return True

    def _get_tile_key(self, layer, tileset, z, y, x, format_):
        return f'{layer}.{tileset}.{z}.{y}.{x}.{format_}'


class MVTPostgresCache(MVTCacheProvider):
    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition

        :returns: pygeoapi_plugins.provider.mvt_cache.MVTPostgresCache
        """
        super().__init__(provider_def)

        self.cache_table = provider_def.get('mvt_table', self.table + '_mvt')
        self.cache_model = create_cache_table(
            self.cache_table,
            self.db_search_path,
            self._engine,
            provider_def.get('force_create', False),
        )

    def get_tiles_from_cache(
        self,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
    ):
        x, y, z = map(int, [x, y, z])  # type: ignore

        query = select(self.cache_model.c.tile).where(
            self.cache_model.c.layer == layer,
            self.cache_model.c.tilematrixset == tileset,
            self.cache_model.c.z == z,
            self.cache_model.c.x == x,
            self.cache_model.c.y == y,
        )
        with Session(self._engine) as session:
            result = session.execute(query).scalar()
            if result is not None:
                LOGGER.debug(f'Found cached tile {tileset}/{z}/{x}/{y}')
                return bytes(result)

    def save_tiles_to_cache(
        self,
        tile,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
    ):
        if isinstance(tile, bytes) and (tile or self.cache_empty_tiles):
            query = self.cache_model.insert().values(
                layer=layer, tilematrixset=tileset, z=z, y=y, x=x, tile=tile
            )
            with Session(self._engine) as session:
                try:
                    session.execute(query)
                    session.commit()
                    LOGGER.debug(f'Saved tile {tileset}/{z}/{x}/{y} to cache')
                except Exception:
                    LOGGER.exception('Error while saving tile to cache')
                    return False

        return True


class MVTPostgresS3(MVTCacheProvider):
    def __init__(self, provider_def):
        """
        Initialize object

        :param provider_def: provider definition

        :returns: pygeoapi_plugins.provider.mvt_cache.MVTPostgresS3
        """
        try:
            import fsspec
        except ImportError as e:
            raise ImportError(
                'MVTPostgresS3 requires the s3 extra: '
                'pip install pygeoapi_plugins[s3]'
            ) from e

        super().__init__(provider_def)

        self.bucket = provider_def['bucket']
        self.key_prefix = provider_def.get('key_prefix', '').strip('/')

        # options credentials to override AWS IAM role access pattern
        # our use for local development
        storage_options = provider_def.get('s3_options', {})

        self.fs = fsspec.filesystem('s3', **storage_options)

    def get_tiles_from_cache(
        self,
        layer='default',
        tileset=None,
        z=None,
        y=None,
        x=None,
        format_='pbf',
    ):
        path = self._get_tile_path(layer, tileset, z, y, x, format_)
        LOGGER.debug(f'Checking for cached tile at {path}')
        if self.fs.exists(path):
            with self.fs.open(path, 'rb') as fh:
                return fh.read()

    def save_tiles_to_cache(
        self,
        tile,
        layer='default',
        tileset: str | None = None,
        z: str | int | None = None,
        y: str | int | None = None,
        x: str | int | None = None,
        format_: str = 'pbf',
    ) -> bool:
        if isinstance(tile, bytes) and (tile or self.cache_empty_tiles):
            path = self._get_tile_path(layer, tileset, z, y, x, format_)
            LOGGER.debug(f'Saving tile to {path}')
            try:
                with self.fs.open(path, 'wb') as fh:
                    fh.write(tile)
            except Exception:
                LOGGER.exception('Error while writing tile')
                return False
        return True

    def _get_tile_path(self, layer, tileset, z, y, x, format_):
        z, y, x = map(str, [z, y, x])
        parts = [self.bucket]
        if self.key_prefix:
            parts.append(self.key_prefix)
        parts.extend([layer, tileset, z, y, x])
        return '/'.join(parts) + f'.{format_}'


@functools.cache
def create_cache_table(
    table_name: str,
    db_search_path: tuple[str],
    engine,
    force_create: bool = False,
):
    """Create cache table if it does not exist"""
    metadata = MetaData(schema=db_search_path[0])

    table = Table(
        table_name,
        metadata,
        Column('layer', String(50), nullable=False),
        Column('tilematrixset', String(50), nullable=False),
        Column('z', Integer, nullable=False),
        Column('x', Integer, nullable=False),
        Column('y', Integer, nullable=False),
        Column('tile', LargeBinary, nullable=False),
        # composite PK enforces uniqueness
        PrimaryKeyConstraint('layer', 'tilematrixset', 'z', 'x', 'y'),
        # covering index for fast lookups by key
        Index(
            f'idx_{table_name}_lookup', 'layer', 'tilematrixset', 'z', 'x', 'y'
        ),
    )

    if force_create:
        metadata.drop_all(engine, [table], checkfirst=True)

    metadata.create_all(engine, [table], checkfirst=True)

    return table
