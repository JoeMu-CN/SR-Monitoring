"""风险提醒的读侧聚合：同供应商 + 同区域 + 时间重叠 + 同事件类型合并展示。

背景：中央气象台公告类信源一次台风过程会连发多篇公告（每日天气提示、重要天气
提示、台风预警），每篇生成独立事件并各自匹配同一批供应商；等级与时效都正确，但
同一供应商会在提醒列表里重复出现。本模块只做"读侧分组"，不改写库表：

- 事件、匹配、提醒全部保留，分组只决定列表/详情里哪些提醒合并成一条展示；
- 区域按事件地点最细一级取键（区县 → 市 → 省），带层级前缀，避免"天津市河北区"
  与"河北省"这类同名跨省误并；
- 两套地区口径，不可互换：
  - **供应商组**（:func:`should_merge`，``/risk-alerts`` 列表）：同供应商视角下
    允许层级包含（``region:山东省`` 与 ``city:山东省:潍坊市`` 视为同一区域），
    避免同一供应商的全国公告与地方事件被拆成多张卡；使用
    :func:`region_keys_overlap`；
  - **事件簇**（:func:`should_merge_event`，``/risk-event-clusters`` 事件视图）：
    要求地点键完全一致（``left.region_keys & right.region_keys``），不做层级桥接，
    否则「全国冷空气 → 天津市气象台 → 静海区气象台」会被并成一簇，丢失地点差异；
- 时间取事件区间 ``[start_at, end_at]``，缺失时回落到 ``created_at`` / ``valid_until``；
- 事件类型必须相同（weather 只与 weather 合并），允许跨信源；
- 任一地点解析不出区域键，或时间区间缺失到无法判断时，保守地不参与合并。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.suppliers.schemas import normalize_alias


@dataclass(frozen=True, slots=True)
class AlertGroupMember:
    """参与分组的最小事实集（不依赖 ORM，便于纯函数测试）。"""

    alert_id: int
    supplier_id: int
    event_type: str
    event_id: int
    level: str
    score: int
    updated_at: datetime
    start_at: datetime
    end_at: datetime
    region_keys: frozenset[str]

    @property
    def bucket(self) -> tuple[int, str]:
        """只有同供应商、同事件类型的提醒才可能合并。"""
        return (self.supplier_id, self.event_type)


def location_region_key(
    *, region: str | None, city: str | None, district: str | None
) -> str | None:
    """把单条事件地点归一到最细一级的区域键。

    层级前缀是必需的：省级 ``region:河北`` 与区县级 ``district:天津::河北``
    语义完全不同，去掉前缀会误并。
    """
    normalized_region = normalize_alias(region) if region else ""
    normalized_city = normalize_alias(city) if city else ""
    normalized_district = normalize_alias(district) if district else ""
    if normalized_district:
        return f"district:{normalized_region}:{normalized_city}:{normalized_district}"
    if normalized_city:
        return f"city:{normalized_region}:{normalized_city}"
    if normalized_region:
        return f"region:{normalized_region}"
    return None


def event_region_keys(locations: Iterable[object]) -> frozenset[str]:
    """事件全部地点的区域键集合；解析不出任何键时返回空集（不参与合并）。"""
    keys: set[str] = set()
    for location in locations:
        key = location_region_key(
            region=getattr(location, "region", None),
            city=getattr(location, "city", None),
            district=getattr(location, "district", None),
        )
        if key is not None:
            keys.add(key)
    return frozenset(keys)


# 区域键的层级序号：region < city < district，比较时只做单侧包含判断。
_KEY_LEVEL_RANK = {"region": 0, "city": 1, "district": 2}

# 解析后的区域键：(层级, 省, 市, 区县)，未使用的层级为空串。
_ParsedRegionKey = tuple[str, str, str, str]


def _parse_region_key(key: str) -> _ParsedRegionKey | None:
    """解析层级区域键；格式不符或缺少关键层级时返回 ``None``（视为无效键）。

    支持三种格式：``region:{region}``、``city:{region}:{city}``（region 可为空）、
    ``district:{region}:{city}:{district}``（region 可为空）。
    """
    parts = key.split(":")
    level = parts[0]
    if level == "region" and len(parts) == 2 and parts[1]:
        return ("region", parts[1], "", "")
    if level == "city" and len(parts) == 3 and parts[2]:
        return ("city", parts[1], parts[2], "")
    if level == "district" and len(parts) == 4 and parts[2] and parts[3]:
        return ("district", parts[1], parts[2], parts[3])
    return None


def _region_keys_intersect(left: str, right: str) -> bool:
    """两个区域键是否按层级包含视为相交。

    规则：键相同 → 相交；``region:R`` 覆盖同省的 city/district；
    city 与 district 需城市名相同，且省名不冲突。
    ``city::天津市`` 这类省级为空的键只按城市名比较，兼容直辖市的两种写法。
    """
    left_parsed = _parse_region_key(left)
    right_parsed = _parse_region_key(right)
    # 无效键不参与合并，避免格式异常的键因字符串相同而误并。
    if left_parsed is None or right_parsed is None:
        return False
    if left_parsed == right_parsed:
        return True

    # 让层级低（region）的一侧在前，统一按「粗粒度覆盖细粒度」比较。
    coarse, fine = left_parsed, right_parsed
    if _KEY_LEVEL_RANK[coarse[0]] > _KEY_LEVEL_RANK[fine[0]]:
        coarse, fine = fine, coarse
    coarse_level, coarse_region, coarse_city, _ = coarse
    _, fine_region, fine_city, _ = fine

    if coarse_level == "region":
        # 省级键只覆盖同省的下级键；下级键省级为空时无法判定，保守不合并。
        return bool(fine_region) and coarse_region == fine_region

    if coarse_level == "city":
        # city 与 city/district：城市名必须相同。
        if coarse_city != fine_city:
            return False
        if not coarse_region:
            # 省级为空的 city 键（如 city::天津市）只比较城市名。
            return True
        return bool(fine_region) and coarse_region == fine_region

    # 两侧都是 district：区县名、城市名（若都有）和省份（若都有）都要一致。
    if coarse_city and fine_city and coarse_city != fine_city:
        return False
    return not (coarse_region and fine_region) or coarse_region == fine_region


def region_keys_overlap(left: frozenset[str], right: frozenset[str]) -> bool:
    """两组区域键是否有任意一对按层级包含相交。

    仅供**供应商组**（:func:`should_merge`）使用；事件簇要求地点键完全一致，
    不要用它判断事件是否同簇。

    纯函数、对称、无副作用：任一侧为空集合时返回 ``False``（保持保守策略），
    无法解析的键按不相交处理。
    """
    if not left or not right:
        return False
    return any(
        _region_keys_intersect(left_key, right_key)
        for left_key in left
        for right_key in right
    )


def event_time_window(
    *,
    start_at: datetime | None,
    end_at: datetime | None,
    valid_until: datetime | None,
    created_at: datetime | None,
    updated_at: datetime | None,
) -> tuple[datetime, datetime] | None:
    """事件的有效展示区间；两端都无法确定时返回 ``None``（不参与合并）。

    优先用 AI 解析的事件时间，其次用事件有效期，最后回落到记录时间；结束时间早于
    开始时间时收敛为同一时刻，避免产生负区间。
    """
    start = start_at or created_at
    end = end_at or valid_until or updated_at or start
    if start is None:
        return None
    if start.tzinfo is None or (end is not None and end.tzinfo is None):
        return None
    if end is None:
        return None
    if end < start:
        end = start
    return start, end


def windows_overlap(
    left: tuple[datetime, datetime], right: tuple[datetime, datetime]
) -> bool:
    """两个闭区间是否重叠；事件级与提醒级合并共用同一判定。"""
    return left[0] <= right[1] and right[0] <= left[1]


def should_merge(left: AlertGroupMember, right: AlertGroupMember) -> bool:
    """两条提醒是否属于同一展示组：同桶 + 时间重叠 + 区域层级相交。

    这是**供应商组**口径（同供应商 + 同事件类型 + 层级包含），公告类信源常见
    「省级公告 + 市级/区县级事件」同属一次天气过程，按层级视为同区域可避免同一
    供应商被拆成多张卡。事件簇走 :func:`should_merge_event`，口径不同，不要在
    这里改成精确交集。
    """
    if left.bucket != right.bucket:
        return False
    if not left.region_keys or not right.region_keys:
        return False
    if not region_keys_overlap(left.region_keys, right.region_keys):
        return False
    return windows_overlap(
        (left.start_at, left.end_at), (right.start_at, right.end_at)
    )


def should_merge_event(
    *,
    left_event_type: str,
    left_region_keys: frozenset[str],
    left_window: tuple[datetime, datetime] | None,
    right_event_type: str,
    right_region_keys: frozenset[str],
    right_window: tuple[datetime, datetime] | None,
) -> bool:
    """两个事件是否属于同一展示簇。

    与提醒级 ``should_merge`` 的区别在于两处口径，不可互换：

    - 地区要求**地点键完全一致**（精确交集），不做层级桥接：全国冷空气公告
      （``region:全国``）、天津市气象台（``city:天津市:天津市``）与静海区气象台
      （``district:天津市:天津市:静海区``）是不同地点，各自成簇；
    - 不区分供应商：一个事件可关联多个供应商，簇仍是一个。

    事件类型相同、两侧地区键都非空且存在完全相同的键、时间窗重叠才合并；
    缺地区或时间窗无法判定时保守地不合并（各自成簇）。
    """
    if left_event_type != right_event_type:
        return False
    if not left_region_keys or not right_region_keys:
        return False
    if not (left_region_keys & right_region_keys):
        return False
    if left_window is None or right_window is None:
        return False
    return windows_overlap(left_window, right_window)


def _find(parents: list[int], index: int) -> int:
    while parents[index] != index:
        parents[index] = parents[parents[index]]
        index = parents[index]
    return index


def group_alert_members(
    members: Sequence[AlertGroupMember],
) -> list[list[AlertGroupMember]]:
    """并查集分组，保持输入顺序稳定；同供应商同类型分桶后再两两比较。

    规模受"当前提醒"数量约束（通常几十到几百条），O(n²) 足够；分桶后实际比较量
    远小于全量。
    """
    buckets: dict[tuple[int, str], list[AlertGroupMember]] = {}
    for member in members:
        buckets.setdefault(member.bucket, []).append(member)

    groups: list[list[AlertGroupMember]] = []
    for bucket in buckets.values():
        parents = list(range(len(bucket)))
        for i in range(len(bucket)):
            for j in range(i + 1, len(bucket)):
                if should_merge(bucket[i], bucket[j]):
                    root_i, root_j = _find(parents, i), _find(parents, j)
                    if root_i != root_j:
                        parents[root_j] = root_i

        collected: dict[int, list[AlertGroupMember]] = {}
        for index, member in enumerate(bucket):
            collected.setdefault(_find(parents, index), []).append(member)
        groups.extend(collected.values())
    return groups


_LEVEL_ORDER = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}


def representative(group: Sequence[AlertGroupMember]) -> AlertGroupMember:
    """组代表：等级最高（P1 最优先），同级取最近更新的一条。"""
    return min(
        group,
        key=lambda member: (
            _LEVEL_ORDER.get(member.level, len(_LEVEL_ORDER)),
            -member.updated_at.timestamp(),
        ),
    )
