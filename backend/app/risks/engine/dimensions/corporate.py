"""F 供应商主体维度。

承接现有最强匹配逻辑：供应商经营、司法、合规与安全生产风险，
以主体（注册号/法人全称/别名）精确匹配为核心。默认不声明任何增量，
完全沿用全局默认评分（含 sanctions_entity_hit 强制规则、弱关联 P2 上限、
90 天失效），保证既有测试与数据兼容。
"""

from app.risks.engine.config import (
    DEFAULT_COLUMNS,
    DimensionConfig,
    DimensionDataSource,
    ImpactMechanism,
)

DIMENSION = DimensionConfig(
    key="corporate",
    label="供应商主体",
    description="供应商经营、司法、合规与安全生产风险，主体精确匹配为核心。",
    event_types=("corporate", "judicial", "compliance", "other"),
    content_items=(
        "经营与财务异常",
        "司法案件与失信",
        "监管与合规违规",
        "安全生产",
        "主体信息变更",
    ),
    data_sources=(
        DimensionDataSource("tianyancha", "天眼查企业核查", "external_tool"),
    ),
    match_columns=DEFAULT_COLUMNS,
    impact_policy=(
        ImpactMechanism("履约能力", "critical", "失信 / 被执行（在执）"),
        ImpactMechanism("履约能力", "critical", "停业 / 吊销 / 破产 / 清算"),
        ImpactMechanism("法律争议", "high", "开庭 / 法院公告 / 司法案件"),
        ImpactMechanism("经营异常", "high", "经营异常名录"),
        ImpactMechanism("治理变动", "medium", "法人 / 实控人 / 股东变更"),
        ImpactMechanism("监管处罚", "medium", "行政处罚 / 合规违规"),
        ImpactMechanism("准入限制", "critical", "供应商主体被制裁"),
        ImpactMechanism("准入限制", "high", "出口管制 / 实体清单"),
        ImpactMechanism("综合风险", "critical", "风险总览 = 高风险"),
        ImpactMechanism("综合风险", "medium", "风险总览 = 警示 / 中风险"),
        ImpactMechanism("一般变更", "low", "其他变更记录"),
        ImpactMechanism("未知机制", "medium", "未能识别的风险维度"),
    ),
)
