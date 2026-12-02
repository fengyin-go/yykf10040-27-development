"""器具结算领域服务：结算员在分包办理的器具对账凭据，供库管与分包共同核对。"""
from __future__ import annotations

from typing import Any

from app.services import tooling_chain as chain
from app.services.base import BaseModuleService, find_row, next_id
from app.store import SUBTASK_MODULE, store


class ToolingSettlementService(BaseModuleService):
    MODULE = chain.SETTLEMENT_MODULE
    ENTITY = "器具结算"
    OPERATION_TERM = "确认结算"
    LIST_FIELDS = [
        "合同编号", "分包单位", "结算编号", "领用依据", "应领数量",
        "已返数量", "未清数量", "待补传签字", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["合同编号"]
    STATUS_ORDER = ["待核对", "暂无领用依据", "零领用已核对", "未清待返", "全部返库待办结", "已办结", "已撤回"]
    ACTION_RULES = {"确认结算": "待核对", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any], rows: list[dict[str, Any]]):
        contract = str(values.get("合同编号") or "").strip()
        if not contract:
            return None, ["合同编号"]
        if chain.effective_settlement(rows, contract) is not None:
            return None, ["合同编号（该合同已有生效结算）"]
        settlement = chain.create_settlement(
            rows, contract, str(values.get("分包单位") or ""),
            str(values.get("负责人") or ""), str(values.get("附注") or ""))
        return settlement, []

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        for item in items:
            account = chain.build_account(str(item.get("合同编号", "")))
            item["领用依据"] = account["basis"]
            item["已返数量"] = account["returned"]
            item["未清数量"] = account["unsettled"]
            item["待补传签字"] = len(account["pending_upload"])
        return items, total

    def _run_action(
        self,
        entry_id: int,
        action: str,
        rows: list[dict[str, Any]],
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        settlement = find_row(rows, entry_id)
        if settlement is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(settlement.get("合同编号", ""))
        if action == "核对领用依据":
            account = chain.build_account(contract)
            chain.apply_account(settlement, account)
            if not account["verified"]:
                settlement["status"] = "暂无领用依据"
                settlement["pending"] = True
                return settlement, f"合同 {contract} 暂无领用依据（初始账簿缺失或未核对）"
            settlement["status"] = "零领用已核对" if account["issued"] == 0 else "未清待返"
            settlement["pending"] = account["unsettled"] > 0
            chain.sync_todo(store.rows(chain.TODO_MODULE), settlement)
            return settlement, f"合同 {contract} 已核对领用依据：{account['basis']}"
        if action == "接收返库":
            quantity = chain.to_int(values.get("数量"))
            if quantity <= 0:
                return None, "返库数量必须为正整数"
            _, settlement, message = chain.return_tooling(
                contract, quantity, int(settlement["id"]),
                str(values.get("经办人") or "库管"))
            if settlement is None:
                return None, message
            return settlement, message
        if action == "撤回记录":
            settlement["status"] = "已撤回"
            settlement["pending"] = False
            settlement["abnormal"] = True
            return settlement, f"{self.ENTITY}已撤回"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
