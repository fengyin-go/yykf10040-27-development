"""分包管理领域服务：合同台账 + 器具结算，零领用核对与领料补报并在同一条链路。

- 结算员先在分包管理里为合同办理「器具结算」，拿到器具对账凭据；
- 凭据上的领用依据只取自同一合同的原领料簿和工器具记录，相邻合同不算；
- 初始账簿缺失且没有可核对签收时依据显示「暂无领用依据」，不能当作零领用；
- 原领料签字补传只入账一次；有生效结算时进入该结算的补充核销，否则按原号待清；
- 返库按器具对账凭据接收，未清量同步分包待办，未清归零后才能从原合同办结。
"""
from __future__ import annotations

from typing import Any

from app.services import tooling_chain as chain
from app.services.base import BaseModuleService, find_row
from app.store import SUBTASK_MODULE, store


class SubcontractorService(BaseModuleService):
    MODULE = "subcontractor"
    ENTITY = "分包管理"
    OPERATION_TERM = "确认分包"
    ACTION_HOLD = None
    LIST_FIELDS = ["分包单位", "承包范围", "进场日期", "合同编号", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["分包单位", "承包范围", "进场日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认分包": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def contract_row(self, contract: str) -> dict[str, Any] | None:
        return chain.find_by(store.rows(self.MODULE), "合同编号", contract)

    def contract_account(self, contract: str) -> dict[str, Any] | None:
        row = self.contract_row(contract)
        if row is None:
            return None
        account = chain.build_account(contract)
        settlement = chain.effective_settlement(
            store.rows(chain.SETTLEMENT_MODULE), contract)
        todo = [
            item for item in store.rows(SUBTASK_MODULE)
            if str(item.get("合同编号", "")) == contract
        ]
        return {
            "合同编号": contract,
            "分包单位": row.get("分包单位", ""),
            "合同状态": row.get("status", ""),
            "领用依据": account["basis"],
            "依据状态": account["basis_state"],
            "应领数量": account["issued"],
            "已返数量": account["returned"],
            "未清数量": account["unsettled"],
            "待补传签字": len(account["pending_upload"]),
            "单据": "器具对账凭据" if settlement else "暂无器具对账凭据",
            "结算编号": settlement.get("结算编号", "") if settlement else "",
            "结算状态": settlement.get("status", "") if settlement else "",
            "待办": [
                {"状态": item.get("status"), "未清数量": item.get("未清数量", 0)}
                for item in todo
            ],
        }

    def _open_settlement(
        self, contract: str, values: dict[str, Any],
        settlement_rows: list[dict[str, Any]],
    ) -> tuple[dict[str, Any] | None, str]:
        contract_row = self.contract_row(contract)
        if contract_row is None:
            return None, f"合同 {contract} 不在分包管理台账中，无法办理器具结算"
        if contract_row.get("status") == "已撤回":
            return None, f"合同 {contract} 已撤回，无法办理器具结算"
        existing = chain.effective_settlement(settlement_rows, contract)
        if existing is not None:
            return None, (
                f"合同 {contract} 已有生效结算 {existing.get('结算编号')}，"
                f"未清 {existing.get('未清数量')} 套，请按原号补充核销或接收返库"
            )
        account = chain.build_account(contract)
        if not account["verified"]:
            return None, (
                f"合同 {contract} 暂无领用依据（初始账簿缺失且无可核对签收），"
                "不能按零领用结算，也不生成器具对账凭据；请先由库管核对原领料簿"
            )
        settlement = chain.create_settlement(
            settlement_rows, contract, str(contract_row.get("分包单位", "")),
            str(values.get("负责人") or contract_row.get("负责人") or ""),
            str(values.get("附注") or ""),
        )
        return settlement, ""

    def _check(
        self, contract: str, settlement: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        """核对领用账：账上没有领用才能签零领用；有领用只能签未清待返。"""
        account = chain.build_account(contract)
        chain.apply_account(settlement, account)
        if not account["verified"]:
            settlement["status"] = "暂无领用依据"
            settlement["pending"] = True
            settlement["异常"] = False
            return None, (
                f"合同 {contract} 暂无领用依据（初始账簿缺失且无可核对签收），"
                "不能签零领用核对"
            )
        if account["zero_allowed"]:
            settlement["status"] = "零领用已核对"
            settlement["pending"] = False
            settlement["异常"] = False
            settlement["零领用"] = True
            settlement["办结日期"] = chain.today()
            settlement["办结方式"] = "零领用核对"
            chain.sync_todo(store.rows(chain.TODO_MODULE), settlement)
            return settlement, (
                f"合同 {contract} 已核对原领料簿，确无领用，零领用已核对；"
                f"器具对账凭据 {settlement['结算编号']} 可供库管核验"
            )
        settlement["零领用"] = False
        settlement["status"] = "未清待返"
        settlement["pending"] = True
        chain.sync_todo(store.rows(chain.TODO_MODULE), settlement)
        return settlement, (
            f"合同 {contract} 器具对账凭据 {settlement['结算编号']} 已生成："
            f"应领 {account['issued']} 套、已返 {account['returned']} 套、"
            f"未清 {account['unsettled']} 套，已同步分包待办"
        )

    def _run_action(
        self,
        entry_id: int,
        action: str,
        rows: list[dict[str, Any]],
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "办理器具结算" or action == "零领用核对":
            return self._start_settlement(entry_id, action, rows, values)
        if action == "接收返库":
            return self._receive_return(entry_id, values)
        if action == "补充核销":
            return self._supplement_write_off(entry_id, rows, values)
        if action == "办结结算":
            return self._close(entry_id, rows)
        return super()._run_action(entry_id, action, rows, values)

    def _start_settlement(
        self, entry_id: int, action: str, rows: list[dict[str, Any]],
        values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        row = find_row(rows, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(row.get("合同编号") or values.get("合同编号") or "").strip()
        if not contract:
            return None, "缺少合同编号，无法办理器具结算"
        settlement_rows = store.rows(chain.SETTLEMENT_MODULE)
        settlement, error = self._open_settlement(contract, values, settlement_rows)
        if settlement is None:
            return None, error
        checked, message = self._check(contract, settlement)
        if checked is None:
            return None, message
        row["结算编号"] = settlement["结算编号"]
        row["器具未清数量"] = settlement["未清数量"]
        return row, message

    def _receive_return(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        quantity = chain.to_int(values.get("数量"))
        if quantity <= 0:
            return None, "返库数量必须为正整数"
        row = find_row(store.rows(self.MODULE), entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(values.get("合同编号") or row.get("合同编号") or "").strip()
        if not contract:
            return None, "缺少合同编号，无法接收返库"
        settlement = chain.effective_settlement(
            store.rows(chain.SETTLEMENT_MODULE), contract)
        if settlement is None:
            return None, f"合同 {contract} 尚无器具对账凭据，不能接收返库"
        first, settlement, message = chain.return_tooling(
            contract, quantity, int(settlement["id"]),
            str(values.get("经办人") or "库管"))
        if first is None:
            return None, message
        row["器具未清数量"] = settlement.get("未清数量")
        return row, message

    def _supplement_write_off(
        self, entry_id: int, rows: list[dict[str, Any] | str], values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        row = find_row(rows, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(row.get("合同编号", ""))
        original = str(values.get("原号") or "").strip()
        if not original:
            return None, "缺少原号，无法补充核销"
        settlement = chain.effective_settlement(
            store.rows(chain.SETTLEMENT_MODULE), contract)
        if settlement is None:
            return None, f"合同 {contract} 尚无生效结算，不能补充核销"
        entry = chain.find_by(store.rows(chain.LEDGER_MODULE), "原号", original)
        if entry is None:
            return None, f"原领料签字 {original} 不在原领料簿上"
        if str(entry.get("合同编号", "")) != contract:
            return None, (
                f"原领料签字 {original} 属于合同 {entry.get('合同编号')}，"
                f"不能核到合同 {contract}"
            )
        if not chain.signed_entry(entry):
            return None, f"原领料签字 {original} 没有实收签字，不能作为核销依据"
        if entry.get("补传状态") != "已补传":
            return None, f"原领料签字 {original} 尚未补传，先由库管补传"
        account, fresh = chain.attach_write_off(
            entry, settlement, store.rows(chain.LEDGER_MODULE),
            store.rows(chain.TOOLING_MODULE), store.rows(chain.TODO_MODULE),
        )
        row["器具未清数量"] = settlement.get("未清数量")
        record = chain.ensure_tooling_record(
            store.rows(chain.TOOLING_MODULE), entry, settlement)
        record["status"] = "已确认"
        record["pending"] = False
        record["关联结算编号"] = settlement.get("结算编号", "")
        if not fresh:
            return row, (
                f"原领料签字 {original} 已在结算 {settlement['结算编号']} 补充核销"
                f"（{entry['补充核销']}），本次不重复入账；"
                f"已返 {account['returned']} 套、未清 {account['unsettled']} 套"
            )
        return row, (
            f"合同 {contract} 已按原号 {original} 补充核销 {entry.get('数量')} 套"
            f"（工器具 #{record['id']}，核销标记 {entry['补充核销']}）；"
            f"已返 {account['returned']} 套、未清 {account['unsettled']} 套，已同步分包待办"
        )

    def _close(
        self, entry_id: int, rows: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, str]:
        row = find_row(rows, entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        contract = str(row.get("合同编号", ""))
        settlement = chain.effective_settlement(
            store.rows(chain.SETTLEMENT_MODULE), contract)
        if settlement is None:
            return None, f"合同 {contract} 尚无器具对账凭据，请先办理器具结算"
        account = chain.build_account(contract)
        chain.apply_account(settlement, account)
        if not account["verified"]:
            return None, (
                f"合同 {contract} 暂无领用依据（初始账簿缺失且无可核对签收），不能办结"
            )
        if account["unsettled"] > 0:
            chain.sync_todo(store.rows(chain.TODO_MODULE), settlement)
            return None, (
                f"合同 {contract} 仍有 {account['unsettled']} 套未清，不能办结；"
                "请按器具对账凭据接收返库或补充核销"
            )
        if account["pending_clear"]:
            return None, (
                f"合同 {contract} 仍有 {len(account['pending_clear'])} 张签字未按原号补充核销，"
                "请先进入原结算补充核销"
            )
        settlement["status"] = "已办结"
        settlement["pending"] = False
        settlement["办结日期"] = chain.today()
        settlement.setdefault("办结方式", "未清归零")
        chain.sync_todo(store.rows(chain.TODO_MODULE), settlement)
        row["pending"] = False
        row["器具未清数量"] = 0
        row["附注"] = (
            f"{row.get('附注', '')}"
            f" 器具结算 {settlement['结算编号']} 已办结（{settlement['办结方式']}）"
        ).strip()
        return row, (
            f"合同 {contract} 器具结算 {settlement['结算编号']} 已办结："
            f"领用依据为「{account['basis']}」，未清 0 套"
        )

    def list_entries(self, **kwargs):
        items, total = super().list_entries(**kwargs)
        for item in items:
            account = chain.build_account(str(item.get("合同编号", "")))
            item["领用依据"] = account["basis"]
            item["器具未清数量"] = account["unsettled"]
        return items, total
