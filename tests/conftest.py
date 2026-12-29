import sqlite3
from contextlib import closing

import pytest


@pytest.fixture
def db(tmp_path):
    with closing(sqlite3.connect(tmp_path / "test.sqlite")) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


def pytest_collection_modifyitems(items):
    for item in items:
        if item.get_closest_marker("hardware") or item.get_closest_marker("privileged"):
            item.add_marker(pytest.mark.skip(reason="Lab runner not enabled in PR 01"))
