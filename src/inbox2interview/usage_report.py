from __future__ import annotations

import json

from inbox2interview.config import Settings
from inbox2interview.db import Database
from inbox2interview.repository import Repository


def main() -> None:
    settings = Settings.from_env(require_live_credentials=False)
    database = Database(settings.database_url)
    database.create_schema()
    repository = Repository(database, default_timezone=settings.app_timezone)
    print(json.dumps(repository.usage_metrics(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
