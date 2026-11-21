"""规则引擎 v2 双轴评分与信源影响策略的单元测试。"""

from __future__ import annotations

from app.risks.engine.impact import (
    fallback_impact,
    impact_for,
    market_impact,
    policy_impact,
    tyc_impact,
    weather_impact,
)
from app.risks.scoring import (
    ForcedRule,
    ScoringSettings,
    certainty_for_match_types,
    resolve_level_v2,
)


class TestCertainty:
    def test_each_match_type(self) -> None:
        assert certainty_for_match_types({"registry_no"}) == "entity_exact"
        assert certainty_for_match_types({"legal_name"}) == "entity_exact"
        assert certainty_for_match_types({"alias"}) == "entity_exact"
        assert certainty_for_match_types({"site_text"}) == "site_district"
        assert certainty_for_match_types({"site_region"}) == "site_region"
        assert certainty_for_match_types({"product"}) == "product_industry"
        assert certainty_for_match_types({"industry"}) == "product_industry"
        assert certainty_for_match_types({"country"}) == "macro"
        assert certainty_for_match_types({"currency"}) == "macro"

    def test_multi_column_takes_strongest(self) -> None:
        assert certainty_for_match_types({"registry_no", "site_text"}) == "entity_exact"
        assert certainty_for_match_types({"site_text", "site_region"}) == "site_district"
        assert certainty_for_match_types({"product", "country"}) == "product_industry"


class TestResolveLevelV2:
    def _resolve(
        self,
        *,
        band: str,
        certainty: str,
        event_type: str = "weather",
        event_subtype: str | None = "weather_alert",
        match_type: str = "site_region",
        settings: ScoringSettings | None = None,
    ) -> tuple[str, int, dict[str, object]]:
        detail: dict[str, object] = {}
        level, score = resolve_level_v2(
            settings or ScoringSettings(),
            impact_band=band,
            impact_score={
                "critical": 90,
                "high": 70,
                "medium": 50,
                "low": 25,
            }[band],
            impact_source="test",
            impact_mechanism="测试机制",
            impact_facts=["测试因子"],
            certainty=certainty,
            match_type=match_type,
            event_type=event_type,
            event_subtype=event_subtype,
            detail=detail,
            llm_severity="low",
        )
        return level, score, detail

    def test_entity_exact_matrix(self) -> None:
        cases = (
            ("critical", ("P1", 90)),
            ("high", ("P2", 70)),
            ("medium", ("P3", 50)),
            ("low", ("P4", 25)),
        )
        for band, expected in cases:
            level, score, _ = self._resolve(
                band=band, certainty="entity_exact", match_type="registry_no"
            )
            assert (level, score) == expected

    def test_ceiling_caps_weaker_certainty(self) -> None:
        cases = (
            ("critical", "site_district", "site_text", ("P2", 90)),
            ("critical", "site_region", "site_region", ("P3", 90)),
            ("high", "site_region", "site_region", ("P3", 70)),
            ("critical", "product_industry", "product", ("P3", 90)),
            ("critical", "macro", "country", ("P4", 90)),
        )
        for band, certainty, match_type, expected in cases:
            level, score, _ = self._resolve(
                band=band, certainty=certainty, match_type=match_type
            )
            assert (level, score) == expected

    def test_detail_audit_keys(self) -> None:
        _, _, detail = self._resolve(
            band="high", certainty="entity_exact", match_type="registry_no"
        )
        assert detail["engine"] == "v2"
        assert detail["impact"] == 70
        assert detail["impact_level"] == "high"
        assert detail["certainty"] == "entity_exact"
        assert detail["certainty_ceiling"] == "P1"
        assert detail["final_level"] == "P2"
        assert detail["llm_severity"] == "low"

    def test_forced_rule_is_exception_channel(self) -> None:
        # product 匹配的上限是 P3；强制规则是唯一能突破上限的通道。
        settings = ScoringSettings(
            forced_rules=(
                ForcedRule(
                    name="test_product_sanction",
                    description="测试：产品命中制裁",
                    event_types=("compliance",),
                    match_types=("product",),
                    forced_level="P1",
                    reason="测试",
                ),
            )
        )
        level, score, detail = self._resolve(
            band="high",
            certainty="product_industry",
            match_type="product",
            event_type="compliance",
            event_subtype="sanctions",
            settings=settings,
        )
        assert level == "P1"
        assert score == 100
        assert detail["impact"] == 100
        assert detail["forced_rule"] is not None
        assert detail["final_level"] == "P1"


class TestTycImpact:
    def _raw(self, *dimensions: dict[str, object]) -> dict[str, object]:
        return {"dimensions": list(dimensions)}

    def test_executed_is_critical(self) -> None:
        impact = tyc_impact(
            self._raw({"key": "get_default_event_info", "hit": True, "summary": "被执行"})
        )
        assert (impact.band, impact.score, impact.mechanism) == ("critical", 90, "履约能力")

    def test_hearing_is_high(self) -> None:
        impact = tyc_impact(
            self._raw({"key": "get_hearing_notice", "hit": True, "summary": "开庭"})
        )
        assert (impact.band, impact.score) == ("high", 70)

    def test_governance_change_is_medium(self) -> None:
        impact = tyc_impact(
            self._raw(
                {
                    "key": "get_change_records",
                    "hit": True,
                    "summary": "2026-07-14 法定代表人变更",
                }
            )
        )
        assert (impact.band, impact.score, impact.mechanism) == ("medium", 50, "治理变动")

    def test_other_change_is_low(self) -> None:
        impact = tyc_impact(
            self._raw({"key": "get_change_records", "hit": True, "summary": "章程备案"})
        )
        assert (impact.band, impact.score, impact.mechanism) == ("low", 25, "一般变更")

    def test_no_risk_hit_marks_review(self) -> None:
        impact = tyc_impact(self._raw({"key": "get_administrative_license", "hit": True}))
        assert impact.needs_review is True
        assert impact.band == "medium"


class TestOtherStrategies:
    def test_weather_colors(self) -> None:
        assert weather_impact("", "大雾红色预警").band == "critical"
        assert weather_impact("", "大雾橙色预警").band == "high"
        assert weather_impact("", "大雾黄色预警").band == "medium"
        assert weather_impact("", "大雾蓝色预警").band == "low"

    def test_weather_severe_without_color(self) -> None:
        assert weather_impact("", "东北地区有暴雪").band == "high"

    def test_weather_default(self) -> None:
        assert weather_impact("每日天气提示", "气温小幅下降").band == "medium"

    def test_policy_keywords(self) -> None:
        assert policy_impact("", "实施全面制裁").band == "critical"
        assert policy_impact("", "新增出口管制清单").band == "high"

    def test_policy_mechanism_differs_by_dimension(self) -> None:
        # 同一句制裁文本，三个宏观维度给出不同机制，机制表因此不会雷同。
        text = "实施全面制裁"
        assert policy_impact("", text, "geopolitical").mechanism == "准入限制"
        assert policy_impact("", text, "economic").mechanism == "贸易摩擦"
        assert policy_impact("", text, "policy").mechanism == "政策与合规"

    def test_economic_exchange_rate_mechanism(self) -> None:
        impact = policy_impact("", "人民币汇率大幅波动", "economic")
        assert impact.mechanism == "汇率波动"
        assert impact.band == "medium"

    def test_industry_logistics_mechanism(self) -> None:
        impact = policy_impact("", "港口拥堵导致运价上涨", "industry")
        assert impact.mechanism == "供应链中断"
        assert impact.band == "medium"

    def test_market_band(self) -> None:
        assert market_impact("high").band == "high"
        assert market_impact(None).band == "medium"

    def test_fallback(self) -> None:
        assert fallback_impact(event_type="other", title="", content="").band == "medium"


class TestImpacForDispatch:
    def test_corporate_with_dimensions_uses_tyc(self) -> None:
        impact = impact_for(
            "corporate",
            event_type="judicial",
            event_subtype="judicial_case",
            raw_data={"dimensions": [{"key": "get_hearing_notice", "hit": True}]},
            title="",
            content="",
        )
        assert impact.band == "high"

    def test_corporate_without_dimensions_falls_back(self) -> None:
        impact = impact_for(
            "corporate",
            event_type="corporate",
            event_subtype=None,
            raw_data=None,
            title="",
            content="",
        )
        assert impact.source.startswith("fallback:")

    def test_natural_uses_weather(self) -> None:
        impact = impact_for(
            "natural",
            event_type="weather",
            event_subtype="weather_alert",
            raw_data=None,
            title="大雾橙色预警",
            content="",
        )
        assert impact.band == "high"

    def test_industry_market_uses_band(self) -> None:
        impact = impact_for(
            "industry",
            event_type="market",
            event_subtype="commodity_price_move",
            raw_data=None,
            title="",
            content="",
            suggested_severity="critical",
        )
        assert impact.band == "critical"


class TestDimensionImpactPolicy:
    """各维度声明的机制表必须完整、可区分，并与影响策略真实产出的机制一致。"""

    def test_total_rows_within_expected_range(self) -> None:
        from app.risks.engine.dimensions import default_dimensions

        total = sum(len(d.impact_policy) for d in default_dimensions())
        assert 30 <= total <= 45

    def test_every_dimension_declares_policy(self) -> None:
        from app.risks.engine.dimensions import default_dimensions

        for key, dimension in {d.key: d for d in default_dimensions()}.items():
            assert dimension.impact_policy, f"{key} 未声明 impact_policy"

    def test_dimension_tables_are_not_identical(self) -> None:
        from app.risks.engine.dimensions import default_dimensions

        signatures = {
            key: tuple((m.mechanism, m.band) for m in d.impact_policy)
            for key, d in {d.key: d for d in default_dimensions()}.items()
        }
        assert len(set(signatures.values())) == len(signatures)


    def test_db_override_keeps_impact_policy(self) -> None:
        from app.risks.engine.dimensions import default_dimensions
        from app.risks.engine.registry import build_draft_dimension

        for base in default_dimensions():
            runtime = build_draft_dimension(
                base,
                stored_overrides={"match_columns": list(base.match_columns)},
                draft_overrides={"certainty_ceilings": {"macro": "P4"}},
                global_overrides=None,
                enabled=True,
            )
            assert runtime.config.impact_policy == base.impact_policy, base.key
