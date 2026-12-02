"""原领料簿领域服务：库管补传断网前的原领料签字，签字只入账一次。"""
from __future__ import annotations

from typing import Any

from app.services import tooling_chain as chain
from app.services.base import BaseModuleService, find_row, next_id
from app.store import SUBTASK_MODULE, store


class ToolingLedgerService(BaseModuleService):
    MODULE = chain.LEDGER_MODULE
    ENTITY = "原领料簿"
    OPERATION_TERM = "补传签字"
    LIST_FIELDS = ["合同编号", "工具名称", "规格型号", "数量", "原号", "实收签字", "补传状态"]
    REQUIRED_FIELDS = ["合同编号", "原号"]
    STATUS_ORDER = ["待补传", "已补传", "已核销", "已撤回"]
    ACTION_RULES = {"补传签字": "已补传", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any], rows: list[dict[str, Any]]):
        kind = str(values.get("类型") or "领料签字").strip()
        if kind == "账簿":
            contract = str(values.get("合同编号") or "").strip()
            if not contract:
                return None, ["合同编号"]
            if any(row.get("类型") == "账簿" and row.get("合同编号") == contract
                   for row in rows):
                return None, ["合同编号（该合同已有初始账簿）"]
            book = {
                "id": next_id(rows),
                "status": "已核对",
                "pending": False,
                "abnormal": False,
                "类型": "账簿",
                "合同编号": contract,
                "工具名称": "原领料簿",
                "规格型号": "",
                "数量": 0,
                "原号": "",
                "实收签字": str(values.get("实收签字") or ""),
                "账簿状态": str(values.get("账簿状态") or "完整"),
                "登记编号": values.get("登记编号") or f"LB-{contract}",
                "负责人": str(values.get("负责人") or ""),
                "附注": str(values.get("附注") or ""),
            }
            rows.append(book)
            for row in chain.build_account(contract)["ledger_entries"]:
                chain.mark_uploaded(row)
            return book, []

        original = str(values.get("原号") or "").strip()
        contract = str(values.get("合同编号") or "").strip()
        if not original:
            return None, ["原号"]
        if not contract:
            return None, ["合同编号"]
        existing = chain.find_by(rows, "原号", original)
        if existing is not None:
            # 同一张原领料签字重复补传：不新增、不让领用量翻倍。
            return existing, []
        entry = {
            "id": next_id(rows),
            "status": "已补传",
            "pending": False,
            "abnormal": False,
            "类型": "领料签字",
            "合同编号": contract,
            "工具名称": str(values.get("工具名称") or ""),
            "规格型号": str(values.get("规格型号") or ""),
            "数量": chain.to_int(values.get("数量")),
            "原号": original,
            "实收签字": str(values.get("实收签字") or ""),
            "领料点": str(values.get("领料点") or ""),
            "领料日期": str(values.get("领料日期") or ""),
            "补传状态": "待补传",
            "补传时间": "",
            "关联结算编号": "",
            "补充核销": "",
            "登记编号": original,
            "负责人": str(values.get("负责人") or ""),
            "附注": str(values.get("附注") or ""),
        }
        rows.append(entry)
        # 补传立刻落一条同合同的领用记录；已有生效结算时进入该结算的补充核销。
        chain.upload_signature(
            entry, rows, store.rows(chain.TOOLING_MODULE),
            store.rows(chain.SETTLEMENT_MODULE), store.rows(SUBTASK_MODULE))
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
        if action == "补传签字":
            contract = str(entry.get("合同编号", ""))
            result = chain.upload_signature(
                entry, rows, store.rows(chain.TOOLING_MODULE),
                store.rows(chain.SETTLEMENT_MODULE), store.rows(SUBTASK_MODULE))
            record = result["record"]
            settlement = result["settlement"]
            if settlement is None:
                return entry, (
                    f"原领料签字 {entry.get('原号')} 已补传，领用记录（工器具 #{record['id']}）"
                    f"按原号只入账一次；合同 {contract} 尚无生效结算，记录按原号回到待清"
                )
            if result["account"]["unsettled"] > 0:
                return entry, (
                    f"原领料签字 {entry.get('原号')} 已补传并进入结算 "
                    f"{settlement['结算编号']} 的补充核销（{entry.get('补充核销')}）；"
                    f"合同 {contract} 仍有 {result['account']['unsettled']} 套未清，已同步分包待办"
                )
            return entry, (
                f"原领料签字 {entry.get('原号')} 已补传并进入结算 "
                f"{settlement['结算编号']} 的补充核销（{entry.get('补充核销')}）；"
                f"合同 {contract} 未清 0 套"
            )
        if action == "撤回记录":
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = True
            return entry, f"{self.ENTITY}已撤回"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        for item in items:
            item.setdefault("补传状态", "已核对" if item.get("类型") == "账簿" else "待补传")
        return items, total
