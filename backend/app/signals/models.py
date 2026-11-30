from datetime import datetime
from typing import Final

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Mapper, mapped_column, relationship

from app.database import Base

LEGACY_VALIDITY_REASON: Final = (
    "'{\"code\":\"legacy_unmigrated\",\"anchor_source\":\"legacy\","
    "\"details\":{}}'::jsonb"
)
PENDING_VALIDITY_REASON: Final = (
    "'{\"code\":\"pending_classification\",\"anchor_source\":\"collected_at\","
    "\"details\":{}}'::jsonb"
)
VALIDITY_REASON_SHAPE: Final = (
    "jsonb_typeof(validity_reason) = 'object' AND "
    "validity_reason ?& ARRAY['code','anchor_source','details'] AND "
    "validity_reason - ARRAY['code','anchor_source','details'] = '{}'::jsonb AND "
    "jsonb_typeof(validity_reason->'code') = 'string' AND "
    "validity_reason->>'code' <> '' AND validity_reason->>'anchor_source' IN "
    "('published_at','collected_at','official_valid_until','event_end','legacy') AND "
    "jsonb_typeof(validity_reason->'details') = 'object'"
)

# ck_data_sources_validity_policy 的规范文本：0047 文本去掉 review 键白名单与
# review_required 类型 / review_days 取值子句（信源级复核配置由 0054 迁移清理）。
# 必须与 alembic/versions/0054_source_validity_review_removal.py 的 SOURCE_POLICY_CHECK
# 保持一致；测试 test_source_validity_review_removal_migration.py 会做等价性断言。
DATA_SOURCE_VALIDITY_POLICY_PROFILE_VALUES: Final = """
'weather_alert', 'geological_hazard', 'public_health_restriction',
'industrial_accident', 'regional_resource_constraint', 'transport_disruption',
'public_security', 'armed_conflict', 'political_instability', 'sanctions',
'export_control', 'trade_tariff', 'policy_draft', 'regulatory_change',
'compliance_violation', 'judicial_case', 'adverse_registry', 'corporate_distress',
'bankruptcy_proceeding', 'cyber_incident', 'market_price_point',
'raw_material_shortage', 'monthly_macro_indicator', 'industry_capacity_shift',
'reputation_event', 'supplier_performance_incident', 'other'
"""
DATA_SOURCE_VALIDITY_POLICY_CHECK: Final = f"""
validity_policy IS NULL OR (
    jsonb_typeof(validity_policy) = 'object'
    AND validity_policy ? 'mode'
    AND validity_policy - ARRAY[
        'profile', 'mode', 'fixed_days', 'grace_days', 'critical_grace_days'
    ] = '{{}}'::jsonb
    AND (NOT validity_policy ? 'profile' OR validity_policy->>'profile' IN (
{DATA_SOURCE_VALIDITY_POLICY_PROFILE_VALUES}))
    AND CASE validity_policy->>'mode'
        WHEN 'fixed_days' THEN
            validity_policy ? 'fixed_days'
            AND validity_policy->>'fixed_days' ~ '^[0-9]+$'
            AND (validity_policy->>'fixed_days')::integer BETWEEN 1 AND 3650
            AND NOT validity_policy ?| ARRAY['grace_days', 'critical_grace_days']
        WHEN 'until_superseded' THEN
            validity_policy ? 'fixed_days'
            AND validity_policy->>'fixed_days' ~ '^[0-9]+$'
            AND (validity_policy->>'fixed_days')::integer BETWEEN 1 AND 3650
            AND NOT validity_policy ?| ARRAY['grace_days', 'critical_grace_days']
        WHEN 'until_revoked' THEN
            NOT validity_policy ?| ARRAY['fixed_days', 'grace_days', 'critical_grace_days']
        WHEN 'event_end_plus_grace' THEN
            validity_policy ? 'grace_days'
            AND validity_policy->>'grace_days' ~ '^[0-9]+$'
            AND (validity_policy->>'grace_days')::integer BETWEEN 1 AND 3650
            AND NOT validity_policy ?| ARRAY['fixed_days']
            AND (
                NOT validity_policy ? 'critical_grace_days'
                OR (
                    validity_policy->>'critical_grace_days' ~ '^[0-9]+$'
                    AND (validity_policy->>'critical_grace_days')::integer BETWEEN 1 AND 3650
                )
            )
        WHEN 'indefinite' THEN
            NOT validity_policy ?| ARRAY['fixed_days', 'grace_days', 'critical_grace_days']
        ELSE false
    END
)
"""


class DataSource(Base):
    __tablename__ = "data_sources"
    __table_args__ = (
        CheckConstraint(
            "credibility BETWEEN 0 AND 100", name="ck_data_sources_credibility"
        ),
        CheckConstraint(
            DATA_SOURCE_VALIDITY_POLICY_CHECK,
            name="ck_data_sources_validity_policy",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    credibility: Mapped[int] = mapped_column(SmallInteger)
    schedule: Mapped[str | None] = mapped_column(Text)
    endpoint_url: Mapped[str | None] = mapped_column(Text)
    auth_type: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    login_config: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    credential_ref: Mapped[str | None] = mapped_column(Text)
    api_key_hash: Mapped[str | None] = mapped_column(Text)
    api_key_last4: Mapped[str | None] = mapped_column(Text)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    adapter_config: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    adapter_status: Mapped[str] = mapped_column(Text, server_default=text("'unconfigured'"))
    adapter_version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    adapter_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # 信源级信号有效期（天）：NULL=永久有效；正整数=信号自发生起 N 天内有效，
    # 过期后仅留库，不再计入有效记录、风险提醒按该时长失效。
    signal_validity_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # none_as_null：显式 None 必须落为 SQL NULL；JSON null 会绕过
    # ck_data_sources_validity_policy 的 IS NULL 分支。
    validity_policy: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    runs: Mapped[list["CollectionRun"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )
    signals: Mapped[list["RawSignal"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )
    audit_logs: Mapped[list["DataSourceAuditLog"]] = relationship(
        back_populates="source", passive_deletes=True
    )

    @property
    def api_key_configured(self) -> bool:
        return bool(self.api_key_hash)

    @property
    def api_key_hint(self) -> str | None:
        return f"••••{self.api_key_last4}" if self.api_key_last4 else None


class SourceHostAccess(Base):
    """跨 Web 与 Scheduler 共享的外部域名访问状态。"""

    __tablename__ = "source_host_access"

    hostname: Mapped[str] = mapped_column(Text, primary_key=True)
    next_request_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_id: Mapped[str | None] = mapped_column(Text)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_http_status: Mapped[int | None] = mapped_column(Integer)
    last_error_kind: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DataSourceAuditLog(Base):
    __tablename__ = "data_source_audit_logs"
    __table_args__ = (Index("ix_data_source_audit_logs_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(Text)
    actor_role: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[dict[str, object]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    source: Mapped[DataSource | None] = relationship(back_populates="audit_logs")


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_collection_runs_status",
        ),
        CheckConstraint(
            "snapshot_quality IN ('complete', 'partial', 'empty', 'failed')",
            name="ck_collection_runs_snapshot_quality",
        ),
        CheckConstraint(
            "member_count >= 0 AND new_member_count >= 0 AND revoked_member_count >= 0",
            name="ck_collection_runs_member_counts",
        ),
        CheckConstraint(
            "quarantine_round >= 0", name="ck_collection_runs_quarantine_round"
        ),
        Index("ix_collection_runs_source_started", "source_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)
    fetched_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    duplicate_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    # 完整快照成员状态机跟踪字段
    snapshot_complete: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false")
    )
    snapshot_hash: Mapped[str | None] = mapped_column(Text)
    snapshot_quality: Mapped[str] = mapped_column(
        Text, server_default=text("'partial'")
    )
    member_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    new_member_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    revoked_member_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    quarantine_round: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    quarantine_baseline_hash: Mapped[str | None] = mapped_column(Text)
    quarantine_missing_hash: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict[str, object] | None] = mapped_column(JSONB)

    source: Mapped[DataSource] = relationship(back_populates="runs")


class CollectionJob(Base):
    """手动触发的一次采集任务（单源或全量）。

    请求只负责入队并立即返回 job id，实际采集在 API 进程的后台线程执行，
    因此浏览器切页/断开连接不会中断采集。页面通过 GET 轮询本表状态。
    ``status=queued/running`` 视为活动任务：单源按 source_id、全量按 kind
    各只允许一个，避免重复触发抢占域名租约。
    """

    __tablename__ = "collection_jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('single', 'all')", name="ck_collection_jobs_kind"),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'deferred', 'partial')",
            name="ck_collection_jobs_status",
        ),
        CheckConstraint(
            "total >= 0 AND completed >= 0 AND succeeded >= 0 AND failed >= 0 "
            "AND skipped >= 0 AND deferred >= 0",
            name="ck_collection_jobs_counts",
        ),
        Index("ix_collection_jobs_created", "created_at"),
        Index("ix_collection_jobs_status_source", "status", "source_id"),
        Index(
            "uq_collection_jobs_active_single",
            "source_id",
            unique=True,
            postgresql_where=text(
                "kind = 'single' AND status IN ('queued', 'running') "
                "AND source_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_collection_jobs_active_all",
            "kind",
            unique=True,
            postgresql_where=text(
                "kind = 'all' AND status IN ('queued', 'running')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    # 单源任务指向该来源；全量任务为 NULL，由 source_ids 记录本次覆盖范围。
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE")
    )
    source_ids: Mapped[list[int]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    total: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    completed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    succeeded: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    failed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    skipped: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    deferred: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # 终态结果：单源为计数字典，全量为 RunAllSourcesResult 的结构化副本。
    result: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceMemberState(Base):
    """名单成员状态：以 source_id + member_key 唯一跟踪成员生命周期。"""

    __tablename__ = "source_member_states"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "member_key", name="uq_source_member_states_source_key"
        ),
        CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_source_member_states_status",
        ),
        CheckConstraint(
            "consecutive_missing >= 0",
            name="ck_source_member_states_consecutive_missing",
        ),
        CheckConstraint(
            "quarantine_round >= 0", name="ck_source_member_states_quarantine_round"
        ),
        CheckConstraint(
            "btrim(member_key) <> ''", name="ck_source_member_states_member_key"
        ),
        Index(
            "ix_source_member_states_source_status", "source_id", "status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE")
    )
    member_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consecutive_missing: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    baseline_snapshot_hash: Mapped[str] = mapped_column(Text)
    quarantine_round: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RawSignal(Base):
    __tablename__ = "raw_signals"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "fingerprint", name="uq_raw_signals_source_fingerprint"
        ),
        # 去重身份：只由稳定字段子集决定（见 app.signals.identity），与 fingerprint
        # 并存。fingerprint 保留整模型口径，供 supersession 胜负判定与天眼查报告
        # 写入路径按唯一键取回行使用；采集去重以 dedup_key 为准。
        UniqueConstraint(
            "source_id", "dedup_key", name="uq_raw_signals_source_dedup_key"
        ),
        Index("ix_raw_signals_source_published", "source_id", "published_at"),
        CheckConstraint(
            "validity_profile IS NULL OR validity_profile IN "
            "('weather_alert','geological_hazard','public_health_restriction',"
            "'industrial_accident','regional_resource_constraint','transport_disruption',"
            "'public_security','armed_conflict','political_instability','sanctions',"
            "'export_control','trade_tariff','policy_draft','regulatory_change',"
            "'compliance_violation','judicial_case','adverse_registry','corporate_distress',"
            "'bankruptcy_proceeding','cyber_incident','market_price_point',"
            "'raw_material_shortage','monthly_macro_indicator','industry_capacity_shift',"
            "'reputation_event','supplier_performance_incident','other')",
            name="ck_raw_signals_validity_profile",
        ),
        # irrelevant 为确定性预筛的显式终态（不计有效、不再进入分析队列），与
        # pending_classification / legacy 同属「无需策略快照与截止时间」豁免集。
        # 生命周期未定的信号（待分类、已确定性过滤）写 NULL，因此三条约束都显式
        # 放行 NULL；pending_classification / irrelevant 两个旧取值保留以兼容历史
        # 数据与回滚，业务代码不再写入。约束文本必须与
        # alembic/versions/0066_signal_processing_state.py 一致；
        # 测试 test_signal_irrelevant_migration.py 做等价性断言。
        CheckConstraint(
            "validity_state IS NULL OR validity_state IN "
            "('pending_classification','active','expired','superseded',"
            "'revoked','conflicted','irrelevant','legacy')",
            name="ck_raw_signals_validity_state",
        ),
        # 处理进度与过滤结论（与 validity_state 的生命周期正交）：待分类 / 已分析 /
        # 确定性过滤 / 行情未触发 / 分类失败。
        CheckConstraint(
            "processing_state IN ('pending_classification','analyzed','filtered',"
            "'no_trigger','classification_failed')",
            name="ck_raw_signals_processing_state",
        ),
        CheckConstraint(
            "validity_mode IS NULL OR validity_mode IN ('fixed_days','until_superseded',"
            "'until_revoked','event_end_plus_grace','indefinite')",
            name="ck_raw_signals_validity_mode",
        ),
        CheckConstraint(
            "lifecycle_action IN ('assert','confirm','revoke','supersede')",
            name="ck_raw_signals_lifecycle_action",
        ),
        CheckConstraint(
            "validity_state IS NULL OR "
            "validity_state IN ('pending_classification','irrelevant','legacy') OR "
            "(validity_profile IS NOT NULL AND validity_mode IS NOT NULL "
            "AND valid_from IS NOT NULL AND validity_policy_version IS NOT NULL)",
            name="ck_raw_signals_policy_snapshot",
        ),
        CheckConstraint(
            "validity_state IS NULL OR "
            "validity_state IN ('pending_classification','irrelevant','legacy') OR "
            "(validity_mode IN ('fixed_days','until_superseded','event_end_plus_grace') "
            "AND valid_until IS NOT NULL) OR validity_mode IN ('until_revoked','indefinite')",
            name="ck_raw_signals_deadline_mode",
        ),
        CheckConstraint(
            "validity_mode <> 'until_superseded' OR "
            "(validity_key IS NOT NULL AND btrim(validity_key) <> '')",
            name="ck_raw_signals_supersession_key",
        ),
        CheckConstraint(
            "(valid_until IS NULL OR (valid_from IS NOT NULL AND valid_until >= valid_from)) "
            "AND (review_due_at IS NULL OR "
            "(valid_from IS NOT NULL AND review_due_at >= valid_from))",
            name="ck_raw_signals_validity_times",
        ),
        CheckConstraint(VALIDITY_REASON_SHAPE, name="ck_raw_signals_validity_reason"),
        CheckConstraint(
            f"validity_state <> 'legacy' OR validity_reason = {LEGACY_VALIDITY_REASON}",
            name="ck_raw_signals_legacy_reason",
        ),
        Index(
            "ix_raw_signals_validity_queue",
            "validity_state",
            "valid_until",
            "collected_at",
        ),
        Index(
            "uq_raw_signals_active_supersession_key",
            "source_id",
            "validity_key",
            unique=True,
            postgresql_where=text(
                "validity_state = 'active' AND validity_mode = 'until_superseded'"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE")
    )
    external_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    fingerprint: Mapped[str] = mapped_column(Text)
    # 稳定去重身份：迁移 0060 回填历史并加 NOT NULL + 唯一约束；所有入库路径
    # 必须显式提供（见 app.signals.identity.compute_dedup_key）。
    dedup_key: Mapped[str] = mapped_column(Text)
    raw_data: Mapped[dict[str, object]] = mapped_column(JSONB)
    # AI 分析产出的中文自然语言摘要（``SignalAnalysisResult.summary_zh`` 回写）。
    # 采集记录列表/详情优先展示它；旧信号或分析失败为 NULL，读取侧回退
    # raw_data/content 的确定性派生摘要。
    ai_summary: Mapped[str | None] = mapped_column(Text)
    validity_profile: Mapped[str | None] = mapped_column(Text)
    # 只表达生命周期；未定（待分类/确定性过滤）时为 NULL。列上不设默认值：给默认值
    # 会让「未定」在直插路径上被静默改写成某个生命周期取值。
    validity_state: Mapped[str | None] = mapped_column(Text)
    # 处理进度与过滤结论，与生命周期正交；见 app.signals.validity.ProcessingState。
    processing_state: Mapped[str] = mapped_column(
        Text, server_default=text("'pending_classification'")
    )
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validity_mode: Mapped[str | None] = mapped_column(Text)
    validity_key: Mapped[str | None] = mapped_column(Text)
    lifecycle_action: Mapped[str] = mapped_column(Text, server_default=text("'assert'"))
    validity_policy_version: Mapped[str | None] = mapped_column(Text)
    validity_reason: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text(PENDING_VALIDITY_REASON)
    )
    # 消费优先级（0-100，越高越先分析）。采集入库时按来源层级/供应商命中/关键词/
    # 时效计算；等待过久的低优先级信号由老化任务逐步提权，避免被饿死。
    priority: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("50")
    )

    source: Mapped[DataSource] = relationship(back_populates="signals")


@event.listens_for(RawSignal, "before_insert", propagate=False)
def _fill_legacy_dedup_key(
    _mapper: Mapper[RawSignal], _connection: object, target: RawSignal
) -> None:
    """未显式给 dedup_key 的直接 ORM 构造回落到旧 fingerprint 口径。

    ``fingerprint`` 本来就受 ``uq_raw_signals_source_fingerprint`` 唯一约束保护，
    因此回落值同样在信源内唯一，不会制造重复；这样历史脚本与测试夹具保持原有
    去重语义，正式采集/导入/天眼查写入路径则一律显式传稳定 dedup_key。
    """
    if getattr(target, "dedup_key", None) is None:
        target.dedup_key = target.fingerprint
