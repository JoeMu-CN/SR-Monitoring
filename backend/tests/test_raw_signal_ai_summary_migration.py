"""迁移 0074（采集记录 AI 摘要列）定向验证。

沿用 tests/test_supplier_personnel_snapshot_migration.py 的隔离库模式：在隔离测试库
内跑真实 alembic upgrade/downgrade，绝不连接或写入当前业务库。
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path

import pytest
from mofcom_migration_support import isolated_database, run_alembic
from sqlalchemy import Connection, create_engine, text

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TABLE_NAME = "raw_signals"
COLUMN_NAME = "ai_summary"


@pytest.fixture
def migration_database() -> Generator[str]:
    with isolated_database() as database_url:
        yield database_url


def _columns(connection: Connection) -> dict[str, dict[str, object]]:
    rows = (
        connection.execute(
            text(
                "SELECT column_name, column_default, is_nullable, data_type "
                "FROM information_schema.columns WHERE table_name = :table"
            ),
            {"table": TABLE_NAME},
        )
        .mappings()
        .all()
    )
    return {str(row["column_name"]): dict(row) for row in rows}


def test_upgrade_adds_column_and_downgrade_drops_it(migration_database: str) -> None:
    # Given / When：隔离库升级到 0073（加入列之前）。
    run_alembic(migration_database, "upgrade", "0073")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            assert COLUMN_NAME not in _columns(connection)
    finally:
        engine.dispose()

    # When：升级到 0074。
    run_alembic(migration_database, "upgrade", "0074")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            columns = _columns(connection)
        # Then：新增可空 Text 列，无默认值（旧行保持 NULL）。
        assert COLUMN_NAME in columns
        assert columns[COLUMN_NAME]["is_nullable"] == "YES"
        assert columns[COLUMN_NAME]["data_type"] == "text"
        assert columns[COLUMN_NAME]["column_default"] is None
    finally:
        engine.dispose()

    # When：降级回 0073。
    run_alembic(migration_database, "downgrade", "0073")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            assert COLUMN_NAME not in _columns(connection)
    finally:
        engine.dispose()

    # Then：再次升级可恢复（升降级可逆）。
    run_alembic(migration_database, "upgrade", "head")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            assert COLUMN_NAME in _columns(connection)
    finally:
        engine.dispose()


def test_alembic_heads_is_unique_0074(migration_database: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=BACKEND_ROOT,
        env=os.environ | {"DATABASE_URL": migration_database},
        check=True,
        capture_output=True,
        text=True,
    )
    heads = [line for line in result.stdout.splitlines() if line.strip()]

    assert len(heads) == 1
    assert heads[0].startswith("0074")
