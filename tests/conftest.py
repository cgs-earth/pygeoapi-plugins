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

import hashlib
import json
import os
from pathlib import Path

import pytest
from SPARQLWrapper import SPARQLWrapper

THISDIR = Path(__file__).resolve().parent

# Recorded SPARQL endpoint responses, replayed in place of the network
SPARQL_RECORDINGS = THISDIR / 'data' / 'sparql'


def pytest_addoption(parser):
    parser.addoption(
        '--network',
        action='store_true',
        help='Run tests marked network, which call live services',
    )
    parser.addoption(
        '--record-sparql',
        action='store_true',
        help='Query the live SPARQL endpoints and save their responses '
        f'to {SPARQL_RECORDINGS.relative_to(THISDIR.parent)}',
    )


def pytest_configure(config):
    config.addinivalue_line(
        'markers', 'network: calls live services; run with --network'
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption('--network'):
        return
    skip = pytest.mark.skip(reason='calls live services; run with --network')
    for item in items:
        if 'network' in item.keywords:
            item.add_marker(skip)


def pytest_sessionstart(session):
    config_path = str(THISDIR / 'pygeoapi-test-config.yml')
    os.environ['PYGEOAPI_CONFIG'] = config_path


class _RecordedResult:
    """Stands in for `SPARQLWrapper.QueryResult`"""

    def __init__(self, response: dict):
        self.response = response

    def convert(self) -> dict:
        return self.response


def _recording_path(endpoint: str, query: str) -> Path:
    key = hashlib.sha256(f'{endpoint}\n{query}'.encode()).hexdigest()
    return SPARQL_RECORDINGS / f'{key[:16]}.json'


@pytest.fixture()
def sparql_recordings(request, monkeypatch):
    """
    Answer SPARQL queries with the responses recorded in
    `tests/data/sparql`, one file for each endpoint and query.

    With `--record-sparql`, query the live endpoint and save its response
    instead. Tests marked `network` always use the live endpoint.
    """
    if request.node.get_closest_marker('network'):
        return

    record = request.config.getoption('--record-sparql')
    live_query = SPARQLWrapper.query

    def query(wrapper):
        path = _recording_path(wrapper.endpoint, wrapper.queryString)

        if record:
            response = live_query(wrapper).convert()
            SPARQL_RECORDINGS.mkdir(parents=True, exist_ok=True)
            recording = {
                'endpoint': wrapper.endpoint,
                'query': wrapper.queryString,
                'response': response,
            }
            path.write_text(json.dumps(recording, indent=2) + '\n')
        elif not path.exists():
            pytest.fail(
                f'No recorded response from {wrapper.endpoint} for this '
                'query; record one with pytest --record-sparql\n'
                f'{wrapper.queryString}'
            )

        recording = json.loads(path.read_text())
        return _RecordedResult(recording['response'])

    monkeypatch.setattr(SPARQLWrapper, 'query', query)
