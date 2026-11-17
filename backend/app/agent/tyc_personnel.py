"""天眼查人员快照：抽取参保人数/人员规模并做跨期确定性比对（阶段 2）。

输入是阶段 1 已构造好的 ``TycRiskReport``：基础工商维度
（``get_company_registration_info``）把关键字段写进 ``evidence_refs``，格式固定为
``参保人数 37`` / ``人员规模 小于50人``。本模块只读取证据文本，不改阶段 1 的解析
产物，也不参与评分或 LLM 研判；变化结论留给后续阶段引用。落库前可用
``preview_personnel_change`` 只读预览上期比对结果（不写快照），供 AI 上下文使用。

事务契约：只插入不提交，由调用方（报告落库）统一提交或回滚。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.models import SupplierPersonnelSnapshot
from app.agent.tyc_report import TycRiskReport
from app.suppliers.models import Supplier

PERSONNEL_SOURCE = "tianyancha"
_REGISTRATION_TOOL = "get_company_registration_info"
_INSURED_RE = re.compile(r"^参保人数\s+(\d+)$")
_SCALE_RE = re.compile(r"^人员规模\s+(.+)$")


@dataclass(frozen=True, slots=True)
class PersonnelChange:
    """一次核查相对上一条快照的人员变化；无上期时只给出本期值。

    ``delta`` 与 ``percent`` 都要求上期参保人数非空；``percent`` 额外要求上期大于
    0，避免除零并用 None 明确表达「不可比」。
    """

    current_insured: int | None
    previous_insured: int | None
    delta: int | None
    percent: float | None
    captured_at: datetime


def extract_personnel(report: TycRiskReport) -> tuple[int | None, str | None]:
    """从报告证据里提取（参保人数，人员规模）；缺失的字段返回 None。

    只认阶段 1 的基础工商维度与固定证据格式；维度缺失、查询失败或该字段未披露时
    不猜测、不推断，直接返回 None。
    """
    insured: int | None = None
    scale: str | None = None
    for finding in report.dimensions:
        if finding.key != _REGISTRATION_TOOL:
            continue
        for ref in finding.evidence_refs:
            text = ref.strip()
            if insured is None:
                insured_match = _INSURED_RE.match(text)
                if insured_match is not None:
                    insured = int(insured_match.group(1))
            if scale is None:
                scale_match = _SCALE_RE.match(text)
                if scale_match is not None:
                    scale = scale_match.group(1).strip() or None
        # 维度内证据已扫描完，命中任一字段即无需再看其它维度。
        if insured is not None or scale is not None:
            break
    return insured, scale


def previous_snapshot(
    session: Session, supplier_id: int, before: datetime
) -> SupplierPersonnelSnapshot | None:
    """取 ``captured_at < before`` 的最新一条快照；同一时刻按主键取最后写入。"""
    return session.scalar(
        select(SupplierPersonnelSnapshot)
        .where(
            SupplierPersonnelSnapshot.supplier_id == supplier_id,
            SupplierPersonnelSnapshot.captured_at < before,
        )
        .order_by(
            SupplierPersonnelSnapshot.captured_at.desc(),
            SupplierPersonnelSnapshot.id.desc(),
        )
        .limit(1)
    )


def preview_personnel_change(
    session: Session, *, supplier: Supplier, report: TycRiskReport
) -> PersonnelChange | None:
    """只读预览本次核查相对上期的参保人数变化；不写库、不 flush。

    口径与 ``record_personnel_snapshot`` 一致：本期值同样取自报告证据，上期取
    ``captured_at < report.generated_at`` 的最新快照；无参保人数时返回 None。
    供落库前的 AI 上下文引用人员变化，快照写入仍由落库路径负责。
    """
    insured, _scale = extract_personnel(report)
    if insured is None:
        return None
    previous = previous_snapshot(session, supplier.id, before=report.generated_at)
    return _change(
        current_insured=insured,
        previous=previous,
        captured_at=report.generated_at,
    )


def record_personnel_snapshot(
    session: Session,
    *,
    supplier: Supplier,
    report: TycRiskReport,
    signal_id: int | None,
) -> PersonnelChange | None:
    """写入本次人员快照并返回相对上期的变化；无参保人数时不写空快照。

    - 幂等：同一 ``signal_id``（或缺失信号时同一 ``captured_at``）已有快照时不再
      插入，直接返回基于上一条快照的变化结论；
    - 上期快照按 ``captured_at < 本次`` 查找，因此同一时刻的多条记录不会互相比较；
    - 只 ``flush`` 不 ``commit``，由调用方事务统一提交。
    """
    insured, scale = extract_personnel(report)
    if insured is None:
        return None
    existing = _existing_snapshot(
        session, supplier_id=supplier.id, report=report, signal_id=signal_id
    )
    if existing is not None:
        previous = previous_snapshot(
            session, existing.supplier_id, before=existing.captured_at
        )
        return _change(
            current_insured=existing.insured_count,
            previous=previous,
            captured_at=existing.captured_at,
        )
    previous = previous_snapshot(session, supplier.id, before=report.generated_at)
    session.add(
        SupplierPersonnelSnapshot(
            supplier_id=supplier.id,
            supplier_code=supplier.supplier_code,
            insured_count=insured,
            personnel_scale=scale,
            captured_at=report.generated_at,
            signal_id=signal_id,
            source=PERSONNEL_SOURCE,
        )
    )
    session.flush()
    return _change(
        current_insured=insured,
        previous=previous,
        captured_at=report.generated_at,
    )


def _existing_snapshot(
    session: Session,
    *,
    supplier_id: int,
    report: TycRiskReport,
    signal_id: int | None,
) -> SupplierPersonnelSnapshot | None:
    """按信号（优先）或快照时刻查已写入快照，用于重放幂等。"""
    statement = select(SupplierPersonnelSnapshot).where(
        SupplierPersonnelSnapshot.supplier_id == supplier_id
    )
    if signal_id is not None:
        statement = statement.where(SupplierPersonnelSnapshot.signal_id == signal_id)
    else:
        statement = statement.where(
            SupplierPersonnelSnapshot.captured_at == report.generated_at
        )
    return session.scalar(
        statement.order_by(SupplierPersonnelSnapshot.id.desc()).limit(1)
    )


def _change(
    *,
    current_insured: int | None,
    previous: SupplierPersonnelSnapshot | None,
    captured_at: datetime,
) -> PersonnelChange:
    """构造变化结论：上期缺失或不可比时 delta/percent 为 None。"""
    previous_insured = previous.insured_count if previous is not None else None
    delta: int | None = None
    percent: float | None = None
    if previous_insured is not None and current_insured is not None:
        delta = current_insured - previous_insured
        if previous_insured > 0:
            percent = round(delta / previous_insured * 100, 1)
    return PersonnelChange(
        current_insured=current_insured,
        previous_insured=previous_insured,
        delta=delta,
        percent=percent,
        captured_at=captured_at,
    )
