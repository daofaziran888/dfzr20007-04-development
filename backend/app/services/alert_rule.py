"""预警规则领域服务：pH 规则按河段和生效时段维护上下限，并保证区间唯一。"""
from __future__ import annotations

from typing import Any

from app import ph_interval
from app.services.base import BaseModuleService
from app.store import store


class AlertRuleService(BaseModuleService):
    MODULE = "alert_rule"
    ENTITY = "规则配置"
    OPERATION_TERM = "配置规则"
    LIST_FIELDS = [
        "指标名称", "河段", "下限", "上限", "预警阈值", "生效起始", "生效截止",
        "规则版号", "触发等级", "通知对象", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["指标名称", "预警阈值", "触发等级"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"配置规则": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    # ---- pH 区间的版本与唯一性 ------------------------------------------

    def _next_version(self, section: str) -> str:
        """生成该河段下一个未被占用的规则版号（草稿也占号，避免撞版）。"""
        prefix = f"PH-{section}-v"
        numbers = []
        for row in store.rows(self.MODULE):
            version = str(row.get("规则版号", ""))
            if not version.startswith(prefix):
                continue
            suffix = version[len(prefix):]
            if suffix.isdigit():
                numbers.append(int(suffix))
        return f"{prefix}{max(numbers, default=0) + 1}"

    def _overlap_error(self, rule: dict[str, Any]) -> str | None:
        overlapping = ph_interval.find_overlapping_rules(store.rows(self.MODULE), rule)
        if not overlapping:
            return None
        other = overlapping[0]
        return (
            f"河段「{ph_interval.rule_section(rule)}」在"
            f"{rule.get('生效起始')} 至 {rule.get('生效截止') or '长期'} 已有生效区间"
            f"（规则{other.get('id')} / {ph_interval.rule_version(other)}），"
            "同一时间同一河段只能有一套生效区间"
        )

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        if str(values.get("指标名称", "")).strip() != ph_interval.PH_INDICATOR:
            return super().create_entry(values)

        normalized, errors = ph_interval.normalize_interval_values(values)
        if errors:
            return None, errors

        # pH 规则以草稿入册，确认时才校验生效时段是否与他人重叠。
        normalized["规则版号"] = (
            str(values.get("规则版号") or "").strip()
            or self._next_version(normalized["河段"])
        )
        normalized["登记编号"] = values.get("登记编号")
        return super().create_entry(normalized)

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if ph_interval.rule_is_ph(entry) and target == "已确认":
            errors = ph_interval.validate_rule_interval(entry)
            if errors:
                return None, "；".join(errors)
            overlap_error = self._overlap_error(entry)
            if overlap_error:
                return None, overlap_error

        return super().run_action(entry_id, action)

    # ---- 版本切换 --------------------------------------------------------

    def switch_interval(
        self,
        section: str,
        lower: Any,
        upper: Any,
        effective_at: Any,
        *,
        level: str | None = None,
        notify: str | None = None,
        operator: str | None = None,
        remark: str | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
        """在交界时点把某河段的 pH 区间切换到新版本。

        旧版本在交界时点截止（左闭右开），新版本从同一时刻起生效，
        整个过程不留生效空档，也不会出现两套区间并存。
        """
        start = ph_interval.parse_time(effective_at)
        if start is None:
            return None, None, "生效起始格式应为 YYYY-MM-DD HH:MM:SS"

        section = str(section or "").strip()
        current = ph_interval.find_effective_ph_rule(store.rows(self.MODULE), section, start)
        values = {
            "指标名称": ph_interval.PH_INDICATOR,
            "河段": section,
            "下限": lower,
            "上限": upper,
            "生效起始": ph_interval.format_time(start),
            "生效截止": "",
            "触发等级": level or (current.get("触发等级") if current else "黄色预警"),
            "通知对象": notify or (current.get("通知对象") if current else ""),
            "负责人": operator or (current.get("负责人") if current else ""),
            "生效版本": "v1",
            "备注说明": remark or f"{section} pH 区间切换",
        }
        normalized, errors = ph_interval.normalize_interval_values(values)
        if errors:
            return None, None, "；".join(errors)

        # 交界时点之前生效的区间在 start 截止；再之前的版本早已截止，不受影响。
        # 唯一性校验按"旧区间 [起, start) + 新区间 [start, ∞)"做首尾相接比较，
        # 因此切换本身不会被误判为重叠。
        previous: dict[str, Any] | None = None
        if current is not None:
            previous_snapshot = dict(current)
            previous_snapshot["生效截止"] = ph_interval.format_time(start)
            candidate_snapshot = {
                **normalized,
                "id": -1,
                "status": "已确认",
                "生效起始": normalized["生效起始"],
                "生效截止": "",
            }
            if not ph_interval.intervals_overlap(previous_snapshot, candidate_snapshot):
                previous = current
            else:
                return None, None, "新旧区间在交界时点发生重叠，请检查生效起始"

        normalized["规则版号"] = self._next_version(section)
        normalized["登记编号"] = f"ALER-{max((int(r.get('id', 0)) for r in store.rows(self.MODULE)), default=0) + 1:04d}"
        new_rule, missing = super().create_entry(normalized)
        if new_rule is None:
            return None, None, f"缺少必填字段：{'、'.join(missing)}"
        new_rule["status"] = "已确认"
        new_rule["pending"] = False

        if previous is not None:
            previous["生效截止"] = ph_interval.format_time(start)
            previous["备注说明"] = (
                f"{previous.get('备注说明', '')}；{ph_interval.format_time(start)} 起由 "
                f"{new_rule.get('规则版号')} 接替"
            ).strip("；")

        return previous, new_rule, (
            f"{section} pH 区间已切换为 {normalized['下限']}–{normalized['上限']}，"
            f"自 {normalized['生效起始']} 生效（{normalized['规则版号']}）"
        )

    def effective_rule(self, section: str, at: Any = None) -> dict[str, Any] | None:
        moment = ph_interval.parse_time(at) if at else None
        from datetime import datetime
        return ph_interval.find_effective_ph_rule(
            store.rows(self.MODULE), section, moment or datetime.now()
        )
