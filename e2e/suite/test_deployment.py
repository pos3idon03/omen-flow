"""What somebody relies on who installs the app or updates it."""

from collections.abc import Callable, Iterator

import pytest

from stack import PROJECT, SOURCE, compose, python_in, sql

MIGRATIONS = sorted(f.name for f in (SOURCE / "workflow-builder-backend/migrations").glob("*.sql"))


def test_a_new_database_has_every_migration():
    assert sorted(sql("SELECT filename FROM omen_meta.schema_migrations").splitlines()) == MIGRATIONS


@pytest.fixture
def old_version() -> Iterator[Callable[..., str]]:
    """``docker compose`` for a second copy of the database, which has its own volume."""

    def old(*args: str, stdin: str | None = None) -> str:
        return compose(*args, stdin=stdin, env={"E2E_PROJECT": f"{PROJECT}-old"})

    old("down", "--volumes", "--timeout", "2")
    yield old
    old("down", "--volumes", "--timeout", "2")


def test_the_database_of_an_older_version_is_updated_and_keeps_its_data(old_version):
    """Version 077 still had Nango. Its connections go, what people made stays."""

    def ask(statement: str) -> str:
        return old_version("exec", "-T", "app-db", "psql", "-U", "omen", "-tA", "-v", "ON_ERROR_STOP=1", stdin=statement)

    old_version(
        "run", "--rm", "--entrypoint", "sh", "db-migrate", "-c",
        "mkdir /tmp/old && cp /migrations/0[0-6]*.sql /migrations/07[0-7]*.sql /tmp/old"
        " && MIGRATIONS_DIR=/tmp/old sh /deploy/migrate.sh",
    )
    assert ask("SELECT count(*) FROM omen_meta.schema_migrations WHERE filename >= '078'").strip() == "0"
    ask("""
        INSERT INTO workflows (id, name) VALUES ('a0000000-0000-0000-0000-00000000000a', 'Made before the update');
        INSERT INTO chat_conversations (title, mode, user_id) VALUES ('Talked before the update', 'auto', 'anna');
        INSERT INTO trigger_channels (channel_type, name, config, is_active) VALUES
            ('gmail', 'Old mailbox', '{}', true), ('telegram', 'Old bot', '{"bot_token": "77:old"}', true);
    """)

    old_version("down", "--timeout", "10")  # the update replaces the containers and keeps the volume
    old_version("up", "--detach", "--wait", "app-db")
    old_version("run", "--rm", "db-migrate")

    assert ask("SELECT filename FROM omen_meta.schema_migrations ORDER BY 1").split() == MIGRATIONS
    assert ask("SELECT name FROM workflows").strip() == "Made before the update"
    assert ask("SELECT title FROM chat_conversations").strip() == "Talked before the update"
    assert ask("SELECT name FROM trigger_channels").strip() == "Old bot"
    assert "applying" not in old_version("run", "--rm", "db-migrate"), "The next start changes nothing"


def test_redis_answers_nobody_without_the_password():
    """It holds the runs and the queue: who can write there can start anything."""
    said = python_in("workflow-worker", """
import os, redis
for password in (None, "a guess", os.environ["REDIS_PASSWORD"]):
    try:
        print(redis.Redis(host="redis", password=password).ping())
    except redis.AuthenticationError as refused:
        print("refused")
""").split()
    assert said == ["refused", "refused", "True"]
