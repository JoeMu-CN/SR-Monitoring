"""迁移 0072（天眼查人员快照表）定向验证。

沿用 tests/test_tyc_profile_validity_migration.py 的隔离库模式：在隔离测试库内跑
真实 alembic upgrade/downgrade，绝不连接或写入当前业务库。
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Generator
from pathlib import Path

import pytest
from mofcom_migration_support import isolated_database, run_alembic
from sqlalchemy import Connection, create_engine, inspect, text

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TABLE_NAME = "supplier_personnel_snapshots"
INDEX_NAME = "ix_supplier_personnel_snapshots_supplier_captured"


@pytest.fixture
def migration_database() -> Generator[str]:
    with isolated_database() as database_url:
        yield database_url


def _columns(connection: Connection) -> dict[str, dict[str, object]]:
    rows = (
        connection.execute(
            text(
                "SELECT column_name, column_default, is_nullable, is_identity "
                "FROM information_schema.columns WHERE table_name = :table"
            ),
            {"table": TABLE_NAME},
        )
        .mappings()
        .all()
    )
    return {str(row["column_name"]): dict(row) for row in rows}


def test_upgrade_creates_table_and_downgrade_drops_it(
    migration_database: str,
) -> None:
    # Given / When：隔离库从全新链条升级到 0072。
    run_alembic(migration_database, "upgrade", "0072")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            assert TABLE_NAME in inspector.get_table_names()
            columns = _columns(connection)
            indexes = {
                index["name"]: index
                for index in inspector.get_indexes(TABLE_NAME)
            }
            foreign_keys = {
                fk["constrained_columns"][0]: fk
                for fk in inspector.get_foreign_keys(TABLE_NAME)
            }

        # Then：列类型/可空性与契约一致，主键为 Identity。
        assert columns["id"]["is_identity"] == "YES"
        assert columns["supplier_id"]["is_nullable"] == "NO"
        assert columns["supplier_code"]["is_nullable"] == "NO"
        assert columns["insured_count"]["is_nullable"] == "YES"
        assert columns["personnel_scale"]["is_nullable"] == "YES"
        assert columns["captured_at"]["is_nullable"] == "NO"
        assert columns["signal_id"]["is_nullable"] == "YES"
        assert columns["source"]["is_nullable"] == "NO"
        assert "tianyancha" in str(columns["source"]["column_default"])
        assert "now()" in str(columns["created_at"]["column_default"])

        # Then：外键删除语义符合「供应商级联、信号置空」。
        assert foreign_keys["supplier_id"]["referred_table"] == "suppliers"
        assert foreign_keys["supplier_id"]["options"]["ondelete"] == "CASCADE"
        assert foreign_keys["signal_id"]["referred_table"] == "raw_signals"
        assert foreign_keys["signal_id"]["options"]["ondelete"] == "SET NULL"

        # Then：组合索引支持按供应商取时间段内最新快照。
        assert INDEX_NAME in indexes
        assert indexes[INDEX_NAME]["column_names"] == ["supplier_id", "captured_at"]
    finally:
        engine.dispose()

    # When：降级回 0071。
    run_alembic(migration_database, "downgrade", "0071")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            assert TABLE_NAME not in inspect(connection).get_table_names()
    finally:
        engine.dispose()

    # Then：再次升级可恢复（升降级可逆）。
    run_alembic(migration_database, "upgrade", "head")
    engine = create_engine(migration_database)
    try:
        with engine.connect() as connection:
            assert TABLE_NAME in inspect(connection).get_table_names()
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
