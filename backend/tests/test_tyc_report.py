"""Todo 6 测试：天眼查多维度风险报告模型与构造器（纯函数，不访问网络/数据库写入）。

fixture 摘自 `tyc_raw_result.md`（宁波鸿腾精密制造股份有限公司实测样例），
超长表格行做受控截断；生成时间固定，保证断言确定、可重复。
"""

import json
import re
import tempfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.agent.tyc_report import (
    DimensionFinding,
    DimensionStatus,
    RiskLevel,
    TycRiskReport,
    build_risk_report,
    render_key_summary,
)

SUPPLIER_CODE = "SUP-0001"
GENERATED_AT = datetime(2026, 9, 29, 4, 30, tzinfo=UTC)  # 北京时间 2026-09-29 12:30
ISO_WEEK_KEY = "tyc:SUP-0001:2026-W40"

# Todo 1 final_dimension_set（严格按序）
FINAL_DIMENSION_KEYS = (
    "get_risk_overview",
    "get_judicial_case",
    "get_default_event_info",
    "get_hearing_notice",
    "get_court_notice",
    "get_administrative_license",
    "get_random_check",
    "get_spot_check_info",
    "get_credit_evaluation",
    "get_shell_company_check",
    "get_change_records",
    "get_actual_controller",
)

RAW_RISK_OVERVIEW = "\n".join(
    [
        "# 风险总览：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_risk_overview`",
        "",
        "> 摘要：已返回风险总览摘要；摘要行数、上游计数与企业简介数字可能属于不同口径。",
        "",
        "> 数据状态：ok；摘要及诊断行数：15；风险事件总数：未确认。",
        "> 计数口径：total/displayRowCount 是本次返回的风险摘要及诊断行数，不是风险事件总数。",
        "",
        "### 上游计数来源",
        "",
        "| sourcePath | value |",
        "|---|---|",
        "| riskList[0].count | 2 |",
        "| riskList[0].list[0].total | 1 |",
        "| riskList[1].count | 4 |",
        "",
        "### 可用专项工具获取详情",
        "",
        "| 风险类型 | 风险等级 | 风险数量 | 详情获取方式 |",
        "|---|---|---|---|",
        "| 开庭公告 | 警示 | 1 | 调用 `get_hearing_notice` 查看详情 |",
        "| 法院公告 | 警示 | 1 | 调用 `get_court_notice` 查看详情 |",
        "| 历史开庭公告 | 警示 | 3 | 调用 `get_historical_hearing_notice` 查看详情 |",
        "",
        "### 需通过风险 ID 获取详情",
        "",
        "| 类型名称 | 风险type | 等级 | title | 风险ID |",
        "|---|---|---|---|---|",
        "| 历史欠税公告 | 79 | 警示 | 该公司曾因拖欠税款而被列入欠税公告名单 | 26742708714 |",
        "",
        "### 周边风险提示",
        "",
        "- 开庭公告 · 警示 · 3 条：投资的宁波市翼腾精密制造有限公司被起诉的开庭公告",
        "- 行政处罚 · 警示 · 1 条：投资的宁波市翼腾精密制造有限公司受到行政处罚",
        "",
    ]
)

# 用户实测报告（真实分组）：核心风险项之外还有「周边风险提示」与以风险类型为标题的
# 「关联主体与原始风险示例」分节。标题里的「示例」措辞不得进入摘要，同一类型下的
# 关联主体只保留一次。
RAW_RISK_OVERVIEW_REAL = "\n".join(
    [
        "# 风险总览：宁波市翼腾精密制造有限公司",
        "",
        "- tool: `get_risk_overview`",
        "",
        "> 摘要：已返回风险总览摘要；摘要行数、上游计数与企业简介数字可能属于不同口径。",
        "",
        "### 可用专项工具获取详情",
        "",
        "| 风险类型 | 风险等级 | 风险数量 | 详情获取方式 |",
        "|---|---|---|---|",
        "| 开庭公告 | 警示 | 1 | 调用 `get_hearing_notice` 查看详情 |",
        "| 法院公告 | 警示 | 1 | 调用 `get_court_notice` 查看详情 |",
        "| 历史开庭公告 | 警示 | 3 | 调用 `get_historical_hearing_notice` 查看详情 |",
        "",
        "### 周边风险提示",
        "",
        "- 开庭公告 · 警示 · 3 条：开庭公告；关联主体：宁波市翼腾精密制造有限公司",
        "",
        "### 开庭公告：关联主体与原始风险示例",
        "",
        "- 宁波市翼腾精密制造有限公司",
        "- 行政处罚 · 警示 · 1 条：行政处罚；关联主体：宁波市翼腾精密制造有限公司",
        "",
        "### 行政处罚：关联主体与原始风险示例",
        "",
        "- 宁波市翼腾精密制造有限公司",
        "",
        "### 预警提醒",
        "",
        "- 预警提醒",
        "",
        "### 投资人变更：关联主体与原始风险示例",
        "",
        "- 宁波展里投资合伙企业（有限合伙）",
        "- 宁波甬腾机电有限公司",
        "- 宁波艺昇电梯销售服务有限公司",
        "",
        "### 主要人员变更：关联主体与原始风险示例",
        "",
        "- 宁波艺昇电梯销售服务有限公司",
        "- 宁波甬腾机电有限公司",
        "",
        "### 注册资本变更：关联主体与原始风险示例",
        "",
        "- 宁波展里投资合伙企业（有限合伙）",
        "",
        "### 注册地址变更：关联主体与原始风险示例",
        "",
        "- 宁波甬腾机电有限公司",
        "- 宁波展里投资合伙企业（有限合伙）",
        "- 宁波市翼腾精密制造有限公司",
        "",
    ]
)

# 真实分组结构下的期望摘要：核心项保留「类型 等级 数量」，其余按风险类型聚合主体。
RAW_RISK_OVERVIEW_REAL_SUMMARY = (
    "可用专项工具获取详情：开庭公告 警示 1、法院公告 警示 1、历史开庭公告 警示 3；"
    "周边风险：开庭公告（宁波市翼腾精密制造有限公司）、"
    "行政处罚（宁波市翼腾精密制造有限公司）、"
    "投资人变更（宁波展里投资合伙企业（有限合伙）、宁波甬腾机电有限公司、"
    "宁波艺昇电梯销售服务有限公司）、"
    "主要人员变更（宁波艺昇电梯销售服务有限公司、宁波甬腾机电有限公司）、"
    "注册资本变更（宁波展里投资合伙企业（有限合伙））、"
    "注册地址变更（宁波甬腾机电有限公司、宁波展里投资合伙企业（有限合伙）、"
    "宁波市翼腾精密制造有限公司）"
)

# 核心风险项本身较多且名称较长：核心项合计超过通用 200 字上限，验证风险总览的
# 维度级上限（600）不会把靠后的核心项截断。
_OVERVIEW_TOOL_RISK_TYPES = (
    "历史行政处罚（含环保处罚与税务处罚记录）",
    "经营异常名录（含严重违法失信名单）",
    "股权冻结（含轮候冻结与续行冻结）",
    "司法拍卖（含变卖与以物抵债）",
    "限制高消费（含限制出境）",
)
_OVERVIEW_RISK_ID_TYPES = (
    "历史欠税公告（含滞纳金、罚款与强制执行）",
    "重大税收违法失信主体（含走逃失联企业）",
    "破产重整与破产清算（含预重整程序）",
    "终结本次执行程序案件（含恢复执行）",
    "土地抵押与在建工程抵押（含最高额抵押）",
)
RAW_RISK_OVERVIEW_WIDE = "\n".join(
    [
        "# 风险总览：测试企业有限公司",
        "",
        "### 可用专项工具获取详情",
        "",
        "| 风险类型 | 风险等级 | 风险数量 | 详情获取方式 |",
        "|---|---|---|---|",
        *(
            f"| {risk_type} | 警示 | 1 | 调用专项工具查看详情 |"
            for risk_type in _OVERVIEW_TOOL_RISK_TYPES
        ),
        "",
        "### 需通过风险 ID 获取详情",
        "",
        "| 类型名称 | 风险type | 等级 | title | 风险ID |",
        "|---|---|---|---|---|",
        *(
            f"| {risk_type} | 79 | 警示 | 风险说明 | 26742708714 |"
            for risk_type in _OVERVIEW_RISK_ID_TYPES
        ),
        "",
    ]
)

RAW_JUDICIAL_CASE = "\n".join(
    [
        "# 风险合规：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_judicial_case`",
        "",
        "### 明细（4 条）",
        "",
        "| # | 案号 | 案件身份 | 案件标题 | 案由 | 案件类型 | 审理程序 | 审理时间 | UUID |",
        "|---|---|---|---|---|---|---|---|---|",
        "| 1 | （2025）苏0583民初35299号 | 被告 | "
        "苏州艾米尼奥驱动技术有限公司与宁波鸿腾精密制造股份有限公司相关买卖合同纠纷 | "
        "买卖合同纠纷 | 民事案件 | 民事一审 | 2025-12-10 | "
        "c5b0d48e7beb410186fbc8ae311cac94 |",
        "| 2 | 浙甬海曙劳人仲案（2019）668号 | 被告 | "
        "沈某与宁波鸿腾精密制造股份有限公司相关案件 | - | - | - | 2019-09-18 | "
        "42e918e128c442dc8dfd11dd0004caa0 |",
        "| 3 | （2011）浙甬民一终字第00658号 | 被告 | "
        "魏某某与宁波市鸿腾机电有限公司相关劳动合同纠纷 | 劳动合同纠纷 | - | - | "
        "2011-08-18 | eed15757767f4f1fa10e46d3c346dc0a |",
        "| 4 | （2011）浙甬民一终字第00210号 | 原告 | "
        "王某与宁波市鸿腾机电有限公司相关劳动争议 | 劳动争议 | - | - | "
        "2011-03-23 | 9c77e05cac3a4885bd1ff13ad4f121c0 |",
        "",
        "### 上游标识明细",
        "",
        "| 来源路径（原键） | 所属记录 | 原值（JSON） |",
        "|---|---|---|",
        '| items[0].uuid |  | "c5b0d48e7beb410186fbc8ae311cac94" |',
        '| items[1].uuid |  | "42e918e128c442dc8dfd11dd0004caa0" |',
        "",
    ]
)

RAW_HEARING_NOTICE = "\n".join(
    [
        "# 开庭公告：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_hearing_notice`",
        "",
        "> 摘要：该查询实体共有1条开庭公告。",
        "",
        "### 明细（1 条）",
        "",
        "| # | 案号 | 法院 | 法庭 | 案由 | 被告 | ID | 当事人 | 原告 | 开始日期 |",
        "|---|---|---|---|---|---|---|---|---|---|",
        "| 1 | （2025）苏0583民初35299号 | 昆山市人民法院 | 千灯法庭 | 买卖合同纠纷 | "
        "名称=宁波鸿腾精密制造股份有限公司；ID=3274244162 | 170677451 | "
        "苏州艾米尼奥驱动技术有限公司,宁波鸿腾精密制造股份有限公司 | "
        "名称=苏州艾米尼奥驱动技术有限公司；ID=3308464673 | 2025-12-10 |",
        "",
        "### 上游标识明细",
        "",
        "| 来源路径（原键） | 所属记录 | 原值（JSON） |",
        "|---|---|---|",
        "| items[0].defendant[0].id | 宁波鸿腾精密制造股份有限公司 | 3274244162 |",
        '| items[0].id |  | "170677451" |',
        '| items[0].plaintiff[0].id | 苏州艾米尼奥驱动技术有限公司 | 3308464673 |',
        "",
    ]
)

RAW_COURT_NOTICE = "\n".join(
    [
        "# 法院公告：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_court_notice`",
        "",
        "> 摘要：该查询实体共有1条法院公告。",
        "",
        "### 明细（1 条）",
        "",
        "| # | 案号 | 法院 | 发布日期 | 内容 | 公告ID | 案由 | ID |",
        "|---|---|---|---|---|---|---|---|",
        "| 1 | （2025）苏0583民初35299号 | 昆山市人民法院 | 2025-10-23 | "
        "送达公告 | 5102160983001453 | 买卖合同 | 528189868 |",
        "",
        "### 上游标识明细",
        "",
        "| 来源路径（原键） | 所属记录 | 原值（JSON） |",
        "|---|---|---|",
        "| items[0].announce_id |  | 5102160983001453 |",
        '| items[0].companyList[0].id | 宁波鸿腾精密制造股份有限公司 | "3274244162" |',
        "| items[0].id |  | 528189868 |",
        "",
    ]
)

RAW_ADMINISTRATIVE_LICENSE = "\n".join(
    [
        "# 行政许可：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_administrative_license`",
        "",
        "> 摘要：该查询实体共有19条行政许可记录。",
        "",
        "### 行政许可-其他来源",
        "",
        "> 空结果：未发现行政许可-其他来源记录",
        "",
        "### 行政许可-工商局",
        "",
        "| # | 部门 | 决定日期 | 许可名称 | 许可证编号 |",
        "|---|---|---|---|---|",
        "| 1 | 海曙区税务局 | 2021-10-27 | 对纳税人延期缴纳税款的核准 | 330203211027884000758 |",
        "| 2 | 浙江省宁波市人力资源和社会保障局 | 2020-03-20 | 综合计算工时工作制审批 | 无 |",
        "",
    ]
)

RAW_RANDOM_CHECK = "\n".join(
    [
        "# 双随机抽查：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_random_check`",
        "",
        "> 摘要：该查询实体共有3条双随机抽查记录。",
        "",
        "### 明细（3 条）",
        "",
        "| # | checkPlanNum | checkPlanName |",
        "|---|---|---|",
        "| 1 | 甬海市监抽查〔2023〕7号 | 2023年海曙区强制性产品认证获证企业检查 |",
        "| 2 | 甬海市监抽查〔2020〕20号 | 特种设备双随机检查 |",
        "| 3 | 甬海市监抽查〔2021〕54号 | 特种设备使用单位日常监督检查计划 |",
        "",
        "### 上游标识明细",
        "",
        "| 来源路径（原键） | 所属记录 | 原值（JSON） |",
        "|---|---|---|",
        '| _list.items[0].taskList[0].businessId |  | "4ec4ev9c7aeab8bd28009515bldfebc8" |',
        '| _list.items[1].taskList[0].businessId |  | "4o7mzcze16d6df3c98db6111ble2z588" |',
        "",
    ]
)

RAW_SPOT_CHECK = "\n".join(
    [
        "# 抽查检查：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_spot_check_info`",
        "",
        "> 摘要：该查询实体共有1条抽查检查记录。",
        "",
        "### 明细（1 条）",
        "",
        "| # | checkResult | inspectionOrg | productName | sourceType |",
        "|---|---|---|---|---|",
        "| 1 | 合格 | 广东产品质量监督检验研究院 | 固定式通用灯具 | 产品质量监督 |",
        "",
    ]
)

RAW_CREDIT_EVALUATION = "\n".join(
    [
        "# 经营与公示：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_credit_evaluation`",
        "",
        "### 税务评级",
        "",
        "#### 概览字段",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 总数 | 6 |",
        "| 状态 | ok |",
        "",
        "#### 明细（6 条）",
        "",
        "| # | 名称 | 年份 | creditLevel | taxType |",
        "|---|---|---|---|---|",
        "| 1 | 宁波鸿腾精密制造股份有限公司 | 2021 | A | 国税 |",
        "| 2 | 宁波鸿腾精密制造股份有限公司 | 2020 | A | 国税 |",
        "",
        "### 企业信用评级",
        "",
        "> 空结果：未发现企业信用评级记录",
        "",
    ]
)

RAW_SHELL_CHECK = "\n".join(
    [
        "# 风险合规：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_shell_company_check`",
        "",
        "### 概览字段",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 统一社会信用代码 | 913302127995394959 |",
        "| hasShellTags | 0 |",
        "| shellTagsCount | 0 |",
        "",
    ]
)

RAW_CHANGE_RECORDS = "\n".join(
    [
        "# 变更记录：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_change_records`",
        "",
        "> 摘要：该查询实体共有21条变更记录。本次展示20条。",
        "",
        "### 变更记录（20 条）",
        "",
        "| # | 变更事项 | 变更日期 |",
        "|---|---|---|",
        "| 1 | 章程备案 | 2026-01-09 |",
        "| 2 | 名称变更（字号名称、集团名称等） | 2018-10-16 |",
        "| 3 | 地址变更（住所地址、经营场所、驻在地址等变更） | 2017-12-25 |",
        "",
    ]
)

RAW_ACTUAL_CONTROLLER = "\n".join(
    [
        "# 实际控制人：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_actual_controller`",
        "",
        "> 摘要：该查询实体共有1条实际控制人记录。",
        "",
        "### 实际控制人（1 条）",
        "",
        "| # | 实际控制人 | 比例 | 图谱ID |",
        "|---|---|---|---|",
        "| 1 | 应益军 | 0.559136 | 23460341 |",
        "",
    ]
)

# 非风险维度/非候选工具：即使调用方误传，也不得进入报告（数据最小化）。
DECOY_DIMENSIONS: dict[str, object] = {
    "get_recruitment_info": {
        "status": "success",
        "raw": (
            "# 招聘信息：宁波鸿腾精密制造股份有限公司\n\n"
            "| # | 标题 |\n|---|---|\n| 1 | 仓库主管 |"
        ),
        "message": None,
    },
    "get_competitors": {
        "status": "success",
        "raw": (
            "# 竞品信息：宁波鸿腾精密制造股份有限公司\n\n"
            "| # | 企业名称 |\n|---|---|\n| 1 | 某竞品公司 |"
        ),
        "message": None,
    },
    "search_patents": {
        "status": "success",
        "raw": "# 专利：宁波鸿腾精密制造股份有限公司\n\n> 摘要：共有124条专利记录。",
        "message": None,
    },
}


def _entry(status: str, raw: str | None, message: str | None = None) -> dict[str, object]:
    return {"status": status, "raw": raw, "message": message}


def _fixture_results() -> dict[str, object]:
    """受控 results：维度故意打乱插入顺序，验证输出仍按 Todo 1 固定顺序。"""
    dimensions: dict[str, object] = {
        **DECOY_DIMENSIONS,
        "get_court_notice": _entry("success", RAW_COURT_NOTICE),
        "get_shell_company_check": _entry("success", RAW_SHELL_CHECK),
        "get_risk_overview": _entry("success", RAW_RISK_OVERVIEW),
        "get_actual_controller": _entry("success", RAW_ACTUAL_CONTROLLER),
        "get_hearing_notice": _entry("success", RAW_HEARING_NOTICE),
        "get_default_event_info": _entry("empty", None, "未发现该维度记录"),
        "get_change_records": _entry("success", RAW_CHANGE_RECORDS),
        "get_administrative_license": _entry("success", RAW_ADMINISTRATIVE_LICENSE),
        "get_judicial_case": _entry("success", RAW_JUDICIAL_CASE),
        "get_spot_check_info": _entry("success", RAW_SPOT_CHECK),
        "get_credit_evaluation": _entry("success", RAW_CREDIT_EVALUATION),
        "get_random_check": _entry("success", RAW_RANDOM_CHECK),
    }
    return {
        "status": "success",
        "company_name": "宁波鸿腾精密制造股份有限公司",
        "credit_code": "913302127995394959",
        "reg_status": "存续",
        "dimensions": dimensions,
    }


def _minimal_results(dimensions: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "status": "success",
        "company_name": "测试企业有限公司",
        "credit_code": None,
        "reg_status": None,
        "dimensions": {} if dimensions is None else dimensions,
    }


def _build(
    results: dict[str, object] | None = None,
    *,
    supplier_code: str = SUPPLIER_CODE,
    generated_at: datetime | None = GENERATED_AT,
) -> TycRiskReport:
    return build_risk_report(
        _fixture_results() if results is None else results,
        supplier_code=supplier_code,
        generated_at=generated_at,
    )


def _findings_by_key(report: TycRiskReport) -> dict[str, DimensionFinding]:
    return {finding.key: finding for finding in report.dimensions}


def test_report_covers_final_dimension_set_in_canonical_order() -> None:
    report = _build()

    assert [finding.key for finding in report.dimensions] == list(FINAL_DIMENSION_KEYS)
    assert report.report_kind == "supplier_profile"
    assert report.company_name == "宁波鸿腾精密制造股份有限公司"
    assert report.credit_code == "913302127995394959"
    assert report.reg_status == "存续"


def test_dimension_hits_identify_risk_dimensions_only() -> None:
    report = _build()
    findings = _findings_by_key(report)

    hit_keys = [finding.key for finding in report.dimensions if finding.hit]
    assert hit_keys == [
        "get_risk_overview",
        "get_judicial_case",
        "get_hearing_notice",
        "get_court_notice",
        "get_change_records",
    ]
    assert findings["get_default_event_info"].status is DimensionStatus.EMPTY
    assert findings["get_default_event_info"].hit is False
    assert findings["get_shell_company_check"].hit is False
    assert findings["get_administrative_license"].hit is False
    assert findings["get_administrative_license"].status is DimensionStatus.SUCCESS
    # 历史变更记录是风险相关维度：有记录即命中，并给出具体变更事实而非条数。
    assert findings["get_change_records"].hit is True
    assert "章程备案（2026-01-09）" in findings["get_change_records"].summary
    assert "共有21条变更记录" not in findings["get_change_records"].summary
    for key in (
        "get_random_check",
        "get_spot_check_info",
        "get_credit_evaluation",
        "get_actual_controller",
    ):
        assert findings[key].status is DimensionStatus.SUCCESS
        assert findings[key].hit is False


def test_risk_level_extracted_from_overview_only() -> None:
    findings = _findings_by_key(_build())

    assert findings["get_risk_overview"].risk_level is RiskLevel.ALERT
    assert findings["get_hearing_notice"].risk_level is None
    assert findings["get_court_notice"].risk_level is None
    assert findings["get_administrative_license"].risk_level is None


def test_key_summary_contains_required_risk_hits() -> None:
    summary = render_key_summary(_build())

    for word in (
        "重点命中",
        "历史欠税公告",
        "开庭公告",
        "法院公告",
        "历史变更记录",
        "章程备案（2026-01-09）",
    ):
        assert word in summary
    for word in ("招聘", "竞品", "专利"):
        assert word not in summary


def test_key_summary_puts_change_records_before_concrete_risk_dimensions() -> None:
    """变更记录是主体身份底账，固定排在司法解析/开庭公告等具体风险维度之前。"""
    summary = render_key_summary(_build())

    change_at = summary.index("历史变更记录")
    for word in ("司法解析", "开庭公告", "法院公告", "风险总览"):
        assert change_at < summary.index(word)


def test_change_records_summary_uses_facts_not_abstract_count() -> None:
    """变更记录摘要取具体变更事实，不取「共有 N 条变更记录」这类条数 abstract。"""
    findings = _findings_by_key(_build())
    summary = findings["get_change_records"].summary

    assert "共有21条变更记录" not in summary
    assert "本次展示20条" not in summary
    for fact in (
        "章程备案（2026-01-09）",
        "名称变更（字号名称、集团名称等）（2018-10-16）",
        "地址变更（住所地址、经营场所、驻在地址等变更）（2017-12-25）",
    ):
        assert fact in summary
    assert len(summary) <= 200


# 用户截图中的 5 列返回格式：序号 + 变更日期 + 变更项目 + 变更前 + 变更后。
RAW_CHANGE_RECORDS_BEFORE_AFTER = "\n".join(
    [
        "# 变更记录：宁波鸿腾精密制造股份有限公司",
        "",
        "- tool: `get_change_records`",
        "",
        "> 摘要：该查询实体共有21条变更记录。本次展示20条。",
        "",
        "### 变更记录（20 条）",
        "",
        "| 序号 | 变更日期 | 变更项目 | 变更前 | 变更后 |",
        "|---|---|---|---|---|",
        "| 1 | 2026-07-14 | 负责人变更 | 张弛 | 姜云富 |",
        "| 2 | 2026-03-02 | 注册资本变更 | 500万元 | 1000万元 |",
        "| 3 | 2026-01-09 | 章程备案 | - | - |",
        "",
    ]
)


def _build_change_records(raw: str) -> DimensionFinding:
    report = _build(_minimal_results({"get_change_records": _entry("success", raw)}))
    return report.dimensions[0]


def test_change_records_parse_before_after_format_with_dates() -> None:
    """5 列格式：按列名包含关系识别，不依赖固定列序，组合出「前值 → 后值（日期）」。"""
    finding = _build_change_records(RAW_CHANGE_RECORDS_BEFORE_AFTER)

    assert finding.hit is True
    assert finding.name == "历史变更记录"
    assert finding.summary == (
        "负责人变更：张弛 → 姜云富（2026-07-14）；"
        "注册资本变更：500万元 → 1000万元（2026-03-02）；"
        "章程备案（2026-01-09）"
    )
    # 具体事实同样进证据引用，便于前端报告弹窗引用。
    assert "负责人变更：张弛 → 姜云富（2026-07-14）" in finding.evidence_refs


def test_change_records_three_column_format_stays_compatible() -> None:
    """3 列格式（``# | 变更事项 | 变更日期``）无前/后值，退化为「项目（日期）」。"""
    finding = _build_change_records(RAW_CHANGE_RECORDS)

    assert finding.hit is True
    assert finding.summary == (
        "章程备案（2026-01-09）；"
        "名称变更（字号名称、集团名称等）（2018-10-16）；"
        "地址变更（住所地址、经营场所、驻在地址等变更）（2017-12-25）"
    )


def test_change_records_keep_parenthetical_project_note_intact() -> None:
    """项目列里的括号说明文字原样保留，不在括号处误截断。"""
    project = "负责人变更（法定代表人、负责人、首席代表、合伙事务执行人等变更）"
    raw = "\n".join(
        [
            "# 变更记录：宁波鸿腾精密制造股份有限公司",
            "",
            "| 序号 | 变更日期 | 变更项目 | 变更前 | 变更后 |",
            "|---|---|---|---|---|",
            f"| 1 | 2026-07-14 | {project} | 张弛 | 姜云富 |",
            "",
        ]
    )

    finding = _build_change_records(raw)

    assert f"{project}：张弛 → 姜云富（2026-07-14）" in finding.summary


def test_change_records_without_date_column_omits_date_fragment() -> None:
    """没有日期列时省略日期片段，不臆造时间。"""
    raw = "\n".join(
        [
            "# 变更记录：宁波鸿腾精密制造股份有限公司",
            "",
            "| 变更项目 | 变更前 | 变更后 |",
            "|---|---|---|",
            "| 股东变更 | 张弛 | 姜云富 |",
            "",
        ]
    )

    finding = _build_change_records(raw)

    assert finding.summary == "股东变更：张弛 → 姜云富"


# 当前上游返回的分节形态：每条记录一个标题，变更前后值放在 ```text 代码块里。
RAW_CHANGE_RECORDS_SECTIONS = "\n".join(
    [
        "# 变更记录：江苏热联臻融供应链管理有限公司",
        "",
        "- tool: `get_change_records`",
        "",
        "> 时间口径：变更时间（changeTime）为本条记录变更时间，不能解释为任职起始日期。",
        "> 摘要：该查询实体共有2条变更记录。",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 总数 | 2 |",
        "",
        "### 变更记录（2 条）",
        "",
        "#### 第 1 条 · 2026-07-14 · "
        "负责人变更（法定代表人、负责人、首席代表、合伙事务执行人等变更）",
        "",
        "##### 变更前人员",
        "",
        "```text",
        "张弛",
        "```",
        "",
        "##### 变更后人员",
        "",
        "```text",
        "姜云富",
        "```",
        "",
        "##### 变更前原文",
        "",
        "```text",
        "张弛",
        "```",
        "",
        "##### 变更后原文",
        "",
        "```text",
        "姜云富",
        "```",
        "",
        "#### 第 2 条 · 2024-11-04 · 投资人变更（包括出资额、出资方式、出资日期、投资人名称等）",
        "",
        "##### 变更前原文",
        "",
        "```text",
        "上海臻融实业有限公司 杭州热联集团股份有限公司",
        "```",
        "",
        "##### 变更后原文",
        "",
        "```text",
        "杭州热联集团股份有限公司 上海实臻金属科技有限公司",
        "```",
        "",
    ]
)


def test_change_records_parse_section_format_with_before_after_blocks() -> None:
    """分节形态：最新记录在头部，负责人变更必须解析出「前 → 后」并带日期。"""
    finding = _build_change_records(RAW_CHANGE_RECORDS_SECTIONS)

    assert finding.hit is True
    assert finding.summary.startswith("2026-07-14 负责人变更：张弛 → 姜云富")
    assert "投资人变更" in finding.summary
    assert "新增 上海实臻金属科技有限公司" in finding.summary
    assert "退出 上海臻融实业有限公司" in finding.summary
    assert "2026-07-14 负责人变更：张弛 → 姜云富" in finding.evidence_refs


def test_change_records_roster_change_is_summarized_as_added_and_removed() -> None:
    """人员清单变化按集合差给出新增/退出，不把长名单截断成半句。"""
    raw = "\n".join(
        [
            "#### 第 1 条 · 2026-07-14 · 高级管理人员备案（董事、监事、经理等）",
            "",
            "##### 变更前原文",
            "",
            "```text",
            "李涛（董事） 黄震宇（董事） 王剑（经理） 张弛（董事长）",
            "```",
            "",
            "##### 变更后原文",
            "",
            "```text",
            "李涛（董事） 黄震宇（董事） 王剑（经理） 姜云富（董事长）",
            "```",
            "",
        ]
    )

    finding = _build_change_records(raw)

    assert "新增 姜云富（董事长）" in finding.summary
    assert "退出 张弛（董事长）" in finding.summary
    assert "李涛（董事） 黄震宇（董事）" not in finding.summary


# 上游真实分节形态（实测样例）：人员片段标 unsupported，原文代码块给出前/后值。
RAW_CHANGE_RECORDS_REAL = "\n".join(
    [
        "# 变更记录：江苏热联臻融供应链管理有限公司",
        "",
        "- tool: `get_change_records`",
        "",
        "> 摘要：该查询实体共有7条变更记录。",
        "",
        "### 概览字段",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 总数 | 7 |",
        "",
        "### 变更记录（7 条）",
        "",
        "#### 第 1 条 · 2026-07-14 · "
        "负责人变更（法定代表人、负责人、首席代表、合伙事务执行人等变更）",
        "",
        "记录创建日期：2026-07-17",
        "",
        "> 解析版本：1；原文完整性：unknown（未确认）。",
        "",
        "##### 变更前人员",
        "",
        "解析状态：unsupported",
        "",
        "未解析片段：",
        "",
        "```text",
        "张弛",
        "```",
        "",
        "##### 变更后人员",
        "",
        "解析状态：unsupported",
        "",
        "未解析片段：",
        "",
        "```text",
        "姜云富",
        "```",
        "",
        "##### 变更前原文",
        "",
        "```text",
        "张弛",
        "```",
        "",
        "##### 变更后原文",
        "",
        "```text",
        "姜云富",
        "```",
        "",
        "#### 第 2 条 · 2026-07-14 · 高级管理人员备案（董事、监事、经理等）",
        "",
        "记录创建日期：2026-07-17",
        "",
        "##### 变更前人员",
        "",
        "解析状态：unsupported",
        "",
        "未解析片段：",
        "",
        "```text",
        "李涛（董事） 黄震宇（董事） 王剑（经理） 张弛（董事长）",
        "```",
        "",
        "##### 变更后人员",
        "",
        "解析状态：unsupported",
        "",
        "未解析片段：",
        "",
        "```text",
        "李涛（董事） 黄震宇（董事） 王剑（经理） 姜云富*（董事，董事长）",
        "```",
        "",
        "##### 变更前原文",
        "",
        "```text",
        "李涛（董事） 黄震宇（董事） 王剑（经理） 张弛（董事长）",
        "```",
        "",
        "##### 变更后原文",
        "",
        "```text",
        "李涛（董事） 黄震宇（董事） 王剑（经理） 姜云富*（董事，董事长）",
        "```",
        "",
    ]
)


def test_change_records_real_section_format_extracts_person_change() -> None:
    """真实分节格式：负责人变更解析为「日期 事项：前 → 后」，证据带日期。"""
    finding = _build_change_records(RAW_CHANGE_RECORDS_REAL)

    assert finding.hit is True
    assert "负责人变更：张弛 → 姜云富" in finding.summary
    assert "高级管理人员备案" in finding.summary
    assert "共有7条变更记录" not in finding.summary
    assert any("2026-07-14" in item for item in finding.evidence_refs)
    assert all("\n" not in item for item in finding.evidence_refs)


def test_change_records_fall_back_to_person_blocks_when_raw_missing() -> None:
    """原文代码块缺失时回退人员片段，关键人员变更不丢。"""
    raw = "\n".join(
        [
            "#### 第 1 条 · 2026-07-14 · 负责人变更（法定代表人、负责人等变更）",
            "",
            "##### 变更前人员",
            "",
            "解析状态：unsupported",
            "",
            "未解析片段：",
            "",
            "```text",
            "张弛",
            "```",
            "",
            "##### 变更后人员",
            "",
            "解析状态：unsupported",
            "",
            "未解析片段：",
            "",
            "```text",
            "姜云富",
            "```",
            "",
        ]
    )

    finding = _build_change_records(raw)

    assert finding.summary == "2026-07-14 负责人变更：张弛 → 姜云富"


def test_change_records_person_changes_rank_first_in_summary() -> None:
    """人员变更优先：最新一条是章程备案时，引用人变更仍排在摘要最前。"""
    raw = "\n".join(
        [
            "#### 第 1 条 · 2026-01-09 · 章程备案",
            "",
            "##### 变更前原文",
            "",
            "```text",
            "旧章程",
            "```",
            "",
            "##### 变更后原文",
            "",
            "```text",
            "新章程",
            "```",
            "",
            "#### 第 2 条 · 2025-11-20 · 负责人变更（法定代表人变更）",
            "",
            "##### 变更前原文",
            "",
            "```text",
            "张弛",
            "```",
            "",
            "##### 变更后原文",
            "",
            "```text",
            "姜云富",
            "```",
            "",
        ]
    )

    finding = _build_change_records(raw)

    assert finding.summary.startswith("2025-11-20 负责人变更：张弛 → 姜云富")
    assert "章程备案" in finding.summary


# 上游真实基础工商登记返回：`| 字段 | 值 |` 两列表。
RAW_REGISTRATION_REAL = "\n".join(
    [
        "# 基础工商登记：江苏热联臻融供应链管理有限公司",
        "",
        "- tool: `get_company_registration_info`",
        "",
        "### 企业基本信息",
        "",
        "#### 概览字段",
        "",
        "| 字段 | 值 |",
        "|---|---|",
        "| 企业名称 | 江苏热联臻融供应链管理有限公司 |",
        "| 法定代表人 | 姜云富 |",
        "| 注册资本 | 3000万人民币 |",
        "| 登记状态 | 存续 |",
        "| 参保人数 | 37 |",
        "| 人员规模 | 小于50人 |",
        "| 注册地址 | 苏州市吴江区黎里镇新黎路北侧 |",
        "",
    ]
)


def test_registration_info_extracts_key_fields() -> None:
    """基础工商：两列表关键字段进入摘要与证据，「参保人数」优先。"""
    report = _build(
        _minimal_results(
            {"get_company_registration_info": _entry("success", RAW_REGISTRATION_REAL)}
        )
    )
    finding = report.dimensions[0]

    assert finding.key == "get_company_registration_info"
    assert finding.status is DimensionStatus.SUCCESS
    assert finding.summary.startswith("参保人数 37；人员规模 小于50人")
    assert "法定代表人 姜云富" in finding.summary
    assert "参保人数 37" in finding.evidence_refs
    assert "统一社会信用代码" not in finding.summary


def test_judicial_case_summary_combines_cause_role_and_date() -> None:
    """司法解析：案由优先，空案由回退案件标题，并带审理时间与身份。"""
    finding = _findings_by_key(_build())["get_judicial_case"]

    assert finding.summary == (
        "明细（4 条）：买卖合同纠纷（2025-12-10，被告）、"
        "沈某与宁波鸿腾精密制造股份有限公司相关案件（2019-09-18，被告）、"
        "劳动合同纠纷（2011-08-18，被告）、劳动争议（2011-03-23，原告）"
    )
    for word in ("items[", "uuid", "上游标识"):
        assert word not in finding.summary
    assert all("items[" not in item and "uuid" not in item for item in finding.evidence_refs)


def test_hearing_notice_summary_contains_cause_court_and_date() -> None:
    """开庭公告不再只有「共有 N 条」，必须出现案由、法院与开庭日期。"""
    finding = _findings_by_key(_build())["get_hearing_notice"]

    assert finding.summary == "明细（1 条）：买卖合同纠纷（昆山市人民法院，2025-12-10）"
    assert "共有1条" not in finding.summary
    assert "items[" not in finding.summary


def test_court_notice_summary_uses_announcement_content_and_date() -> None:
    finding = _findings_by_key(_build())["get_court_notice"]

    assert "送达公告" in finding.summary
    assert "2025-10-23" in finding.summary
    assert "共有1条" not in finding.summary
    assert "announce_id" not in finding.summary


def test_risk_overview_summary_contains_real_risk_items() -> None:
    """风险总览：核心风险项与周边风险都保留，过程说明与计数路径不进入摘要。"""
    finding = _findings_by_key(_build())["get_risk_overview"]

    assert finding.summary == (
        "可用专项工具获取详情：开庭公告 警示 1、法院公告 警示 1、历史开庭公告 警示 3；"
        "需通过风险 ID 获取详情：历史欠税公告（警示）；"
        "周边风险：开庭公告 警示 3 条：投资的宁波市翼腾精密制造有限公司被起诉的开庭公告、"
        "行政处罚 警示 1 条：投资的宁波市翼腾精密制造有限公司受到行政处罚"
    )
    assert "宁波市翼腾精密制造有限公司" in finding.summary
    assert "历史欠税公告（警示）：该公司曾因拖欠税款而被列入欠税公告名单" in finding.evidence_refs
    assert "示例" not in finding.summary
    for banned in ("已返回", "口径", "riskList[", "上游标识"):
        assert banned not in finding.summary
        assert all(banned not in item for item in finding.evidence_refs)


def test_risk_overview_summary_aggregates_related_subjects_by_risk_type() -> None:
    """真实分组结构：标题去掉「示例」，同类型主体去重聚合，空分组不进入摘要。"""
    report = _build(
        _minimal_results({"get_risk_overview": _entry("success", RAW_RISK_OVERVIEW_REAL)})
    )
    finding = report.dimensions[0]

    assert finding.summary == RAW_RISK_OVERVIEW_REAL_SUMMARY
    # 核心项仍在，没有被周边信息挤掉。
    for expected in ("开庭公告 警示 1", "法院公告 警示 1", "历史开庭公告 警示 3"):
        assert expected in finding.summary
    # 上游复述标题、空分组与「·等级·条数」重复片段都不进入摘要。
    for banned in (
        "关联主体与原始风险示例",
        "示例",
        "预警提醒",
        "开庭公告 警示 3 条",
        "3 条：开庭公告",
        "·",
    ):
        assert banned not in finding.summary
    # 同一主体在同一风险类型下只出现一次。
    assert finding.summary.count("开庭公告（宁波市翼腾精密制造有限公司") == 1
    assert finding.summary.count("行政处罚（宁波市翼腾精密制造有限公司") == 1
    assert finding.summary.count("宁波市翼腾精密制造有限公司") == 3
    assert "、宁波市翼腾精密制造有限公司）" in finding.summary
    assert len(finding.summary) <= 600
    assert "…" not in finding.summary


def test_risk_overview_summary_dedupes_risk_types_across_core_groups() -> None:
    """同一风险类型同时出现在两类核心分组时只保留一条。"""
    raw = "\n".join(
        [
            "# 风险总览：测试企业有限公司",
            "",
            "### 可用专项工具获取详情",
            "",
            "| 风险类型 | 风险等级 | 风险数量 | 详情获取方式 |",
            "|---|---|---|---|",
            "| 开庭公告 | 警示 | 1 | 调用 `get_hearing_notice` 查看详情 |",
            "",
            "### 需通过风险 ID 获取详情",
            "",
            "| 类型名称 | 风险type | 等级 | title | 风险ID |",
            "|---|---|---|---|---|",
            "| 开庭公告 | 11 | 警示 | 该公司有开庭公告 | 26742708714 |",
            "",
        ]
    )
    finding = _build(
        _minimal_results({"get_risk_overview": _entry("success", raw)})
    ).dimensions[0]

    assert finding.summary == "可用专项工具获取详情：开庭公告 警示 1"
    assert finding.summary.count("开庭公告") == 1


def test_risk_overview_summary_limit_is_widened_for_core_items() -> None:
    """风险总览使用维度级上限 600：核心风险项较多时不再被通用 200 字截断。"""
    finding = _build(
        _minimal_results({"get_risk_overview": _entry("success", RAW_RISK_OVERVIEW_WIDE)})
    ).dimensions[0]

    assert len(finding.summary) > 200
    assert len(finding.summary) <= 600
    assert finding.summary.startswith(
        f"可用专项工具获取详情：{_OVERVIEW_TOOL_RISK_TYPES[0]}"
    )
    assert finding.summary.endswith(f"{_OVERVIEW_RISK_ID_TYPES[-1]}（警示）")
    assert "…" not in finding.summary
    for risk_type in (*_OVERVIEW_TOOL_RISK_TYPES, *_OVERVIEW_RISK_ID_TYPES):
        assert risk_type in finding.summary


def test_risk_overview_without_core_groups_falls_back_to_general_summary() -> None:
    """专用提取为空时回退通用摘要，不因缺少核心分组而丢失信息。"""
    raw = "\n".join(
        [
            "# 风险总览：测试企业有限公司",
            "",
            "> 摘要：周边风险提示：行政处罚",
            "",
        ]
    )
    finding = _build(
        _minimal_results({"get_risk_overview": _entry("success", raw)})
    ).dimensions[0]

    assert finding.summary == "周边风险提示：行政处罚"


def test_actual_controller_summary_contains_name_and_ratio() -> None:
    finding = _findings_by_key(_build())["get_actual_controller"]

    assert "应益军" in finding.summary
    assert "55.91%" in finding.summary
    assert "共有1条" not in finding.summary
    assert all("actualControllerList" not in item for item in finding.evidence_refs)


def test_overview_procedural_only_text_falls_back_to_honest_hint() -> None:
    """只有过程文案与上游计数表时给如实提示，不拿「已返回…口径」充当摘要。"""
    raw = "\n".join(
        [
            "# 风险总览：测试企业有限公司",
            "",
            "> 摘要：已返回风险总览摘要；摘要行数、上游计数与企业简介数字可能属于不同口径。",
            "",
            "| sourcePath | value |",
            "|---|---|",
            "| riskList[0].count | 2 |",
            "| riskList[0].list[0].total | 1 |",
            "",
        ]
    )
    report = _build(_minimal_results({"get_risk_overview": _entry("success", raw)}))
    finding = report.dimensions[0]

    assert finding.summary == "有风险记录，具体信息未披露"
    assert "已返回" not in finding.summary
    assert "口径" not in finding.summary
    assert finding.evidence_refs == []


def test_business_name_with_digits_is_not_filtered_as_technical_path() -> None:
    """技术路径过滤只认整串 JSON 路径，不误伤「宁波人社业务协同平台1」这类名称。"""
    raw = "\n".join(
        [
            "# 行政许可：测试企业有限公司",
            "",
            "| # | 部门 | 决定日期 | 许可名称 | 许可证编号 |",
            "|---|---|---|---|---|",
            "| 1 | 宁波人社业务协同平台1 | 2019-06-01 | 不定时工作制审批 | 无 |",
            "",
        ]
    )
    report = _build(_minimal_results({"get_administrative_license": _entry("success", raw)}))
    finding = report.dimensions[0]

    assert "宁波人社业务协同平台1" in finding.summary
    assert any("宁波人社业务协同平台1" in item for item in finding.evidence_refs)


def test_no_dimension_exposes_upstream_identifier_paths() -> None:
    """所有维度的摘要与证据都不得出现 items[0].uuid 之类的上游 JSON 路径。"""
    report = _build()
    path_re = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[\d+\]")

    for finding in report.dimensions:
        assert not path_re.search(finding.summary), finding.summary
        for item in finding.evidence_refs:
            assert not path_re.search(item), item
            assert not item.endswith(("uuid", "gId", "hId", "businessId"))

    random_check = _findings_by_key(report)["get_random_check"]
    assert "2023年海曙区强制性产品认证获证企业检查" in random_check.evidence_refs
    assert all("_list" not in item for item in random_check.evidence_refs)


def test_report_excludes_recruitment_competitor_patent_content() -> None:
    report = _build()

    assert len(report.dimensions) == len(FINAL_DIMENSION_KEYS)
    payload = json.dumps(report.model_dump(mode="json"), ensure_ascii=False)
    for banned in (
        "招聘",
        "竞品",
        "专利",
        "get_recruitment_info",
        "get_competitors",
        "search_patents",
    ):
        assert banned not in payload


def test_dimension_summaries_are_bounded_and_not_raw_markdown() -> None:
    report = _build()

    for finding in report.dimensions:
        # 风险总览是汇总维度，按维度级上限放宽到 600 字；其余维度仍为 200 字。
        limit = 600 if finding.key == "get_risk_overview" else 200
        assert len(finding.summary) <= limit
        assert "\n" not in finding.summary
        assert "```" not in finding.summary
        assert "|---" not in finding.summary
        assert len(finding.evidence_refs) <= 5
        if finding.raw_ref is not None:
            assert finding.raw_ref.startswith(f"dimensions.{finding.key}.raw")
            assert "13800138000" not in finding.raw_ref


def test_report_dump_carries_identity_fields_and_json_serializable() -> None:
    report = _build()
    dump = report.model_dump(mode="json")

    assert dump["report_kind"] == "supplier_profile"
    assert dump["period_key"] == ISO_WEEK_KEY
    assert dump["supplier_code"] == SUPPLIER_CODE
    assert isinstance(dump["generated_at"], str)
    assert datetime.fromisoformat(dump["generated_at"]) == GENERATED_AT
    assert dump["dimensions"][0]["status"] == "success"
    assert dump["dimensions"][0]["key"] == "get_risk_overview"
    assert all(isinstance(item["evidence_refs"], list) for item in dump["dimensions"])
    # 不抛异常即证明可 JSON 序列化
    json.dumps(dump, ensure_ascii=False)


@pytest.mark.parametrize(
    ("generated_at", "expected_week"),
    [
        (datetime(2025, 12, 28, 12, 0, tzinfo=timezone(timedelta(hours=8))), "2025-W52"),
        (datetime(2025, 12, 29, 0, 0, tzinfo=timezone(timedelta(hours=8))), "2026-W01"),
        (datetime(2024, 12, 30, 8, 0, tzinfo=timezone(timedelta(hours=8))), "2025-W01"),
        (datetime(2025, 12, 28, 20, 0, tzinfo=UTC), "2026-W01"),
    ],
)
def test_period_key_uses_iso_week_with_beijing_boundary(
    generated_at: datetime, expected_week: str
) -> None:
    report = _build(_minimal_results(), generated_at=generated_at)

    assert report.period_key == f"tyc:{SUPPLIER_CODE}:{expected_week}"


def test_period_key_same_instant_regardless_of_offset() -> None:
    utc_moment = datetime(2025, 12, 28, 20, 0, tzinfo=UTC)
    beijing_moment = utc_moment.astimezone(timezone(timedelta(hours=8)))
    assert beijing_moment.hour == 4  # 同一瞬时，仅时区表达不同

    first = _build(_minimal_results(), generated_at=utc_moment)
    second = _build(_minimal_results(), generated_at=beijing_moment)

    assert first.period_key == second.period_key == f"tyc:{SUPPLIER_CODE}:2026-W01"


def test_generated_at_defaults_to_aware_utc() -> None:
    before = datetime.now(UTC)
    report = _build(_minimal_results(), generated_at=None)
    after = datetime.now(UTC)

    assert report.generated_at.tzinfo is not None
    assert before <= report.generated_at <= after


def test_naive_generated_at_rejected() -> None:
    with pytest.raises(ValidationError):
        _build(_minimal_results(), generated_at=datetime(2026, 9, 29, 4, 30))


@pytest.mark.parametrize("supplier_code", ["", "   "])
def test_blank_supplier_code_rejected(supplier_code: str) -> None:
    with pytest.raises(ValidationError):
        _build(_minimal_results(), supplier_code=supplier_code)


def test_dimension_status_enum_matches_input_contract() -> None:
    assert {status.value for status in DimensionStatus} == {
        "success",
        "empty",
        "error",
        "quota_exhausted",
        "busy",
        "not_configured",
    }


def test_unknown_dimension_status_rejected() -> None:
    results = _minimal_results(
        {"get_risk_overview": _entry("weird_status", "任一内容")}
    )
    with pytest.raises(ValueError):
        _build(results)


def test_dimension_entry_must_be_mapping() -> None:
    results = _minimal_results({"get_risk_overview": "not-a-mapping"})
    with pytest.raises(ValueError):
        _build(results)


@pytest.mark.parametrize(
    "raw",
    [None, "   ", "> 空结果：未发现该维度记录"],
)
def test_blank_or_empty_success_normalized_to_empty(raw: str | None) -> None:
    results = _minimal_results({"get_default_event_info": _entry("success", raw)})
    report = _build(results)

    finding = report.dimensions[0]
    assert finding.status is DimensionStatus.EMPTY
    assert finding.hit is False
    assert "未发现" in finding.summary
    assert finding.raw_ref is None
    assert finding.evidence_refs == []


@pytest.mark.parametrize("status", ["error", "quota_exhausted", "busy"])
def test_non_success_statuses_preserved_without_hits(status: str) -> None:
    results = _minimal_results(
        {"get_hearing_notice": _entry(status, None, "测试失败详情")}
    )
    report = _build(results)

    finding = report.dimensions[0]
    assert finding.status.value == status
    assert finding.hit is False
    assert finding.risk_level is None
    assert finding.raw_ref is None
    assert finding.evidence_refs == []
    if status == "error":
        assert "查询失败" in finding.summary
    if status == "quota_exhausted":
        assert "额度" in finding.summary
    if status == "busy":
        assert "繁忙" in finding.summary


def test_models_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        DimensionFinding(
            key="k",
            name="n",
            status="success",
            hit=False,
            summary="s",
            unexpected_field="x",
        )
    with pytest.raises(ValidationError):
        TycRiskReport(
            company_name="x",
            supplier_code="c",
            generated_at=GENERATED_AT,
            period_key="tyc:c:2026-W40",
            dimensions=[],
            unexpected_field="x",
        )


def test_oversized_raw_is_capped() -> None:
    row = "| 开庭公告 | 警示 | 1 | 详情 |"
    raw = "\n".join(
        ["| 风险类型 | 风险等级 | 风险数量 | 详情 |", "|---|---|---|---|"] + [row] * 5000
    )
    results = _minimal_results({"get_risk_overview": _entry("success", raw)})

    report = _build(results)
    finding = report.dimensions[0]

    assert finding.hit is True
    assert len(finding.summary) <= 200
    assert len(finding.evidence_refs) <= 5
    assert len(json.dumps(report.model_dump(mode="json"), ensure_ascii=False)) < 20000


def test_sensitive_numbers_masked_in_extracted_text() -> None:
    raw = "\n".join(
        [
            "# 开庭公告：测试企业",
            "",
            "> 摘要：该查询实体共有1条开庭公告。",
            "",
            "### 联系方式",
            "",
            "| # | 联系电话 |",
            "|---|---|",
            "| 1 | 13800138000 |",
            "| 2 | 0574-89110806 |",
            "",
        ]
    )
    results = _minimal_results({"get_hearing_notice": _entry("success", raw)})

    report = _build(results)
    payload = json.dumps(report.model_dump(mode="json"), ensure_ascii=False)

    assert "13800138000" not in payload
    assert "0574-89110806" not in payload
    assert "[已脱敏]" in payload


def test_bullet_evidence_masks_sensitive_and_bounds_length() -> None:
    """无分隔符的 bullet 抽取证据同样脱敏且有界，不随原始长度放大。"""
    phone = "13800138000"
    id_number = "110101199001011234"
    huge = "Z" * 5000
    raw = "\n".join(
        [
            "# 开庭公告：测试企业有限公司",
            "",
            "- tool: `get_hearing_notice`",
            "",
            "> 摘要：命中开庭公告",
            "",
            "### 开庭公告",
            "",
            f"- 联系电话 {phone}",
            f"- 证件号 {id_number}",
            f"- 备注 {huge}",
            "",
        ]
    )
    results = _minimal_results({"get_hearing_notice": _entry("success", raw)})

    report = _build(results)
    payload = json.dumps(report.model_dump(mode="json"), ensure_ascii=False)
    finding = report.dimensions[0]

    assert finding.hit is True
    assert phone not in payload
    assert id_number not in payload
    assert "[已脱敏]" in payload
    assert len(finding.evidence_refs) <= 5
    assert all(len(item) <= 41 for item in finding.evidence_refs)


def test_manual_qa_temp_json_roundtrip() -> None:
    """Manual QA：落临时 JSON、回读模型、二次序列化一致，并复查最小化约束。"""
    report = _build()
    dump = report.model_dump(mode="json")

    with tempfile.TemporaryDirectory() as tmp_dir:
        path = Path(tmp_dir) / "tyc-report.json"
        path.write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
        text = path.read_text(encoding="utf-8")

        assert "```" not in text
        assert "| 风险类型 |" not in text
        for banned in ("招聘", "竞品", "专利", "13800138000", "0574-89110806"):
            assert banned not in text

        reloaded = TycRiskReport.model_validate(json.loads(text))
        assert reloaded.model_dump(mode="json") == dump

    assert not path.exists()
