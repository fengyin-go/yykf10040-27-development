"""节点计划领域服务：实际日期变更后自动计算偏差天数，偏差影响关联工序状态。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, find_row, next_id
from app.store import store


class MilestoneService(BaseModuleService):
    MODULE = "milestone"
    ENTITY = "节点计划"
    OPERATION_TERM = "确认节点"
    LIST_FIELDS = ["节点名称", "计划日期", "实际日期", "偏差天数", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["节点名称", "计划日期", "实际日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认节点": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _calc_deviation(self, planned: str, actual: str) -> int:
        """简易日期偏差计算：字符串格式 YYYY-MM-DD。"""
        try:
            from datetime import date
            p = date.fromisoformat(planned)
            a = date.fromisoformat(actual)
            return (a - p).days
        except (ValueError, TypeError):
            return 0

    def _create_entry(
        self, values: dict[str, Any], rows: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        entry = {"id": next_id(rows)}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["偏差天数"] = self._calc_deviation(
            str(values.get("计划日期", "")), str(values.get("实际日期", ""))
        )
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = int(entry.get("偏差天数", 0)) > 0
        rows.append(entry)
        return entry, []

    def _run_action(
        self,
        entry_id: int,
        action: str,
        rows: list[dict[str, Any]],
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = find_row(rows, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认":
            deviation = self._calc_deviation(
                str(entry.get("计划日期", "")), str(entry.get("实际日期", ""))
            )
            entry["偏差天数"] = deviation
            entry["abnormal"] = deviation > 0
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        return entry, f"{self.ENTITY}已{action}"
