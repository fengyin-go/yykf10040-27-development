"""分包待办领域服务：结算未清量在这里排班，返库归零后自动转已清。"""
from __future__ import annotations

from typing import Any

from app.services import tooling_chain as chain
from app.services.base import BaseModuleService, find_row, next_id
from app.store import store


class SubcontractorTodoService(BaseModuleService):
    MODULE = chain.TODO_MODULE
    ENTITY = "分包待办"
    OPERATION_TERM = "确认待办"
    LIST_FIELDS = ["合同编号", "待办事项", "关联结算编号", "未清数量", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["合同编号", "待办事项"]
    STATUS_ORDER = ["待清", "已清", "已关闭"]
    ACTION_RULES = {"确认待办": "已清", "关闭待办": "已关闭"}
    NEGATIVE_ACTIONS = []

    def _run_action(
        self,
        entry_id: int,
        action: str,
        rows: list[dict[str, Any]],
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        row = find_row(rows, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        contract = str(row.get("合同编号", ""))
        remaining = chain.build_account(contract)["unsettled"]
        if remaining > 0:
            return None, (
                f"待办对应合同 {contract} 仍有 {remaining} 套未清，不能{action}；"
                "请先按器具对账凭据接收返库"
            )
        row["未清数量"] = 0
        row["status"] = "已清" if action == "确认待办" else "已关闭"
        row["pending"] = False
        return row, f"{self.ENTITY}已{action}"

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        for item in items:
            contract = str(item.get("合同编号", ""))
            account = chain.build_account(contract)
            item["未清数量"] = account["unsettled"]
            item["status"] = "待清" if account["unsettled"] > 0 else "已清"
            item["pending"] = account["unsettled"] > 0
        return items, total
