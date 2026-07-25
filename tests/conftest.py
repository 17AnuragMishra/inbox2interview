from __future__ import annotations

from collections.abc import Iterator

import pytest

from inbox2interview.db import Database
from inbox2interview.repository import Repository


@pytest.fixture
def repository() -> Iterator[Repository]:
    database = Database("sqlite://")
    database.create_schema()
    yield Repository(database, default_timezone="Asia/Kolkata")
    database.engine.dispose()

