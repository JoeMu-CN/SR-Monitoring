"""天眼查人员快照（阶段 2）定向测试：证据提取、跨期比对与写入幂等。

执行环境：Compose 隔离测试栈，真实 PostgreSQL；不访问任何外网。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agent.models import SupplierPersonnelSnapshot
from app.agent.tyc_personnel import (
    extract_personnel,
    preview_personnel_change,
    previous_snapshot,
    record_personnel_snapshot,
)
from app.agent.tyc_report import TycRiskReport, build_risk_report
from app.signals.models import DataSource, RawSignal
from app.suppliers.models import Supplier

_CODE = "SUP-PERSONNEL-001"
_T0 = datetime(2026, 5, 6, 9, 30, tzinfo=UTC)


def _entry(status: str, raw: str | None, message: str | None = None) -> dict[str, object]:
    return {"status": status, "raw": raw, "message": message}


def _registration_raw(
    *, insured: str | None = "37", scale: str | None = "小于50人"
) -> str:
    """按阶段 1 上游真实格式构造基础工商原文；缺省字段不写该行。"""
    lines = [
        "# 基础工商登记：人员快照测试有限公司",
        "",
        "- tool: `get_company_registration_info`",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 法定代表人 | 张三 |",
    ]
    if insured is not None:
        lines.append(f"| 参保人数 | {insured} |")
    if scale is not None:
        lines.append(f"| 人员规模 | {scale} |")
    lines.append("| 登记状态 | 存续 |")
    return "\n".join(lines)


def _report(
    moment: datetime,
    *,
    insured: str | None = "37",
    scale: str | None = "小于50人",
    with_registration: bool = True,
    code: str = _CODE,
) -> TycRiskReport:
    dimensions: dict[str, object] = {
        "get_risk_overview": _entry(
            "success", "# 风险总览\n\n> 摘要：未发现重点风险命中\n"
        )
    }
    if with_registration:
        dimensions["get_company_registration_info"] = _entry(
            "success", _registration_raw(insured=insured, scale=scale)
        )
    return build_risk_report(
        {
            "status": "success",
            "company_name": "人员快照测试有限公司",
            "dimensions": dimensions,
        },
        supplier_code=code,
        generated_at=moment,
    )


def _supplier(session: Session, code: str = _CODE) -> Supplier:
    supplier = Supplier(
        supplier_code=code,
        legal_name=f"{code} 有限公司",
        country_code="CN",
        enabled=True,
    )
    session.add(supplier)
    session.flush()
    return supplier


def _raw_signal(session: Session, *, title: str) -> int:
    """写入一条最小可用的天眼查信号，作为人员快照的 signal_id 外键来源。"""
    source = session.scalar(select(DataSource).where(DataSource.code == "tianyancha"))
    assert source is not None, "迁移应已注册 tianyancha 信息源"
    signal = RawSignal(
        source_id=source.id,
        title=title,
        content="人员快照测试信号",
        fingerprint=f"fp-personnel-{uuid4().hex}",
        dedup_key=f"dedup-personnel-{uuid4().hex}",
        raw_data={},
    )
    session.add(signal)
    session.flush()
    return signal.id


def _snapshots(session: Session, supplier_id: int) -> list[SupplierPersonnelSnapshot]:
    return list(
        session.scalars(
            select(SupplierPersonnelSnapshot)
            .where(SupplierPersonnelSnapshot.supplier_id == supplier_id)
            .order_by(SupplierPersonnelSnapshot.captured_at)
        )
    )


# ---------------------------------------------------------------------------
# 提取：只认基础工商证据的固定格式
# ---------------------------------------------------------------------------


def test_extract_personnel_reads_insured_count_and_scale() -> None:
    insured, scale = extract_personnel(_report(_T0))

    assert insured == 37
    assert scale == "小于50人"


def test_extract_personnel_without_insured_count() -> None:
    insured, scale = extract_personnel(_report(_T0, insured=None))

    assert insured is None
    assert scale == "小于50人"


def test_extract_personnel_without_registration_dimension() -> None:
    insured, scale = extract_personnel(_report(_T0, with_registration=False))

    assert insured is None
    assert scale is None


# ---------------------------------------------------------------------------
# 比对：首次无上期 / 40 → 37 / 上期 0 不计算百分比
# ---------------------------------------------------------------------------


def test_first_snapshot_has_no_previous_change(db_session: Session) -> None:
    supplier = _supplier(db_session)

    change = record_personnel_snapshot(
        db_session, supplier=supplier, report=_report(_T0), signal_id=None
    )

    assert change is not None
    assert change.current_insured == 37
    assert change.previous_insured is None
    assert change.delta is None
    assert change.percent is None
    assert change.captured_at == _T0
    rows = _snapshots(db_session, supplier.id)
    assert len(rows) == 1
    assert rows[0].supplier_code == _CODE
    assert rows[0].insured_count == 37
    assert rows[0].personnel_scale == "小于50人"
    assert rows[0].source == "tianyancha"
    assert rows[0].signal_id is None


def test_decline_from_40_to_37(db_session: Session) -> None:
    supplier = _supplier(db_session)
    record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured="40"),
        signal_id=None,
    )

    change = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
        signal_id=None,
    )

    assert change is not None
    assert change.current_insured == 37
    assert change.previous_insured == 40
    assert change.delta == -3
    assert change.percent == -7.5
    assert change.captured_at == _T0 + timedelta(days=7)
    rows = _snapshots(db_session, supplier.id)
    assert [row.insured_count for row in rows] == [40, 37]
    assert rows[0].signal_id is None


def test_zero_previous_insured_skips_percent(db_session: Session) -> None:
    supplier = _supplier(db_session)
    record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured="0"),
        signal_id=None,
    )

    change = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
        signal_id=None,
    )

    assert change is not None
    assert change.previous_insured == 0
    assert change.delta == 37
    assert change.percent is None


def test_report_without_insured_count_writes_no_snapshot(db_session: Session) -> None:
    supplier = _supplier(db_session)

    change = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured=None),
        signal_id=None,
    )

    assert change is None
    assert _snapshots(db_session, supplier.id) == []


def test_previous_snapshot_only_returns_earlier_rows(db_session: Session) -> None:
    supplier = _supplier(db_session)
    second_signal = _raw_signal(db_session, title="第二次核查")
    record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured="40"),
        signal_id=second_signal,
    )
    record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
        signal_id=None,
    )

    previous = previous_snapshot(
        db_session, supplier.id, before=_T0 + timedelta(days=7)
    )

    assert previous is not None
    assert previous.insured_count == 40
    assert previous.signal_id == second_signal


# ---------------------------------------------------------------------------
# 幂等：同一信号重放不重复插入，且变化结论仍以上期为基准
# ---------------------------------------------------------------------------


def test_replay_of_same_signal_does_not_insert_duplicate(db_session: Session) -> None:
    supplier = _supplier(db_session)
    first_signal = _raw_signal(db_session, title="第一次核查")
    second_signal = _raw_signal(db_session, title="第二次核查")
    first = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured="40"),
        signal_id=first_signal,
    )
    second = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
        signal_id=second_signal,
    )
    replay = record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
        signal_id=second_signal,
    )

    assert first is not None and first.delta is None
    assert second is not None and second.delta == -3 and second.percent == -7.5
    # 重放返回的是同一条快照相对上期的变化，而不是快照与自身的比较。
    assert replay == second
    rows = _snapshots(db_session, supplier.id)
    assert [row.insured_count for row in rows] == [40, 37]
    assert [row.signal_id for row in rows] == [first_signal, second_signal]


def test_snapshot_rows_cascade_with_supplier_deletion(db_session: Session) -> None:
    """确认测试夹具的供应商级联删除覆盖新表（避免跨用例残留）。"""
    supplier = _supplier(db_session)
    record_personnel_snapshot(
        db_session, supplier=supplier, report=_report(_T0), signal_id=None
    )
    assert len(_snapshots(db_session, supplier.id)) == 1

    db_session.execute(delete(Supplier).where(Supplier.id == supplier.id))
    db_session.flush()

    assert _snapshots(db_session, supplier.id) == []


# ---------------------------------------------------------------------------
# 预览：落库前只读上期并计算，不写快照
# ---------------------------------------------------------------------------


def test_preview_change_reads_previous_without_writing(db_session: Session) -> None:
    supplier = _supplier(db_session)
    record_personnel_snapshot(
        db_session,
        supplier=supplier,
        report=_report(_T0, insured="40"),
        signal_id=None,
    )

    change = preview_personnel_change(
        db_session,
        supplier=supplier,
        report=_report(_T0 + timedelta(days=7), insured="37"),
    )

    assert change is not None
    assert change.current_insured == 37
    assert change.previous_insured == 40
    assert change.delta == -3
    assert change.percent == -7.5
    # 预览只读：不新增快照行。
    assert [row.insured_count for row in _snapshots(db_session, supplier.id)] == [40]


def test_preview_without_insured_count_returns_none(db_session: Session) -> None:
    supplier = _supplier(db_session)

    change = preview_personnel_change(
        db_session, supplier=supplier, report=_report(_T0, insured=None)
    )

    assert change is None
    assert _snapshots(db_session, supplier.id) == []
