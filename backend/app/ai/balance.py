"""模型服务官方余额查询（只读、60 秒缓存）。

DeepSeek 开放平台只提供 ``GET /user/balance``，没有账户级用量明细接口；
调用次数与 token 由本地记录聚合（见 ``app.ai.usage``）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Final

import httpx

from app.config import AISettings

BALANCE_PATH: Final = "/user/balance"
CACHE_TTL_SECONDS: Final = 60
REQUEST_TIMEOUT_SECONDS: Final = 8.0


@dataclass(frozen=True)
class ProviderBalance:
    is_available: bool
    currency: str
    total_balance: str
    granted_balance: str
    topped_up_balance: str


@dataclass
class _CacheEntry:
    key: str = ""
    fetched_at: float = 0.0
    balance: ProviderBalance | None = None
    error: str | None = None


_cache = _CacheEntry()


def reset_balance_cache() -> None:
    """清空缓存；仅供测试与配置变更后强制刷新使用。"""
    _cache.key = ""
    _cache.fetched_at = 0.0
    _cache.balance = None
    _cache.error = None


def _amount(value: object) -> str:
    if value is None:
        return "0"
    text = str(value).strip()
    return text or "0"


def _remember(
    key: str, *, balance: ProviderBalance | None, error: str | None
) -> tuple[ProviderBalance | None, str | None]:
    _cache.key = key
    _cache.fetched_at = time.monotonic()
    _cache.balance = balance
    _cache.error = error
    return balance, error


def fetch_provider_balance(
    settings: AISettings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> tuple[ProviderBalance | None, str | None]:
    """读取余额；返回 (余额, 错误说明)，两者互斥。

    余额接口只用于展示，任何失败都退化为「暂不可用」，不影响调用方。
    """
    if settings.provider == "fake":
        return None, "本地模拟模式没有账户余额"
    if not settings.base_url or not settings.api_key:
        return None, "模型服务未配置"
    if "deepseek" not in settings.base_url.lower():
        return None, "当前模型服务未提供余额接口"

    key = settings.base_url.rstrip("/")
    elapsed = time.monotonic() - _cache.fetched_at
    if _cache.key == key and elapsed < CACHE_TTL_SECONDS:
        return _cache.balance, _cache.error

    url = f"{key}{BALANCE_PATH}"
    headers = {"Authorization": f"Bearer {settings.api_key}"}
    try:
        with httpx.Client(
            timeout=REQUEST_TIMEOUT_SECONDS, transport=transport
        ) as client:
            response = client.get(url, headers=headers)
    except (httpx.TimeoutException, httpx.TransportError):
        return _remember(key, balance=None, error="余额查询网络失败")

    if response.status_code == 401:
        return _remember(key, balance=None, error="余额查询鉴权失败")
    if response.status_code >= 400:
        return _remember(
            key, balance=None, error=f"余额查询失败（HTTP {response.status_code}）"
        )

    try:
        body = response.json()
    except ValueError:
        return _remember(key, balance=None, error="余额返回格式无效")
    if not isinstance(body, dict):
        return _remember(key, balance=None, error="余额返回格式无效")

    infos = body.get("balance_infos")
    first = infos[0] if isinstance(infos, list) and infos else {}
    info = first if isinstance(first, dict) else {}
    balance = ProviderBalance(
        is_available=bool(body.get("is_available")),
        currency=str(info.get("currency") or ""),
        total_balance=_amount(info.get("total_balance")),
        granted_balance=_amount(info.get("granted_balance")),
        topped_up_balance=_amount(info.get("topped_up_balance")),
    )
    return _remember(key, balance=balance, error=None)
