import os
from dataclasses import dataclass

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://supplier_risk:local_mvp_change_me@postgres:5432/supplier_risk",
)


@dataclass(frozen=True)
class AISettings:
    provider: str
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float
    max_retries: int


@dataclass(frozen=True)
class SearchSettings:
    provider: str
    api_key: str
    base_url: str
    timeout_seconds: float
    monthly_limit: int = 1000


@dataclass(frozen=True)
class Crawl4AISettings:
    enabled: bool
    base_url: str
    api_token: str
    timeout_seconds: float


def get_ai_settings() -> AISettings:
    return AISettings(
        provider=os.getenv("AI_PROVIDER", "fake").strip().lower(),
        base_url=os.getenv("AI_BASE_URL", "").strip(),
        model=os.getenv("AI_MODEL", "").strip(),
        api_key=os.getenv("AI_API_KEY", "").strip(),
        timeout_seconds=_float_env("AI_TIMEOUT_SECONDS", 30, minimum=1, maximum=300),
        max_retries=_int_env("AI_MAX_RETRIES", 2, minimum=0, maximum=5),
    )


def get_search_settings() -> SearchSettings:
    """读取研究搜索配置；缺少 Provider 或 Key 时保持未配置。"""
    return SearchSettings(
        provider=os.getenv("SEARCH_PROVIDER", "none").strip().lower(),
        api_key=os.getenv("SEARCH_API_KEY", "").strip(),
        base_url=os.getenv("SEARCH_BASE_URL", "").strip(),
        timeout_seconds=_float_env("SEARCH_TIMEOUT_SECONDS", 15, minimum=1, maximum=60),
        monthly_limit=_int_env("SEARCH_MONTHLY_LIMIT", 1000, minimum=1, maximum=100000),
    )


@dataclass(frozen=True)
class AmapSettings:
    """高德 Web 服务地理编码配置；Key 只允许来自环境变量。"""

    web_service_key: str
    timeout_seconds: float


def get_amap_settings() -> AmapSettings:
    return AmapSettings(
        web_service_key=os.getenv("AMAP_WEB_SERVICE_KEY", "").strip(),
        timeout_seconds=_float_env("AMAP_GEOCODE_TIMEOUT_SECONDS", 5, minimum=1, maximum=30),
    )


def get_crawl4ai_settings() -> Crawl4AISettings:
    """读取受控单页 Crawl4AI 回退配置；默认关闭，避免隐式启动浏览器出网。"""
    return Crawl4AISettings(
        enabled=os.getenv("RESEARCH_CRAWL4AI_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        base_url=os.getenv("RESEARCH_CRAWL4AI_BASE_URL", "http://crawl4ai:11235").strip(),
        api_token=os.getenv("RESEARCH_CRAWL4AI_API_TOKEN", "").strip(),
        timeout_seconds=_float_env(
            "RESEARCH_CRAWL4AI_TIMEOUT_SECONDS", 120, minimum=5, maximum=180
        ),
    )


@dataclass(frozen=True)
class MonitorCrawl4AISettings:
    """监控轨专用 Crawl4AI 回退配置：与 RESEARCH_CRAWL4AI_* 完全隔离。

    之所以分离：
    1. 研究轨配置冻结（10.6 决策），避免误改共享 env 污染研究链路。
    2. 监控轨与研究轨生命周期、付费模型、调用频率都不同，需要独立开关与额度。
    """

    enabled: bool
    base_url: str
    api_token: str
    timeout_seconds: float


def get_monitor_crawl4ai_settings() -> MonitorCrawl4AISettings:
    """读取监控轨 Crawl4AI 回退配置；缺 token 时 enabled 字段仍可访问，端点调用时再失败。"""
    return MonitorCrawl4AISettings(
        enabled=os.getenv("MONITOR_CRAWL4AI_ENABLED", "false").strip().lower()
        in {"1", "true", "yes", "on"},
        base_url=os.getenv("MONITOR_CRAWL4AI_BASE_URL", "http://crawl4ai:11235").strip(),
        api_token=os.getenv("MONITOR_CRAWL4AI_API_TOKEN", "").strip(),
        timeout_seconds=_float_env("MONITOR_CRAWL4AI_TIMEOUT_SECONDS", 60, minimum=5, maximum=180),
    )


def _float_env(name: str, default: float, *, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if minimum <= value <= maximum else default


def _int_env(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if minimum <= value <= maximum else default


RESEARCH_BOCHA_MONTHLY_BATCH_LIMIT = _int_env(
    "RESEARCH_BOCHA_MONTHLY_BATCH_LIMIT", 450, minimum=0, maximum=100000
)
RESEARCH_BOCHA_MANUAL_RESERVE = _int_env(
    "RESEARCH_BOCHA_MANUAL_RESERVE", 300, minimum=0, maximum=100000
)
RESEARCH_BOCHA_SAFETY_RESERVE = _int_env(
    "RESEARCH_BOCHA_SAFETY_RESERVE", 250, minimum=0, maximum=100000
)


# Agent 编排
AGENT_MAX_STEPS = _int_env("AGENT_MAX_STEPS", 6, minimum=1, maximum=20)
# 信息源控制台运行密钥的加密密钥（Fernet base64 32 字节）；
# 未配置时由 DATABASE_URL 派生，仅建议开发/内部环境使用。
DATA_SOURCE_SECRET_KEY = os.getenv("DATA_SOURCE_SECRET_KEY", "").strip()

# 认证与会话（平台本地账号 + 密码 + 服务端会话，不使用企业 OIDC / IdP）
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
_SESSION_SECRET_ENV = os.getenv("SESSION_SECRET", "").strip()
SESSION_SECRET = _SESSION_SECRET_ENV or (
    DATA_SOURCE_SECRET_KEY or "dev-insecure-session-secret-change-me"
)
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "srm_session").strip()
CSRF_COOKIE_NAME = f"{SESSION_COOKIE_NAME}_csrf"
SESSION_IDLE_TIMEOUT_MINUTES = _int_env(
    "SESSION_IDLE_TIMEOUT_MINUTES", 30, minimum=1, maximum=1440
)
SESSION_ABSOLUTE_TIMEOUT_HOURS = _int_env(
    "SESSION_ABSOLUTE_TIMEOUT_HOURS", 8, minimum=1, maximum=720
)
SESSION_SECURE_COOKIE = (
    os.getenv("SESSION_SECURE_COOKIE", "false").strip().lower() in {"1", "true", "yes", "on"}
)
# 首位平台管理员引导：仅当库内无用户时生效；创建后应从配置移除，避免弱口令长期留存。
BOOTSTRAP_ADMIN_USERNAME = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip()
BOOTSTRAP_ADMIN_PASSWORD = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip()
# 跨域来源白名单；配置后仅允许名单内 Origin 的写请求，否则要求同源。
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]


def validate_auth_config() -> None:
    """生产环境认证配置必须显式、独立且只通过 HTTPS 使用。"""
    if APP_ENV != "production":
        return
    if len(_SESSION_SECRET_ENV) < 32:
        raise RuntimeError("生产环境 SESSION_SECRET 必须显式配置且不少于 32 个字符")
    if len(DATA_SOURCE_SECRET_KEY) < 32:
        raise RuntimeError("生产环境 DATA_SOURCE_SECRET_KEY 必须显式配置且不少于 32 个字符")
    if DATA_SOURCE_SECRET_KEY and _SESSION_SECRET_ENV == DATA_SOURCE_SECRET_KEY:
        raise RuntimeError("生产环境 SESSION_SECRET 必须与 DATA_SOURCE_SECRET_KEY 分离")
    if not SESSION_SECURE_COOKIE:
        raise RuntimeError("生产环境 SESSION_SECURE_COOKIE 必须为 true")
    if not ALLOWED_ORIGINS or any(
        not origin.startswith("https://") for origin in ALLOWED_ORIGINS
    ):
        raise RuntimeError("生产环境 ALLOWED_ORIGINS 必须配置为 HTTPS 来源")


@dataclass(frozen=True)
class NotificationSettings:
    """风险提醒外部通知配置（见《风险预警手机推送接入方案.md》）。

    密钥只存环境变量；订阅级别/免打扰等业务配置在 notification_subscriptions 表。
    """

    enabled: bool
    push_levels: tuple[str, ...]
    scan_interval_seconds: int
    dingtalk_enabled: bool
    dingtalk_webhook_url: str
    dingtalk_secret: str
    feishu_enabled: bool
    feishu_webhook_url: str
    feishu_secret: str
    serverchan_enabled: bool
    serverchan_send_key: str
    pushplus_enabled: bool
    pushplus_token: str
    frontend_url: str
    hourly_limit: int
    merge_window_minutes: int
    quiet_start: str
    quiet_end: str
    retry_attempts: int
    timeout_seconds: float
    # ── 风险提醒邮件推送（《风险提醒邮件推送接入方案.md》第 10 章）──
    # 追加在末尾，避免打乱既有字段顺序（测试用 dataclasses.replace 构造）。
    email_enabled: bool
    email_smtp_host: str
    email_smtp_port: int
    # "ssl"（默认，465）或 "starttls"（587）
    email_smtp_security: str
    email_username: str
    email_password: str
    email_from: str
    email_from_name: str
    email_timeout_seconds: float
    email_user_hourly_limit: int
    email_global_hourly_limit: int


def _bool_env(name: str, default: bool = False) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


# 额外模型调用的降级开关：关闭后仍保留 ReAct 工具查询与自由文本回答。
AGENT_PLANNER_ENABLED = _bool_env("AGENT_PLANNER_ENABLED", True)
AGENT_COMPOSE_ENABLED = _bool_env("AGENT_COMPOSE_ENABLED", True)


def _csv_env(name: str, default: str) -> tuple[str, ...]:
    return tuple(
        item.strip()
        for item in os.getenv(name, default).split(",")
        if item.strip()
    )


def get_notification_settings() -> NotificationSettings:
    """读取通知配置；默认全部渠道关闭，避免隐式外发。"""
    return NotificationSettings(
        enabled=_bool_env("NOTIFY_ENABLED"),
        push_levels=_csv_env("NOTIFY_PUSH_LEVELS", "P1,P2"),
        scan_interval_seconds=_int_env(
            "NOTIFY_SCAN_INTERVAL_SECONDS", 60, minimum=10, maximum=3600
        ),
        dingtalk_enabled=_bool_env("NOTIFY_DINGTALK_ENABLED"),
        dingtalk_webhook_url=os.getenv("NOTIFY_DINGTALK_WEBHOOK_URL", "").strip(),
        dingtalk_secret=os.getenv("NOTIFY_DINGTALK_SECRET", "").strip(),
        feishu_enabled=_bool_env("NOTIFY_FEISHU_ENABLED"),
        feishu_webhook_url=os.getenv("NOTIFY_FEISHU_WEBHOOK_URL", "").strip(),
        feishu_secret=os.getenv("NOTIFY_FEISHU_SECRET", "").strip(),
        serverchan_enabled=_bool_env("NOTIFY_SERVERCHAN_ENABLED"),
        serverchan_send_key=os.getenv("NOTIFY_SERVERCHAN_SEND_KEY", "").strip(),
        pushplus_enabled=_bool_env("NOTIFY_PUSHPLUS_ENABLED"),
        pushplus_token=os.getenv("NOTIFY_PUSHPLUS_TOKEN", "").strip(),
        frontend_url=os.getenv("NOTIFY_FRONTEND_URL", "").strip(),
        hourly_limit=_int_env("NOTIFY_HOURLY_LIMIT", 20, minimum=1, maximum=1000),
        merge_window_minutes=_int_env(
            "NOTIFY_MERGE_WINDOW_MINUTES", 15, minimum=1, maximum=120
        ),
        quiet_start=os.getenv("NOTIFY_QUIET_START", "22:00").strip(),
        quiet_end=os.getenv("NOTIFY_QUIET_END", "08:00").strip(),
        retry_attempts=_int_env("NOTIFY_RETRY_ATTEMPTS", 3, minimum=0, maximum=5),
        timeout_seconds=_float_env("NOTIFY_TIMEOUT_SECONDS", 10, minimum=1, maximum=60),
        # 邮件渠道默认关闭；凭据只从环境变量读取，不写入任何持久化结构。
        email_enabled=_bool_env("NOTIFY_EMAIL_ENABLED"),
        email_smtp_host=os.getenv("NOTIFY_EMAIL_SMTP_HOST", "").strip(),
        email_smtp_port=_int_env(
            "NOTIFY_EMAIL_SMTP_PORT", 465, minimum=1, maximum=65535
        ),
        email_smtp_security=os.getenv("NOTIFY_EMAIL_SMTP_SECURITY", "ssl").strip().lower(),
        email_username=os.getenv("NOTIFY_EMAIL_USERNAME", "").strip(),
        email_password=os.getenv("NOTIFY_EMAIL_PASSWORD", ""),
        email_from=os.getenv("NOTIFY_EMAIL_FROM", "").strip(),
        email_from_name=os.getenv("NOTIFY_EMAIL_FROM_NAME", "供应商风险监控").strip(),
        email_timeout_seconds=_float_env(
            "NOTIFY_EMAIL_TIMEOUT_SECONDS", 20, minimum=1, maximum=120
        ),
        email_user_hourly_limit=_int_env(
            "NOTIFY_EMAIL_USER_HOURLY_LIMIT", 20, minimum=1, maximum=1000
        ),
        email_global_hourly_limit=_int_env(
            "NOTIFY_EMAIL_GLOBAL_HOURLY_LIMIT", 60, minimum=1, maximum=1000
        ),
    )



# Scheduler 定时任务配置（cron 表达式，5 段：分 时 日 月 周）
SCHEDULER_COLLECT_CRON = os.getenv("SCHEDULER_COLLECT_CRON", "*/30 * * * *").strip()
SCHEDULER_EXPIRE_CRON = os.getenv("SCHEDULER_EXPIRE_CRON", "0 * * * *").strip()
SCHEDULER_CLEANUP_CRON = os.getenv("SCHEDULER_CLEANUP_CRON", "0 3 * * *").strip()
# 情报聚合（政策/行业报告）默认在整点后第 15 分钟生成，避开整点的采集与提醒失效任务。
SCHEDULER_INTELLIGENCE_CRON = os.getenv("SCHEDULER_INTELLIGENCE_CRON", "15 * * * *").strip()
# 风险月报：默认每日 09:00 检查上一个自然月，按 (user_id, period) 幂等重试。
NOTIFY_MONTHLY_REPORT_CRON = os.getenv("NOTIFY_MONTHLY_REPORT_CRON", "0 9 * * *").strip()
# 研究轨发布开关：本地默认开启以保留开发/测试能力，生产发布候选必须显式关闭。
RESEARCH_TRACK_ENABLED = os.getenv("RESEARCH_TRACK_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
# 研究轨只由 Scheduler 创建到期任务；主题或归属管理员留空时对应调度停用。
RESEARCH_SCHEDULE_OWNER_USERNAME = os.getenv("RESEARCH_SCHEDULE_OWNER_USERNAME", "").strip()
RESEARCH_DAILY_CRON = os.getenv("RESEARCH_DAILY_CRON", "0 8 * * *").strip()
RESEARCH_DAILY_TOPIC = os.getenv("RESEARCH_DAILY_TOPIC", "").strip()
RESEARCH_WEEKLY_CRON = os.getenv("RESEARCH_WEEKLY_CRON", "30 8 * * mon").strip()
RESEARCH_WEEKLY_TOPIC = os.getenv("RESEARCH_WEEKLY_TOPIC", "").strip()
RESEARCH_MONTHLY_ENABLED = os.getenv("RESEARCH_MONTHLY_ENABLED", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
RESEARCH_MONTHLY_CRON = os.getenv("RESEARCH_MONTHLY_CRON", "0 9 1 * *").strip()
RESEARCH_MONTHLY_TOPIC = os.getenv("RESEARCH_MONTHLY_TOPIC", "").strip()
RESEARCH_MONTHLY_SUPPLIER_SCOPE = os.getenv(
    "RESEARCH_MONTHLY_SUPPLIER_SCOPE", "limited"
).strip().lower()
if RESEARCH_MONTHLY_SUPPLIER_SCOPE not in {"limited", "all"}:
    raise RuntimeError("RESEARCH_MONTHLY_SUPPLIER_SCOPE 仅支持 limited 或 all")
RESEARCH_MONTHLY_SUPPLIER_LIMIT = _int_env(
    "RESEARCH_MONTHLY_SUPPLIER_LIMIT", 100, minimum=1, maximum=100
)
# 本地研究 Worker 默认关闭。当前仅提供不访问外网/Provider/模型的生命周期测试模式。
RESEARCH_WORKER_ENABLED = os.getenv("RESEARCH_WORKER_ENABLED", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
RESEARCH_WORKER_MODE = os.getenv("RESEARCH_WORKER_MODE", "local_lifecycle_test").strip()
RESEARCH_ORCHESTRATOR = os.getenv("RESEARCH_ORCHESTRATOR", "legacy").strip().lower()
if RESEARCH_ORCHESTRATOR not in {"legacy", "langgraph"}:
    raise RuntimeError("RESEARCH_ORCHESTRATOR 仅支持 legacy 或 langgraph")
RESEARCH_WORKER_POLL_SECONDS = _float_env(
    "RESEARCH_WORKER_POLL_SECONDS", 5, minimum=0.1, maximum=60
)
RESEARCH_WORKER_LEASE_SECONDS = _int_env(
    "RESEARCH_WORKER_LEASE_SECONDS", 300, minimum=30, maximum=3600
)
RESEARCH_WORKER_HEARTBEAT_INTERVAL_SECONDS = _int_env(
    "RESEARCH_WORKER_HEARTBEAT_INTERVAL_SECONDS", 15, minimum=5, maximum=300
)
RESEARCH_WORKER_HEARTBEAT_STALE_SECONDS = _int_env(
    "RESEARCH_WORKER_HEARTBEAT_STALE_SECONDS", 60, minimum=10, maximum=900
)
RESEARCH_TOOL_RUN_STALE_SECONDS = _int_env(
    "RESEARCH_TOOL_RUN_STALE_SECONDS", 1800, minimum=60, maximum=86400
)
# 每次定时任务对积压信号执行 AI 解析的批大小；每条信号一次独立 LLM 调用
SIGNAL_ANALYZE_BATCH = _int_env(
    "SIGNAL_ANALYZE_BATCH", 20, minimum=1, maximum=500
)
# LLM 解析前的确定性相关性预过滤开关（保守：拿不准一律放行）
SIGNAL_RELEVANCE_FILTER_ENABLED = os.getenv(
    "SIGNAL_RELEVANCE_FILTER_ENABLED", "true"
).strip().lower() in {"1", "true", "yes", "on"}
# 采集入队后立即做确定性预筛（相关性/清单/结构化分级）：把可免 LLM 的信号在入队前
# 批量移出消费队列。关闭时回落到处理链内逐条过滤（旧行为）。
SIGNAL_PREFILTER_AT_COLLECT = os.getenv(
    "SIGNAL_PREFILTER_AT_COLLECT", "true"
).strip().lower() in {"1", "true", "yes", "on"}
# 独立消费循环：与采集触发解耦，按固定间隔 + 单轮时间预算消费待分析队列。
SIGNAL_CONSUME_ENABLED = os.getenv("SIGNAL_CONSUME_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
SIGNAL_CONSUME_INTERVAL_SECONDS = _int_env(
    "SIGNAL_CONSUME_INTERVAL_SECONDS", 20, minimum=5, maximum=300
)
SIGNAL_CONSUME_TIME_BUDGET_SECONDS = _int_env(
    "SIGNAL_CONSUME_TIME_BUDGET_SECONDS", 15, minimum=5, maximum=120
)
SIGNAL_CONSUME_BATCH_SIZE = _int_env(
    "SIGNAL_CONSUME_BATCH_SIZE", 5, minimum=1, maximum=50
)
# 队列优先级排序与老化：低优先级信号等待超过阈值后逐步提权，避免被永久饿死。
SIGNAL_PRIORITY_ENABLED = os.getenv("SIGNAL_PRIORITY_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
SIGNAL_PRIORITY_AGING_HOURS = _int_env(
    "SIGNAL_PRIORITY_AGING_HOURS", 2, minimum=1, maximum=72
)
# SIGNAL_ANALYZE_BATCH 同款口径：每次定时任务生成的情报报告条数（每条事件一次独立 LLM 调用）
INTELLIGENCE_REPORT_BATCH = _int_env(
    "INTELLIGENCE_REPORT_BATCH", 10, minimum=1, maximum=100
)
# 生成失败（status='failed'）的情报报告在该冷却期后允许再次生成，避免临时模型故障
# 永久留下空洞，也避免每轮调度反复消耗模型额度。
INTELLIGENCE_RETRY_COOLDOWN_HOURS = _int_env(
    "INTELLIGENCE_RETRY_COOLDOWN_HOURS", 24, minimum=1, maximum=720
)
# 生成前的 LLM 相关性门控（两段式：门控 → 报告）。判定不相关的事件不发起报告调用，
# 以 status='skipped' 落库并在列表隐藏；判定失败按 failed 冷却重试。
INTELLIGENCE_GATE_ENABLED = os.getenv(
    "INTELLIGENCE_GATE_ENABLED", "true"
).strip().lower() in {"1", "true", "yes", "on"}
_INTELLIGENCE_GATE_CATEGORY_CODES = frozenset(
    code.strip()
    for code in os.getenv("INTELLIGENCE_GATE_CATEGORIES", "policy").split(",")
    if code.strip()
)
if not _INTELLIGENCE_GATE_CATEGORY_CODES <= {"policy", "industry"}:
    raise RuntimeError(
        "INTELLIGENCE_GATE_CATEGORIES 仅支持 policy / industry（逗号分隔，留空表示不启用门控）"
    )
#: 开启门控的情报分类；默认只政策情报（行业信源噪声低，且门控本身也要一次调用）。
INTELLIGENCE_GATE_CATEGORIES = _INTELLIGENCE_GATE_CATEGORY_CODES
# 门控只看正文前若干字符：判定「这条公告讲什么」不需要全文。
INTELLIGENCE_GATE_MAX_CONTENT_CHARS = _int_env(
    "INTELLIGENCE_GATE_MAX_CONTENT_CHARS", 800, minimum=100, maximum=4000
)
# 供应商画像里注入门控提示词的产品关键词上限（按出现频次取前 N，确定性排序）。
INTELLIGENCE_GATE_SCOPE_KEYWORD_LIMIT = _int_env(
    "INTELLIGENCE_GATE_SCOPE_KEYWORD_LIMIT", 40, minimum=5, maximum=200
)
# 行情监控 LLM 解读：前端打开页签且指纹过期时调用一次。
# 默认关闭：解读只是展示层缓存，先用 Fake Provider 验证口径，再按需打开。
MARKET_INSIGHT_ENABLED = os.getenv(
    "MARKET_INSIGHT_ENABLED", "false"
).strip().lower() in {"1", "true", "yes", "on"}
# 生成最小间隔：指纹未变或距上次生成（含失败）不足该分钟数时直接返回缓存。
# 失败行同样受此约束，避免模型故障时反复重试形成失败风暴。
MARKET_INSIGHT_MIN_INTERVAL_MINUTES = _int_env(
    "MARKET_INSIGHT_MIN_INTERVAL_MINUTES", 30, minimum=1, maximum=1440
)
# 当日（UTC）成功调用次数上限：与冷却一起兜住模型额度。
MARKET_INSIGHT_MAX_CALLS_PER_DAY = _int_env(
    "MARKET_INSIGHT_MAX_CALLS_PER_DAY", 48, minimum=1, maximum=500
)
# 海外供应链重点关注国家（ISO 3166-1 alpha-2，逗号分隔）。
# 即使供应商清单尚未导入该国供应商，命中这些国家的事件也不被相关性过滤
# 跳过（避免误滤海外供应链风险信号），并在放行理由中标记。
PRIORITY_COUNTRIES = frozenset(
    code.strip().upper()
    for code in os.getenv("SIGNAL_PRIORITY_COUNTRIES", "JP,KR").split(",")
    if code.strip()
)


@dataclass(frozen=True)
class RetentionSettings:
    signal_days: int = 90
    event_days: int = 90
    run_days: int = 30


def get_retention_settings() -> RetentionSettings:
    return RetentionSettings(
        signal_days=_int_env("RETENTION_SIGNAL_DAYS", 90, minimum=1, maximum=3650),
        event_days=_int_env("RETENTION_EVENT_DAYS", 90, minimum=1, maximum=3650),
        run_days=_int_env("RETENTION_RUN_DAYS", 30, minimum=1, maximum=3650),
    )
