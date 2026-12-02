"""分包器具结算的核对口径：原领料簿、工器具领用、结算与待办之间的换算。

规则集中在这里，服务层只负责受理动作和组织消息：
- 领用证据只认同一合同的原领料簿签字和工器具记录，相邻合同的同名器具不计入；
- 初始账簿缺失且没有可核对签收时，依据统一显示「暂无领用依据」，不能当作零领用；
- 账簿缺失但存在实收签字的，按可核对签收核算，同样不能当作零领用；
- 一张原领料签字只入账一次，重复补传不产生第二笔领用；
- 结算已生效时，补传签字进入该结算的补充核销；结算未生效时按原号回到待清；
- 返库按实际数量核减未清，未清量同步到分包待办。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.store import store

LEDGER_MODULE = "tooling_ledger"
SETTLEMENT_MODULE = "tooling_settlement"
TODO_MODULE = "subcontractor_todo"
TOOLING_MODULE = "tooling"

BASIS_MISSING = "暂无领用依据"
EFFECTIVE_STATUSES = ("零领用已核对", "未清待返", "全部返库待办结")
SETTLEMENT_ID_PREFIX = "JS"


def today() -> str:
    return date.today().isoformat()


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def next_id(rows: list[dict[str, Any]]) -> int:
    return max((to_int(row.get("id")) for row in rows), default=0) + 1


def find_by(rows: list[dict[str, Any]], field: str, value: Any) -> dict[str, Any] | None:
    return next((row for row in rows if str(row.get(field, "")) == str(value)), None)


def is_book(row: dict[str, Any]) -> bool:
    return row.get("类型") == "账簿"


def signed_entry(row: dict[str, Any]) -> bool:
    """有实收签字才算可核对签收；只登记未签收的不算依据。"""
    return not is_book(row) and bool(str(row.get("实收签字") or "").strip())


def build_account(
    contract: str,
    ledger_rows: list[dict[str, Any]] | None = None,
    tooling_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按合同编号核算领用账，绝不把其他合同的器具算进来。"""
    ledger = store.rows(LEDGER_MODULE) if ledger_rows is None else ledger_rows
    tooling = store.rows(TOOLING_MODULE) if tooling_rows is None else tooling_rows

    book = find_by(
        [row for row in ledger if is_book(row)], "合同编号", contract)
    entries = [
        row for row in ledger
        if not is_book(row)
        and str(row.get("合同编号", "")) == contract
        and row.get("status") != "已撤回"
    ]
    signed = [row for row in entries if signed_entry(row)]
    tools = [
        row for row in tooling
        if str(row.get("合同编号", "")) == contract
        and row.get("status") != "已撤回"
    ]

    book_ok = bool(book) and book.get("账簿状态") == "完整"
    signed_numbers = {str(row.get("原号", "")) for row in signed if row.get("原号")}
    # 原领料签字按签字本身计一次；没有原号的清点记录才按工器具行计。
    extra_tools = [
        row for row in tools if str(row.get("原号") or "") not in signed_numbers
    ]
    issued = sum(to_int(row.get("数量")) for row in signed) + sum(
        to_int(row.get("领用数量")) for row in extra_tools)
    returned = sum(to_int(row.get("已返数量")) for row in tools)
    unsettled = max(issued - returned, 0)
    pending_upload = [row for row in signed if row.get("补传状态") != "已补传"]
    pending_clear = [
        row for row in signed
        if row.get("补传状态") == "已补传" and row.get("状态", "待清") == "待清"
    ]

    if not book_ok and not signed:
        basis_state = "暂无领用依据"
        basis = BASIS_MISSING
    elif not book_ok:
        basis_state = "签收核对"
        basis = f"原领料簿缺失：按可核对签收 {issued} 套"
        if pending_upload:
            basis += f"，其中 {len(pending_upload)} 张签字待补传"
    else:
        basis_state = "已核对"
        basis = f"原领料簿（已核对）：{issued} 套"
        if pending_upload:
            basis += f"，其中 {len(pending_upload)} 张签字待补传"

    return {
        "contract": contract,
        "book": book,
        "book_ok": book_ok,
        "basis": basis,
        "basis_state": basis_state,
        "verified": book_ok or bool(signed),
        "ledger_entries": entries,
        "signed_entries": signed,
        "tooling_rows": tools,
        "pending_upload": pending_upload,
        "pending_clear": pending_clear,
        "issued": issued,
        "returned": returned,
        "unsettled": unsettled,
        "zero_allowed": basis_state == "已核对" and issued == 0,
    }


def apply_account(settlement: dict[str, Any], account: dict[str, Any]) -> None:
    settlement["领用依据"] = account["basis"]
    settlement["依据状态"] = account["basis_state"]
    settlement["应领数量"] = account["issued"]
    settlement["已领数量"] = account["issued"]
    settlement["已返数量"] = account["returned"]
    settlement["未清数量"] = account["unsettled"]
    settlement["待补传签字"] = len(account["pending_upload"])
    settlement["待清签字"] = len(account["pending_clear"])
    settlement["核算日期"] = today()
    settlement["异常"] = int(account["unsettled"] > account["issued"])


def sync_todo(todo_rows: list[dict[str, Any]], settlement: dict[str, Any]) -> None:
    """把结算未清量同步到分包待办；办结后保留历史行但置为已清。"""
    key = settlement.get("结算编号")
    if not key:
        return
    row = find_by(todo_rows, "关联结算编号", key)
    unsettled = to_int(settlement.get("未清数量"))
    if row is None:
        if unsettled <= 0:
            return
        todo_rows.append({
            "id": next_id(todo_rows),
            "status": "待清",
            "pending": True,
            "abnormal": False,
            "合同编号": settlement.get("合同编号", ""),
            "待办事项": "器具未清返库",
            "关联结算编号": key,
            "未清数量": unsettled,
            "登记编号": key,
            "负责人": settlement.get("负责人", ""),
            "附注": settlement.get("领用依据", ""),
        })
        return
    row["未清数量"] = unsettled
    row["status"] = "待清" if unsettled > 0 else "已清"
    row["pending"] = unsettled > 0
    row["附注"] = settlement.get("领用依据", row.get("附注", ""))


def create_settlement(
    settlement_rows: list[dict[str, Any]],
    contract: str,
    unit: str,
    actor: str,
    remark: str = "",
) -> dict[str, Any]:
    entry_id = next_id(settlement_rows)
    key = f"{SETTLEMENT_ID_PREFIX}-{entry_id:04d}"
    settlement = {
        "id": entry_id,
        "status": "待核对",
        "pending": True,
        "abnormal": False,
        "合同编号": contract,
        "分包单位": unit,
        "结算编号": key,
        "领用依据": BASIS_MISSING,
        "依据状态": "暂无领用依据",
        "应领数量": 0,
        "已领数量": 0,
        "已返数量": 0,
        "未清数量": 0,
        "待补传签字": 0,
        "登记编号": key,
        "负责人": actor,
        "附注": remark,
    }
    apply_account(settlement, build_account(contract))
    settlement_rows.append(settlement)
    return settlement


def effective_settlement(
    settlement_rows: list[dict[str, Any]], contract: str
) -> dict[str, Any] | None:
    candidates = [
        row for row in settlement_rows
        if str(row.get("合同编号", "")) == contract
        and row.get("status") in EFFECTIVE_STATUSES
    ]
    return max(candidates, key=lambda row: to_int(row.get("id")), default=None)


def write_off_reference(ledger_entry: dict[str, Any]) -> str:
    return f"MK-{to_int(ledger_entry.get('id')):04d}"


def ensure_tooling_record(
    tooling_rows: list[dict[str, Any]],
    ledger_entry: dict[str, Any],
    settlement: dict[str, Any] | None,
) -> dict[str, Any]:
    """一张原领料签字只落一条领用记录；重复补传直接复用。"""
    original = str(ledger_entry.get("原号", ""))
    existing = find_by(
        [row for row in tooling_rows if row.get("status") != "已撤回"], "原号", original)
    if existing:
        return existing
    quantity = to_int(ledger_entry.get("数量"))
    record = {
        "id": next_id(tooling_rows),
        "status": "待清",
        "pending": True,
        "abnormal": False,
        "合同编号": ledger_entry.get("合同编号", ""),
        "工具名称": ledger_entry.get("工具名称", ""),
        "规格型号": ledger_entry.get("规格型号", ""),
        "领用数量": quantity,
        "已返数量": 0,
        "未清数量": quantity,
        "归还日期": "",
        "原号": original,
        "来源": "原领料簿补报",
        "关联结算编号": settlement.get("结算编号", "") if settlement else "",
        "登记编号": original,
        "负责人": ledger_entry.get("实收签字", ""),
        "附注": "由原领料簿补传签字生成",
    }
    tooling_rows.append(record)
    return record


def mark_uploaded(ledger_entry: dict[str, Any]) -> None:
    if ledger_entry.get("补传状态") != "已补传":
        ledger_entry["补传状态"] = "已补传"
        ledger_entry["补传时间"] = today()


def attach_write_off(
    ledger_entry: dict[str, Any],
    settlement: dict[str, Any],
    ledger_rows: list[dict[str, Any]],
    tooling_rows: list[dict[str, Any]],
    todo_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """把签字挂到生效结算上，返回 (核算结果, 本次是否新挂)。"""
    fresh = False
    if not ledger_entry.get("补充核销"):
        ledger_entry["补充核销"] = write_off_reference(ledger_entry)
        fresh = True
    ledger_entry["状态"] = "已核销"
    ledger_entry["关联结算编号"] = settlement.get("结算编号", "")
    marks = [m for m in str(settlement.get("补充核销记录") or "").split(",") if m]
    if ledger_entry["补充核销"] not in marks:
        marks.append(ledger_entry["补充核销"])
    settlement["补充核销记录"] = ",".join(marks)
    account = build_account(
        str(settlement.get("合同编号", "")), ledger_rows, tooling_rows)
    apply_account(settlement, account)
    settlement["status"] = "未清待返" if to_int(settlement.get("未清数量")) > 0 else "全部返库待办结"
    settlement["pending"] = True
    sync_todo(todo_rows, settlement)
    return account, fresh


def upload_signature(
    ledger_entry: dict[str, Any],
    ledger_rows: list[dict[str, Any]],
    tooling_rows: list[dict[str, Any]],
    settlement_rows: list[dict[str, Any]],
    todo_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """库管补传签字：落一条领用记录；有生效结算则进入该结算的补充核销。

    重复补传同一张签字时，领用记录和补充核销都复用第一次的结果。
    领用记录生成为待确认（待清），返库前由分包按原号补充核销转为已确认。
    """
    contract = str(ledger_entry.get("合同编号", ""))
    recorded_before = ledger_entry.get("补传状态") == "已补传"
    mark_uploaded(ledger_entry)
    settlement = effective_settlement(settlement_rows, contract)
    record = ensure_tooling_record(tooling_rows, ledger_entry, settlement)
    result: dict[str, Any] = {
        "record": record,
        "settlement": settlement,
        "duplicate": recorded_before,
        "written_off": False,
    }
    if settlement is None:
        ledger_entry["状态"] = "待清"
        result["account"] = build_account(contract, ledger_rows, tooling_rows)
        return result
    account, fresh = attach_write_off(
        ledger_entry, settlement, ledger_rows, tooling_rows, todo_rows)
    ledger_entry["关联结算编号"] = settlement.get("结算编号", "")
    result["account"] = account
    result["written_off"] = True
    result["fresh"] = fresh
    return result


def return_tooling(
    contract: str,
    quantity: int,
    settlement_id: int | None = None,
    actor: str = "",
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """按器具对账凭据接收真实返库，先核减器具未清，再回写结算和待办。"""
    tooling_rows = store.rows(TOOLING_MODULE)
    settlement_rows = store.rows(SETTLEMENT_MODULE)
    todo_rows = store.rows(TODO_MODULE)
    settlement = (
        find_by(settlement_rows, "id", settlement_id) if settlement_id else None
    ) or effective_settlement(settlement_rows, contract)
    if settlement is None:
        return None, None, f"合同 {contract} 尚无器具对账凭据，不能接收返库"
    if settlement.get("status") not in EFFECTIVE_STATUSES:
        return None, settlement, "器具对账凭据尚未生效，不能接收返库"
    candidates = sorted(
        [
            row for row in tooling_rows
            if str(row.get("合同编号", "")) == contract
            and row.get("status") != "已撤回"
            and to_int(row.get("未清数量")) > 0
        ],
        key=lambda row: to_int(row.get("id")),
    )
    if not candidates:
        return None, settlement, (
            f"合同 {contract} 有 {to_int(settlement.get('未清数量'))} 套未清但还没有领用记录，"
            "请先按原号补充核销原领料签字"
        )
    remaining = quantity
    touched: list[dict[str, Any]] = []
    for row in candidates:
        if remaining <= 0:
            break
        take = min(to_int(row.get("未清数量")), remaining)
        row["已返数量"] = to_int(row.get("已返数量")) + take
        row["未清数量"] = to_int(row.get("未清数量")) - take
        row["归还日期"] = today()
        row["归还状态"] = "已清" if row["未清数量"] == 0 else "未清"
        remaining -= take
        touched.append(row)
    if remaining > 0:
        return None, settlement, f"返库量 {quantity} 超过待返未清量，请按实际数量重报"
    account = build_account(contract, store.rows(LEDGER_MODULE), tooling_rows)
    apply_account(settlement, account)
    settlement["status"] = "未清待返" if account["unsettled"] > 0 else "全部返库待办结"
    settlement["pending"] = True
    sync_todo(todo_rows, settlement)
    if account["unsettled"] > 0:
        message = (
            f"{actor or '库管'}按器具对账凭据接收返库 {quantity} 套；"
            f"合同 {contract} 仍有 {account['unsettled']} 套未清，已同步分包待办"
        )
    else:
        message = (
            f"{actor or '库管'}按器具对账凭据接收返库 {quantity} 套；"
            f"合同 {contract} 未清 0 套，可从原合同办结"
        )
    return touched[0] if touched else None, settlement, message
