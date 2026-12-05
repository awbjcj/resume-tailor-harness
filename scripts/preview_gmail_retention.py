"""Preview Gmail migration and TTL cleanup on an in-memory copy of a workspace SQLite DB."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session

from resume_tailor_harness.gmail.retention import expire_data, upgrade_workspace


def preview(path: Path) -> dict:
    if not path.is_file():
        raise ValueError("Provide an existing workspace database.")
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as source:
        copy = sqlite3.connect(":memory:")
        source.backup(copy)
    engine = create_engine("sqlite://", creator=lambda: copy, poolclass=StaticPool)

    def counts():
        return {
            table: copy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "gmail_receipts",
                "gmail_sync_state",
                "gmail_automation_preference",
                "notifications",
                "email_drafts",
                "applications",
                "application_events",
            )
        } | {
            "cached_bodies": copy.execute(
                "SELECT COUNT(*) FROM gmail_receipts WHERE json_extract(email_json, '$.body') <> ''"
            ).fetchone()[0]
        }

    try:
        before = counts()
        upgrade_workspace(engine)
        with Session(engine) as session:
            expire_data(session)
        return {"before": before, "after": counts()}
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace_snapshot", type=Path)
    print(json.dumps(preview(parser.parse_args().workspace_snapshot), indent=2))
