"""整改记录领域服务：整改确认前检查关联工序是否已验收，复核结果追踪整改闭环。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, find_row
from app.store import store


class RectifyService(BaseModuleService):
    MODULE = "rectify"
    ENTITY = "整改记录"
    OPERATION_TERM = "确认整改"
    LIST_FIELDS = ["整改事项", "责任班组", "整改期限", "复核结果", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["整改事项", "责任班组", "整改期限"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认整改": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def linked_inspections(self, rectify_item: str) -> list[dict[str, Any]]:
        """查找与该整改事项关联的已验收工序。"""
        return [
            row for row in store.rows("inspection")
            if rectify_item in str(row.get("工序名称", ""))
        ]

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
            linked = self.linked_inspections(str(entry.get("整改事项", "")))
            if not linked:
                return None, f"未找到「{entry.get('整改事项')}」关联的工序验收记录，无法确认"
            has_confirmed = any(r.get("status") == "已确认" for r in linked)
            if not has_confirmed:
                return None, f"关联工序「{entry.get('整改事项')}」尚未验收，先完成工序验收"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
