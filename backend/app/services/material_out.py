"""余料退场领域服务：退场数量不能超过已确认进场总量，退场后联动更新材料台账。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, find_row, next_id
from app.store import store


class MaterialOutService(BaseModuleService):
    MODULE = "material_out"
    ENTITY = "余料退场"
    OPERATION_TERM = "确认退场"
    LIST_FIELDS = ["材料名称", "退场数量", "退场原因", "退场日期", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["材料名称", "退场数量", "退场原因"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认退场": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def available_quantity(self, material_name: str, out_rows=None) -> int:
        """计算某材料当前可用量：已确认进场总量 - 已确认退场总量。"""
        in_rows = store.rows("material_in")
        confirmed_in = sum(
            int(r.get("进场数量", 0))
            for r in in_rows
            if r.get("材料名称") == material_name and r.get("status") == "已确认"
        )
        out_rows = store.rows(self.MODULE) if out_rows is None else out_rows
        confirmed_out = sum(
            int(r.get("退场数量", 0))
            for r in out_rows
            if r.get("材料名称") == material_name and r.get("status") in ("已确认", "待确认")
            and r.get("id") != getattr(self, "_creating_id", None)
        )
        return confirmed_in - confirmed_out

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
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        # 入场量检查：退场量不能超过已入场量
        material_name = str(values.get("材料名称", ""))
        available = self.available_quantity(material_name, rows)
        if available <= 0:
            entry["abnormal"] = True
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
            self._creating_id = entry_id
            available = self.available_quantity(entry.get("材料名称", ""), rows)
            self._creating_id = None
            out_qty = int(entry.get("退场数量", 0) or 0)
            if out_qty > available:
                return None, f"退场量 {out_qty} 超过可用量 {available}，无法确认退场"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
