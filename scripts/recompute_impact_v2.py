"""按规则引擎 v2 重算当前有效提醒（默认 dry-run，不写库）。

用途
    旧提醒的 `risk_alerts.score_detail` 是 v1 五项加法。本脚本用事件类型、
    匹配方式与代表信号重新走 `impact_for` + `resolve_level_v2`，输出新旧等级
    与分数对照；确认后再 `--apply` 写回。

边界
    - 只处理 `status='current'` 的提醒；legacy 提醒跳过。
    - 不重新调用 AI、不重新匹配供应商、不改事件与信号。
    - 找不到维度或代表信号时跳过并计入汇总，不猜测等级。
    - 强制规则按维度当前配置生效；命中时等级由规则决定、impact 记 100。
    - 不打印 .env、连接串或任何密钥。

运行方式（容器内，app 包已随镜像安装）
    docker compose cp scripts/recompute_impact_v2.py app:/tmp/recompute.py
    docker compose exec -T app python /tmp/recompute.py
    docker compose exec -T app python /tmp/recompute.py --apply

退出码
    0：dry-run 完成，或 apply 全部成功；
    1：存在被跳过的提醒（缺少维度/信号）；
    2：命令行参数错误（argparse 默认行为）。
"""

from __future__ import annotations

import argparse
from collections import Counter

from app.database import SessionLocal
from app.risks.engine.recompute import recompute_current_alerts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按规则引擎 v2 重算当前有效提醒（默认 dry-run）"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="写回 risk_alerts.level / score / score_detail；缺省只计算",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="最多处理 N 条提醒（用于抽样验证）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        raise SystemExit("--limit 必须是正整数")

    with SessionLocal() as session:
        results = recompute_current_alerts(
            session, apply=args.apply, limit=args.limit
        )

    before = Counter(result.old_level for result in results)
    after = Counter(result.new_level for result in results)
    skipped = [result for result in results if result.skipped_reason]

    for result in results:
        suffix = (
            f" 跳过：{result.skipped_reason}"
            if result.skipped_reason
            else f" {result.dimension} {result.impact_source}"
        )
        print(
            f"alert {result.alert_id}: "
            f"{result.old_level}/{result.old_score} -> "
            f"{result.new_level}/{result.new_score}{suffix}"
        )

    print("")
    print(
        "等级分布："
        + " · ".join(
            f"{level} {before.get(level, 0)}→{after.get(level, 0)}"
            for level in ("P1", "P2", "P3", "P4")
        )
    )
    print(f"共 {len(results)} 条，跳过 {len(skipped)} 条")
    if args.apply:
        print("已写回 risk_alerts（level / score / score_detail）")
    else:
        print("dry-run：未写库；确认后加 --apply")

    return 1 if skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())
