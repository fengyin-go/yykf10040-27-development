"""工器具领用领域服务：领用凭器具对账凭据接收真实返库，未清量同步分包待办。"""
from __future__ import annotations

from typing import Any

from app.services import tooling_chain as chain
from app.services.base import BaseModuleService, find_row
from app.store import SUBTASK_MODULE, store


class ToolingService(BaseModuleService):
    MODULE = "tooling"
    ENTITY = "工器具"
    OPERATION_TERM = "确认领用"
    ACTION_HOLD = None
    LIST_FIELDS = ["工具名称", "规格型号", "领用数量", "归还日期", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["工具名称", "规格型号", "领用数量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认领用": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any], rows):
        entry, missing = super()._create_entry(values, rows)
        if entry is None:
            return entry, missing
        quantity = chain.to_int(values.get("领用数量"))
        entry["合同编号"] = values.get("合同编号") or ""
        entry["已返数量"] = 0
        entry["未清数量"] = quantity
        entry["归还状态"] = "未清" if quantity > 0 else "已清"
        entry["原号"] = values.get("原号") or ""
        return entry, missing

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        for item in items:
            item["已返数量"] = chain.to_int(item.get("已返数量"))
            item["未清数量"] = chain.to_int(item.get("未清数量"))
        return items, total

    def _run_action(
        self,
        entry_id: int,
        action: str,
        rows: list[dict[str, Any]],
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action != "接收返库":
            return self._confirm(entry_id, action, rows, values)
        entry = find_row(rows, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(entry.get("合同编号", ""))
        if not contract:
            return None, "该领用记录没有合同编号，无法凭器具对账凭据返库"
        _, settlement, message = chain.return_tooling(
            contract, chain.to_int(values.get("数量")), int(entry["id"]),
            str(values.get("经办人") or "库管"))
        if settlement is not None:
            entry["已返数量"] = chain.to_int(entry.get("已返数量"))
            entry["未清数量"] = chain.to_int(entry.get("未清数量"))
        if message.startswith("返库量") or "尚无" in message:
            return None, message
        return entry, message

    def _confirm(
        self, entry_id: int, action: str, rows: list[dict[str, Any]],
        values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        entry = find_row(rows, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        contract = str(entry.get("合同编号", ""))
        if target == "已确认" and contract:
            settlement = chain.effective_settlement(
                store.rows(chain.SETTLEMENT_MODULE), contract)
            if settlement is None:
                return None, (
                    f"合同 {contract} 尚无器具对账凭据，领用不能确认；"
                    "请先在分包管理办理器具结算"
                )
        if target == "已确认":
            entry["已返数量"] = chain.to_int(entry.get("已返数量"))
            entry["未清数量"] = (
                chain.to_int(entry.get("未清数量", entry.get("领用数量")))
                - chain.to_int(entry.get("已返数量"))
            )
            entry["归还状态"] = "已清" if entry["未清数量"] == 0 else "未清"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def unsettled_summary(self) -> dict[str, Any]:
        rows = [row for row in store.rows(self.MODULE)
                if chain.to_int(row.get("未清数量")) > 0]
        return {
            "count": len(rows),
            "quantity": sum(chain.to_int(row.get("未清数量")) for row in rows),
            "todo": [
                row for row in store.rows(SUBTASK_MODULE) if row.get("status") == "待清"
            ],
        }
