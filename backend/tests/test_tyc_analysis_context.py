"""天眼查画像分析上下文的纯函数测试（不访问网络/数据库）。

覆盖预算契约：全部维度元数据优先保留、成功维度基础预算、稳定顺序扩展、
超限显式采样而不丢尾部维度、原文脱敏、原文缺失标记、查询未完成标记。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.agent.tyc_analysis_context import (
    _MAX_CONTEXT_CHARS,
    ANALYSIS_CONTEXT_VERSION,
    build_analysis_context,
    build_coverage_note,
    is_supplier_profile_context,
    load_analysis_context,
    render_analysis_context,
    report_payload,
)
from app.agent.tyc_personnel import PersonnelChange
from app.agent.tyc_report import TycRiskReport, build_risk_report

SUPPLIER_CODE = "SUP-CTX-001"
GENERATED_AT = datetime(2026, 9, 29, 4, 30, tzinfo=UTC)
# 尾部维度事实：证明原文后段能进入上下文，而非只保留前 600 字摘要。
TAIL_FACT = "判决结果：败诉，赔偿金额 320 万元，2026-09-20 结案"


def _entry(status: str, raw: str | None, message: str | None = None) -> dict[str, object]:
    return {"status": status, "raw": raw, "message": message}


def _results(dimensions: dict[str, object]) -> dict[str, object]:
    return {
        "status": "success",
        "company_name": "上下文测试有限公司",
        "credit_code": "91330000CTXTEST001",
        "reg_status": "存续",
        "dimensions": dimensions,
    }


def _build(results: dict[str, object]) -> tuple[TycRiskReport, object]:
    report = build_risk_report(results, supplier_code=SUPPLIER_CODE, generated_at=GENERATED_AT)
    return report, build_analysis_context(results, report=report)


def _raw_judicial(tail_fact: str = TAIL_FACT, filler: int = 0) -> str:
    body = "\n".join(
        [
            "# 风险合规：上下文测试有限公司",
            "",
            "- tool: `get_judicial_case`",
            "",
            "> 摘要：该查询实体共有1条司法案件记录。",
            "",
            "### 明细（1 条）",
            "",
            "| # | 案号 | 案件身份 | 案由 | 审理时间 |",
            "|---|---|---|---|---|",
        ]
    )
    padding = "\n".join(f"| {index} | 记录{index} | - | - | - |" for index in range(filler))
    return f"{body}\n{padding}\n{tail_fact}\n"


def test_context_keeps_report_metadata_for_every_returned_dimension() -> None:
    """全部实际返回维度都进入上下文（含非成功维度），元数据不被预算裁掉。"""
    report, context = _build(
        _results(
            {
                "get_risk_overview": _entry("success", "# 风险总览\n\n> 摘要：警示 1 条。\n"),
                "get_judicial_case": _entry("success", _raw_judicial()),
                "get_default_event_info": _entry("error", None, "接口超时"),
                "get_hearing_notice": _entry("empty", None, "未发现记录"),
            }
        )
    )

    assert [item.key for item in context.dimensions] == [
        finding.key for finding in report.dimensions
    ]
    assert [item.status.value for item in context.dimensions] == [
        "success",
        "success",
        "error",
        "empty",
    ]
    assert context.incomplete_dimensions == ["get_default_event_info"]
    assert context.query_incomplete is True
    assert context.context_version == ANALYSIS_CONTEXT_VERSION
    assert context.company_name == "上下文测试有限公司"
    assert context.generated_at == GENERATED_AT


def test_context_excerpt_carries_tail_fact_not_only_summary() -> None:
    """关键事实位于原文尾部时仍进入上下文（此前只有 600 字摘要）。"""
    _, context = _build(
        _results({"get_judicial_case": _entry("success", _raw_judicial(filler=40))})
    )

    excerpt = context.dimensions[0].raw_excerpt
    assert excerpt is not None
    assert TAIL_FACT in excerpt
    assert context.dimensions[0].summary


def test_context_excerpt_state_is_complete_when_under_base_budget() -> None:
    _, context = _build(
        _results({"get_judicial_case": _entry("success", "# 司法\n\n> 摘要：1 条记录。\n")})
    )

    assert context.dimensions[0].raw_state == "complete"


def test_coverage_note_is_silent_when_all_dimensions_done() -> None:
    """所有维度都查成且原文可得：不提示，摘要不被免责句污染。"""
    _, context = _build(
        _results({"get_judicial_case": _entry("success", "# 司法\n\n> 摘要：1 条记录。\n")})
    )

    assert context.dimensions[0].raw_state == "complete"
    assert build_coverage_note(context) is None


def test_coverage_note_ignores_sampled_excerpts() -> None:
    """原文按预算采样截断不算核查不完整：不再触发摘要提示。"""
    _, context = _build(
        _results({"get_judicial_case": _entry("success", _raw_judicial(filler=1200))})
    )

    assert context.dimensions[0].raw_state == "sampled"
    assert build_coverage_note(context) is None


def test_coverage_note_names_dimensions_that_failed() -> None:
    """确实查不成的维度用直白文案点名，避免用户误读为无风险。"""
    _, context = _build(
        _results(
            {
                "get_judicial_case": _entry("success", "# 司法\n\n> 摘要：1 条记录。\n"),
                "get_court_notice": _entry("error", None, "网络超时"),
            }
        )
    )

    assert build_coverage_note(context) == (
        "本次核查缺少：法院公告。结果可能不完整，不宜视为无风险。"
    )


def test_missing_raw_is_marked_unavailable() -> None:
    """成功但原文缺失、失败与非成功维度都标 unavailable，不伪造原文。"""
    _, context = _build(
        _results(
            {
                "get_risk_overview": _entry("success", None),
                "get_default_event_info": _entry("busy", None),
            }
        )
    )

    assert [item.raw_state for item in context.dimensions] == [
        "unavailable",
        "unavailable",
    ]
    assert all(item.raw_excerpt is None for item in context.dimensions)


def test_context_masks_sensitive_numbers_in_raw_excerpt() -> None:
    _, context = _build(
        _results(
            {
                "get_judicial_case": _entry(
                    "success",
                    "# 司法\n\n> 摘要：联系 13800138000，证件 330203199003074512。\n",
                )
            }
        )
    )

    excerpt = context.dimensions[0].raw_excerpt
    assert excerpt is not None
    assert "13800138000" not in excerpt
    assert "330203199003074512" not in excerpt
    assert "[已脱敏]" in excerpt


def test_long_report_stays_within_budget_and_keeps_tail_dimensions() -> None:
    """超长原文下整体 JSON 有界，且尾部维度不会因前缀裁切而消失。"""
    dimensions: dict[str, object] = {
        "get_risk_overview": _entry("success", _raw_judicial(filler=200)),
        "get_judicial_case": _entry("success", _raw_judicial(filler=200)),
        "get_hearing_notice": _entry("success", _raw_judicial(filler=200)),
        "get_court_notice": _entry("success", _raw_judicial(filler=200)),
        "get_change_records": _entry("success", _raw_judicial(filler=200)),
        "get_actual_controller": _entry("success", _raw_judicial(filler=200)),
        "get_administrative_license": _entry("success", _raw_judicial(filler=200)),
        "get_random_check": _entry("success", _raw_judicial(filler=200)),
        "get_spot_check_info": _entry("success", _raw_judicial(filler=200)),
        "get_credit_evaluation": _entry("success", _raw_judicial(filler=200)),
    }
    _, context = _build(_results(dimensions))

    rendered = render_analysis_context(context)
    assert len(rendered) <= _MAX_CONTEXT_CHARS
    # 维度按报告固定顺序全部保留：末尾维度不会因全局前缀裁切而消失或丢片段。
    assert [item.key for item in context.dimensions] == [
        finding.key
        for finding in build_risk_report(
            _results(dimensions), supplier_code=SUPPLIER_CODE, generated_at=GENERATED_AT
        ).dimensions
    ]
    assert context.dimensions[-1].key == "get_actual_controller"
    assert context.dimensions[-1].raw_excerpt is not None
    assert any(item.raw_state == "sampled" for item in context.dimensions)


def test_sampled_excerpt_keeps_head_and_tail_with_explicit_marker() -> None:
    """采样片段保留首尾并显式标记省略，尾部事实不丢。"""
    _, context = _build(
        _results({"get_judicial_case": _entry("success", _raw_judicial(filler=200))})
    )

    excerpt = context.dimensions[0].raw_excerpt
    assert excerpt is not None
    assert context.dimensions[0].raw_state == "sampled"
    assert "中段采样省略" in excerpt
    assert excerpt.endswith(TAIL_FACT)


def _raw_change_records() -> str:
    preamble = "\n".join(
        f"> 口径说明{index}：变更时间不等同任职起始日期，不得以记录创建日期补齐。"
        for index in range(20)
    )
    sections = []
    for index in range(1, 8):
        if index == 1:
            project, before, after = "负责人变更（法定代表人）", "张弛", "姜云富"
        elif index == 7:
            project = "高级管理人员备案"
            before, after = "王剑（董事，总经理）", "王剑（董事，经理）"
        else:
            project, before, after = f"备案变更{index}", f"前值{index}", f"后值{index}"
        # 第 2 条起填充说明，使总长度超过单维度预算，同时保证最新一条仍在头部。
        notes = (
            [] if index == 1 else [f"> 记录说明{index}：仅用于撑满上下文预算。" for _ in range(15)]
        )
        sections.append(
            "\n".join(
                [
                    f"#### 第 {index} 条 · 2025-11-0{index} · {project}",
                    "",
                    *notes,
                    "",
                    "##### 变更前原文",
                    "",
                    "```text",
                    before,
                    "```",
                    "",
                    "##### 变更后原文",
                    "",
                    "```text",
                    after,
                    "```",
                    "",
                ]
            )
        )
    return (
        "# 变更记录：上下文测试有限公司\n\n"
        + preamble
        + "\n\n### 变更记录（7 条）\n\n"
        + "\n".join(sections)
    )


def test_change_records_excerpt_keeps_newest_records_instead_of_oldest_tail() -> None:
    """变更记录「最新在前」：采样只留头部，最新负责人变更进入上下文，最旧一条不占尾部。"""
    raw = _raw_change_records()
    _, context = _build(_results({"get_change_records": _entry("success", raw)}))

    dimension = context.dimensions[0]
    excerpt = dimension.raw_excerpt
    assert excerpt is not None
    assert dimension.raw_state == "sampled"
    assert "姜云富" in excerpt
    assert "王剑（董事，总经理）" not in excerpt
    assert excerpt.rstrip().endswith("…")


def test_anchor_failure_marks_query_incomplete() -> None:
    """锚定未成功时即使维度齐全也标记查询未完成。"""
    results = _results({"get_risk_overview": _entry("success", "# 风险\n\n> 摘要：1 条。\n")})
    results["status"] = "empty"

    report = build_risk_report(
        results, supplier_code=SUPPLIER_CODE, generated_at=GENERATED_AT
    )
    context = build_analysis_context(results, report=report)

    assert context.query_incomplete is True


def test_report_payload_strips_only_known_private_field() -> None:
    """共享提取只移除私有上下文字段；其他未知键保留给 extra=forbid 拒绝。"""
    _, context = _build(
        _results({"get_risk_overview": _entry("success", "# 风险\n\n> 摘要：1 条。\n")})
    )
    raw_data = {
        "report_kind": "supplier_profile",
        "company_name": "上下文测试有限公司",
        "analysis_context": context.model_dump(mode="json"),
        "unexpected": 1,
    }

    payload = report_payload(raw_data)

    assert payload is not None
    assert "analysis_context" not in payload
    assert payload["unexpected"] == 1


def test_load_analysis_context_round_trips_and_rejects_damaged() -> None:
    _, context = _build(
        _results({"get_risk_overview": _entry("success", "# 风险\n\n> 摘要：1 条。\n")})
    )

    loaded = load_analysis_context(
        {"analysis_context": context.model_dump(mode="json")}
    )
    damaged = load_analysis_context({"analysis_context": {"context_version": "x"}})
    missing = load_analysis_context({"report_kind": "supplier_profile"})

    assert loaded == context
    assert damaged is None
    assert missing is None


def test_is_supplier_profile_context_is_machine_routable() -> None:
    _, context = _build(
        _results({"get_risk_overview": _entry("success", "# 风险\n\n> 摘要：1 条。\n")})
    )
    rendered = render_analysis_context(context)

    assert is_supplier_profile_context(rendered) is True
    assert is_supplier_profile_context("受大风影响，港区停止装卸作业。") is False
    assert is_supplier_profile_context(json.dumps({"context_version": "other"})) is False
    assert is_supplier_profile_context("[1, 2]") is False


def _personnel_change() -> PersonnelChange:
    return PersonnelChange(
        current_insured=37,
        previous_insured=40,
        delta=-3,
        percent=-7.5,
        captured_at=GENERATED_AT,
    )


def _minimal_results() -> dict[str, object]:
    return _results({"get_risk_overview": _entry("success", "# 风险\n\n> 摘要：1 条。\n")})


def test_personnel_change_is_injected_into_context() -> None:
    """传入阶段 2 的人员变化后，上下文按原值携带该事实（40 → 37）。"""
    results = _minimal_results()
    report = build_risk_report(
        results, supplier_code=SUPPLIER_CODE, generated_at=GENERATED_AT
    )

    context = build_analysis_context(
        results, report=report, personnel_change=_personnel_change()
    )

    view = context.model_dump(mode="json")["personnel_change"]
    assert view is not None
    assert view["current_insured"] == 37
    assert view["previous_insured"] == 40
    assert view["delta"] == -3
    assert view["percent"] == -7.5
    assert str(view["captured_at"]).startswith("2026-09-29T04:30:00")


def test_personnel_change_defaults_to_none_without_facts() -> None:
    """未传人员变化时字段为 None，不伪造数据。"""
    _, context = _build(_minimal_results())

    assert context.personnel_change is None
    assert context.model_dump(mode="json")["personnel_change"] is None


def test_legacy_raw_data_without_personnel_change_still_loads() -> None:
    """历史 raw_data 的旧上下文没有该字段，仍按同一版本解析成功。"""
    _, context = _build(_minimal_results())
    legacy = context.model_dump(mode="json")
    assert legacy.pop("personnel_change") is None

    loaded = load_analysis_context({"analysis_context": legacy})

    assert loaded is not None
    assert loaded.personnel_change is None


def test_personnel_change_does_not_break_context_budget() -> None:
    """人员变化始终保留，超长报告仍让整个 JSON 受 10000 字上限保护。"""
    dimensions: dict[str, object] = {
        key: _entry("success", _raw_judicial(filler=200))
        for key in (
            "get_risk_overview",
            "get_judicial_case",
            "get_hearing_notice",
            "get_court_notice",
            "get_change_records",
            "get_actual_controller",
            "get_administrative_license",
            "get_random_check",
            "get_spot_check_info",
            "get_credit_evaluation",
        )
    }
    results = _results(dimensions)
    report = build_risk_report(
        results, supplier_code=SUPPLIER_CODE, generated_at=GENERATED_AT
    )

    context = build_analysis_context(
        results, report=report, personnel_change=_personnel_change()
    )

    assert len(render_analysis_context(context)) <= _MAX_CONTEXT_CHARS
    assert context.personnel_change is not None
    assert context.personnel_change.current_insured == 37