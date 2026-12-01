"""声明式影响规则：条件 → 档位。

引擎与工作台读同一份规则表：``when`` 既用于判定，也用于生成「条件」列，
因此页面上展示的条件不会与代码分支漂移。因子只在运行时由命中的证据生成，
不进入模型表。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

FactValue = object
Facts = Mapping[str, FactValue]
Bindings = dict[str, str]
Labels = Mapping[str, str]


def _field_label(labels: Labels, field_name: str) -> str:
    return labels.get(field_name, field_name)


@dataclass(frozen=True)
class Eq:
    """等于。``display`` 用于把内部值换成人类可读的文案。"""

    field: str
    value: str
    display: str | None = None

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        actual = facts.get(self.field)
        if actual is None or str(actual) != self.value:
            return False, {}
        return True, {self.field: self.value}

    def render(self, labels: Labels) -> str:
        return f"{_field_label(labels, self.field)} = {self.display or self.value}"


@dataclass(frozen=True)
class In:
    """属于集合。"""

    field: str
    values: tuple[str, ...]
    display_values: tuple[str, ...] | None = None

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        actual = facts.get(self.field)
        if actual is None or str(actual) not in self.values:
            return False, {}
        return True, {self.field: str(actual)}

    def render(self, labels: Labels) -> str:
        shown = self.display_values or self.values
        return f"{_field_label(labels, self.field)} ∈ {' / '.join(shown)}"


@dataclass(frozen=True)
class ContainsAny:
    """文本包含任一关键词。"""

    field: str
    words: tuple[str, ...]

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        text = str(facts.get(self.field) or "")
        hit = next((word for word in self.words if word in text), None)
        if hit is None:
            return False, {}
        return True, {self.field: hit}

    def render(self, labels: Labels) -> str:
        return f"{_field_label(labels, self.field)}含 {' / '.join(self.words)}"


@dataclass(frozen=True)
class Hit:
    """结构化事实命中某个 key。``label`` 是命中的可读证据名。"""

    field: str
    key: str
    label: str

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        hits = facts.get(self.field)
        if not isinstance(hits, (set, frozenset)) or self.key not in hits:
            return False, {}
        return True, {self.field: self.label}

    def render(self, labels: Labels) -> str:
        return f"命中 {self.label}"


@dataclass(frozen=True)
class HitAny:
    """结构化事实命中集合中的任意一个 key。"""

    field: str
    keys: tuple[str, ...]
    label: str

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        hits = facts.get(self.field)
        if not isinstance(hits, (set, frozenset)):
            return False, {}
        if not any(key in hits for key in self.keys):
            return False, {}
        return True, {self.field: self.label}

    def render(self, labels: Labels) -> str:
        return f"命中 {self.label}"


@dataclass(frozen=True)
class Empty:
    """结构化事实集合为空。"""

    field: str

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        hits = facts.get(self.field)
        return (not hits if isinstance(hits, (set, frozenset)) else True), {}

    def render(self, labels: Labels) -> str:
        return f"{_field_label(labels, self.field)}为空"


@dataclass(frozen=True)
class Truthy:
    """事实为真（布尔或非空字符串）。"""

    field: str
    display: str | None = None

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        value = facts.get(self.field)
        return bool(value), {}

    def render(self, labels: Labels) -> str:
        return self.display or _field_label(labels, self.field)


@dataclass(frozen=True)
class All:
    parts: tuple[object, ...]
    display: str | None = None

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        bindings: Bindings = {}
        for part in self.parts:
            ok, bound = part.evaluate(facts)  # type: ignore[attr-defined]
            if not ok:
                return False, {}
            bindings.update(bound)
        return True, bindings

    def render(self, labels: Labels) -> str:
        if self.display is not None:
            return self.display
        return " 且 ".join(part.render(labels) for part in self.parts)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class AnyOf:
    parts: tuple[object, ...]
    display: str | None = None

    def evaluate(self, facts: Facts) -> tuple[bool, Bindings]:
        for part in self.parts:
            ok, bound = part.evaluate(facts)  # type: ignore[attr-defined]
            if ok:
                return True, bound
        return False, {}

    def render(self, labels: Labels) -> str:
        if self.display is not None:
            return self.display
        return " 或 ".join(part.render(labels) for part in self.parts)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class ImpactRule:
    """一条影响规则：第一条命中的规则决定机制、档位与代表分。"""

    id: str
    priority: int
    when: object
    mechanism: str
    band: str
    score: int
    source: str
    factors: tuple[str, ...] = ()
    needs_review: bool = False
    review_reason: str | None = None


@dataclass(frozen=True)
class ImpactProfile:
    """一个维度（或一类事件）的完整影响规则集。"""

    key: str
    label: str
    labels: Labels
    rules: tuple[ImpactRule, ...]
    fallback: ImpactRule
    fallback_condition: str = "兜底"


def ordered_rules(profile: ImpactProfile) -> tuple[ImpactRule, ...]:
    return tuple(sorted(profile.rules, key=lambda rule: rule.priority))


def first_match(
    profile: ImpactProfile, facts: Facts
) -> tuple[ImpactRule, Bindings] | None:
    for rule in ordered_rules(profile):
        ok, bindings = rule.when.evaluate(facts)  # type: ignore[attr-defined]
        if ok:
            return rule, bindings
    return None


def render_condition(profile: ImpactProfile, rule: ImpactRule) -> str:
    return rule.when.render(profile.labels)  # type: ignore[attr-defined]


def display_rows(
    profile: ImpactProfile,
) -> tuple[tuple[str, str, str], ...]:
    """(机制, 档位, 条件)：工作台机制表的唯一数据来源。"""
    rows = [
        (rule.mechanism, rule.band, render_condition(profile, rule))
        for rule in ordered_rules(profile)
    ]
    rows.append(
        (
            profile.fallback.mechanism,
            profile.fallback.band,
            profile.fallback_condition,
        )
    )
    return tuple(rows)


__all__ = [
    "All",
    "AnyOf",
    "ContainsAny",
    "Empty",
    "Eq",
    "Hit",
    "HitAny",
    "ImpactProfile",
    "ImpactRule",
    "In",
    "Truthy",
    "display_rows",
    "first_match",
    "render_condition",
]
