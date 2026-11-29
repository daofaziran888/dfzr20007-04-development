"""预警事件领域服务：签发必须依据区间判定回执，并冻结当时的依据。"""
from __future__ import annotations

from typing import Any

from app import ph_interval
from app.ph_interval import receipt_registry
from app.services.base import BaseModuleService
from app.store import store


class AlertEventService(BaseModuleService):
    MODULE = "alert_event"
    ENTITY = "预警通知"
    OPERATION_TERM = "签发预警"
    LIST_FIELDS = [
        "超标指标", "实测数值", "所属水域", "河段", "触发时刻", "下限", "上限",
        "规则版号", "区间判定回执", "检测记录", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["超标指标", "实测数值", "所属水域"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"签发预警": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if not str(action).strip():
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 签发 = 认领一张区间判定回执。回执不在，事件不能进入已确认。
        if action == self.OPERATION_TERM:
            if entry.get("区间判定回执"):
                return None, "该预警事件已认领区间判定回执，请勿重复签发"
            receipt_id = entry.get("_pending_receipt_id")
            if not receipt_id:
                return None, "缺少区间判定回执，无法签发预警"
            receipt = receipt_registry.get(str(receipt_id))
            if receipt is None:
                return None, f"区间判定回执 {receipt_id} 不存在"
            verification = ph_interval.verify_receipt(receipt, store.rows("alert_rule"))
            if not verification["有效"]:
                return None, "区间判定回执无效：" + "；".join(verification["核验说明"])
            if not verification["具备签发资格"]:
                return None, "区间判定回执不具备签发资格：" + "；".join(verification["核验说明"])
            self._claim_receipt(entry, receipt)

        return super().run_action(entry_id, action)

    def _claim_receipt(self, entry: dict[str, Any], receipt: dict[str, Any]) -> None:
        entry["区间判定回执"] = receipt["回执编号"]
        entry["河段"] = receipt["河段"]
        entry["下限"] = receipt["下限"]
        entry["上限"] = receipt["上限"]
        entry["规则版号"] = receipt["规则版号"]
        entry["检测记录"] = receipt["检测记录"]
        entry["实测数值"] = str(receipt["实测数值"])
        entry["超标指标"] = receipt["指标名称"]
        entry.pop("_pending_receipt_id", None)

    def create_from_receipt(
        self, receipt: dict[str, Any], *, operator: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """把一张"已判定超标"的回执认领成待签发事件。"""
        verification = ph_interval.verify_receipt(receipt, store.rows("alert_rule"))
        if not verification["有效"]:
            return None, "区间判定回执无效：" + "；".join(verification["核验说明"])
        if not verification["具备签发资格"]:
            return None, "区间判定回执不具备签发资格：" + "；".join(verification["核验说明"])

        quality = store.find("water_quality", int(receipt.get("检测记录") or 0))
        rows = store.rows(self.MODULE)
        event_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        event = {
            "id": event_id,
            "status": "待确认",
            "pending": True,
            "abnormal": True,
            "超标指标": receipt["指标名称"],
            "实测数值": str(receipt["实测数值"]),
            "所属水域": quality.get("所属水域", "未知") if quality else "未知",
            "河段": receipt["河段"],
            "触发时刻": receipt["判定时刻"],
            "下限": receipt["下限"],
            "上限": receipt["上限"],
            "规则版号": receipt["规则版号"],
            "区间判定回执": "",
            "检测记录": receipt["检测记录"],
            "登记编号": f"ALER-{event_id:04d}",
            "负责人": operator or (quality or {}).get("负责人", "系统自动"),
            "生效版本": "v1",
            "备注说明": (
                f"由区间判定回执{receipt['回执编号']}认领：pH实测"
                f"{receipt['实测数值']}，区间{receipt['下限']}–{receipt['上限']}"
            ),
            "_pending_receipt_id": receipt["回执编号"],
        }
        rows.append(event)
        return event, f"已按回执{receipt['回执编号']}生成待签发预警事件"
