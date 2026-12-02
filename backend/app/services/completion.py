"""竣工移交领域服务：交付前汇总全项目验收状态。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, find_row
from app.store import store


class CompletionService(BaseModuleService):
    MODULE = "completion"
    ENTITY = "竣工移交"
    OPERATION_TERM = "确认移交"
    LIST_FIELDS = ["移交项目", "移交日期", "接收单位", "移交状态", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["移交项目", "移交日期", "接收单位"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认移交": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def project_summary(self) -> dict[str, Any]:
        """汇总全项目各模块状态。"""
        modules = [
            ("inspection", "工序验收"), ("test_report", "检测报告"),
            ("change_order", "变更签证"), ("rectify", "整改记录"),
            ("concrete", "砼浇筑"), ("rebar", "钢筋验收"),
        ]
        items = []
        for mod_key, mod_name in modules:
            rows = store.rows(mod_key)
            total = len(rows)
            confirmed = sum(1 for r in rows if r.get("status") == "已确认")
            abnormal = sum(1 for r in rows if r.get("abnormal"))
            items.append({
                "module": mod_name, "total": total,
                "confirmed": confirmed, "abnormal": abnormal,
                "ready": total > 0 and abnormal == 0 and confirmed == total,
            })
        all_ready = all(item["ready"] for item in items if item["total"] > 0)
        return {
            "items": items,
            "all_ready": all_ready,
            "message": "全部验收通过，可移交" if all_ready
            else "存在异常或未完成项，暂不可移交",
        }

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
            summary = self.project_summary()
            if not summary["all_ready"]:
                return None, summary["message"]
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
