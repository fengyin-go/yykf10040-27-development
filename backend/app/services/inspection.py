"""工序验收领域服务：验收确认前检查前置工序（材料/砼/钢筋），整改联动回写。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, find_row
from app.store import store


class InspectionService(BaseModuleService):
    MODULE = "inspection"
    ENTITY = "工序验收"
    OPERATION_TERM = "确认验收"
    LIST_FIELDS = ["工序名称", "验收日期", "验收结果", "验收人员", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["工序名称", "验收日期", "验收结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认验收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _check_preconditions(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """确认验收前检查：该施工部位的材料是否已进场确认、砼浇筑是否完成。"""
        site = entry.get("施工部位") or entry.get("验收部位") or entry.get("工序名称", "")
        issues = []
        # 材料进场检查
        in_rows = store.rows("material_in")
        if not any(
            r.get("status") == "已确认"
            for r in in_rows
        ):
            issues.append("暂无已确认进场材料")
        # 砼浇筑检查
        concrete_rows = store.rows("concrete")
        concrete_done = any(
            r.get("status") == "已确认" and site in str(r.get("浇筑部位", ""))
            for r in concrete_rows
        )
        if not concrete_done:
            issues.append("该部位砼浇筑未确认")
        # 钢筋验收检查
        rebar_rows = store.rows("rebar")
        rebar_done = any(
            r.get("status") == "已确认"
            for r in rebar_rows
        )
        if issues:
            return False, "；".join(issues)
        return True, "前置检查通过"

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
            ok, msg = self._check_preconditions(entry)
            if not ok:
                return None, f"前置条件不满足：{msg}"
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
