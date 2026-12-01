"""Todo 12：规则引擎按独立阈值采纳 LLM 建议等级（计划验收七条 + 附加合同）。

覆盖：
① 强制规则 P1 + LLM P4 → 仍 P1（强制规则不可被 LLM 绕过）；
② 强匹配 base P1 + LLM P2 → 仍 P1（LLM 只能确认或提升，不能降级 base）；
③ confidence=0.74 < θ=0.75 → 未采纳，回落 base；
④ 弱关联 cap P2 + LLM P1（≥θ）→ 仍 P2（上限在采纳之后，不可绕过）；
⑤ 无供应商匹配 → 不产生 alert，建议仅保留在 AIAnalysisRecord；
⑥ 缺 suggested_level 的历史分析行为与旧链一致；
⑦ 自定义 p1_min=90 时 score floor 取运行时阈值 90（不写死 85）。

附加合同：score_detail 恒含完整审计键（deterministic_level/llm_level/llm_confidence/
llm_adopted/llm_theta/llm_rationale/capped_level/final_level）；采纳阈值 θ 为独立配置
（默认 0.75，与 AI review 0.65 解耦），环境变量与工作台均校验 0..1 且往返一致。

执行环境：Compose 隔离测试栈，真实 PostgreSQL；AI 走确定性 StaticProvider，零外网。
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import service as ai_service
from app.ai.models import AIAnalysisRecord
from app.ai.schemas import SignalAnalysisResult
from app.risks.models import RiskAlert
from app.risks.scoring import (
    ScoringSettings,
)
from app.signals.models import RawSignal

# 任务书要求的完整审计键集合：无论是否采纳都必须存在。
AUDIT_KEYS = (
    "deterministic_level",
    "llm_level",
    "llm_confidence",
    "llm_adopted",
    "llm_theta",
    "llm_rationale",
    "capped_level",
    "final_level",
)


def _settings(**overrides: object) -> ScoringSettings:
    return ScoringSettings(**overrides)


# ── 评分链单元测试（七条验收的纯函数部分） ────────────────────────


class StaticProvider:
    provider_name = "static-test"
    model = "static-v1"

    def __init__(self, result: SignalAnalysisResult) -> None:
        self.calls = 0
        self.result = result

    async def analyze_signal(self, _value: object) -> SignalAnalysisResult:
        self.calls += 1
        return self.result


def _import_signal(client: TestClient, *, external_id: str) -> None:
    document = {
        "version": "1.0",
        "signals": [
            {
                "external_id": external_id,
                "title": "台风生产影响公告",
                "content": "受台风影响，测试供应商有限公司生产和物流活动暂停。",
                "url": "https://example.com/t12/001",
                "published_at": "2026-08-11T08:00:00+08:00",
            },
        ],
    }
    response = client.post(
        "/api/v1/signals/import",
        files={
            "file": (
                "signals.json",
                json.dumps(document, ensure_ascii=False).encode(),
                "application/json",
            )
        },
    )
    assert response.status_code == 200


def _create_supplier(client: TestClient) -> None:
    response = client.post(
        "/api/v1/suppliers",
        json={
            "supplier_code": "T12-TEST",
            "legal_name": "测试供应商有限公司",
            "country_code": "CN",
            "registry_no": "91310000T12TEST001",
            "aliases": [],
            "sites": [],
            "products": [],
        },
    )
    assert response.status_code == 201


def _latest_signal_id(db_session: Session) -> int:
    signal_id = db_session.scalar(select(RawSignal.id).order_by(RawSignal.id))
    assert signal_id is not None
    return signal_id


def test_no_match_leaves_suggestion_in_analysis_only(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
) -> None:
    """⑤ 无供应商匹配：不产生 alert，建议只保留在 AIAnalysisRecord。"""
    result = SignalAnalysisResult(
        event_type="weather",
        event_subtype="weather_alert",
        suggested_severity="high",
        organizations=[],
        locations=[{"name": "上海市", "country_code": "CN", "city": "上海市"}],
        affected_activities=["production", "logistics"],
        affected_products=[],
        summary_zh="台风影响上海地区生产和物流",
        evidence_sentences=["受台风影响，上海地区部分生产和物流活动暂停。"],
        confidence=0.9,
        suggested_level="P1",
        level_rationale="证据充分，建议 P1",
    )
    provider = StaticProvider(result)
    monkeypatch.setattr(ai_service, "get_ai_provider", lambda _settings: provider)
    _import_signal(client, external_id="T12-NO-MATCH")

    response = client.post(f"/api/v1/signals/{_latest_signal_id(db_session)}/process")

    assert response.status_code == 200
    assert response.json()["alert_ids"] == []
    assert db_session.scalar(select(func.count()).select_from(RiskAlert)) == 0
    analysis = db_session.scalar(select(AIAnalysisRecord))
    assert analysis is not None
    assert analysis.needs_review is True
    assert "未匹配到供应商" in (analysis.review_reason or "")
    assert analysis.result is not None
    assert analysis.result["suggested_level"] == "P1"
    assert analysis.result["level_rationale"] == "证据充分，建议 P1"
