"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, *modules):
        """Open one write transaction, optionally spanning several modules.

        Callers that must update a record and a linked ledger in the same
        transaction pass all module names; any other module read through
        ``rows()`` during the block is also captured and committed, so a
        cross-ledger action stays atomic. A failed validation raises before
        the commit loop and writes nothing.
        """
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = {module: self.read(db, module) for module in modules}
            token = self.active.set((db, records))
            try:
                yield records
                for module, rows in records.items():
                    db.execute(
                        "INSERT INTO modules (name, records) VALUES (?,?) "
                        "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
                        (module, json.dumps(rows, ensure_ascii=False)),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, records = active
            if module not in records:
                records[module] = self.read(db, module)
            return records[module]
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


# 初始账簿（断网前的领料簿）与分包待办是分包管理的配套台账。
# 它们与业务模块同库同事务，模块定义里没有登记，概览不会把它们当业务模块展示。
LEDGER_MODULE = "tooling_ledger"
SUBTASK_MODULE = "subcontractor_todo"
LEDGERS = {
    # 断网前的原领料簿：HT22 缺初始账簿，HT23 账簿完整；签字都还待补传。
    LEDGER_MODULE: [
        {
            "id": 1, "status": "已核对", "pending": False, "abnormal": False,
            "类型": "账簿", "合同编号": "HT23",
            "工具名称": "原领料簿", "规格型号": "", "数量": 0, "原号": "",
            "实收签字": "库管-王强", "账簿状态": "完整",
            "登记编号": "LB-HT23", "负责人": "库管-王强",
            "附注": "相邻合同 HT23 的原领料簿，完整可核对",
        },
        {
            "id": 2, "status": "已核对", "pending": True, "abnormal": False,
            "类型": "领料签字", "合同编号": "HT23",
            "工具名称": "游标卡尺", "规格型号": "0-150mm",
            "数量": 2, "原号": "HT23-001", "实收签字": "班组长-赵磊",
            "领料点": "北料具点", "领料日期": "2026-10-13",
            "补传状态": "待补传", "补传时间": "", "关联结算编号": "",
            "补充核销": "", "登记编号": "HT23-001", "负责人": "库管-王强",
            "附注": "相邻合同的同名量具，不得计入 HT22",
        },
        {
            "id": 3, "status": "已核对", "pending": True, "abnormal": False,
            "类型": "领料签字", "合同编号": "HT23",
            "工具名称": "游标卡尺", "规格型号": "0-150mm",
            "数量": 1, "原号": "HT23-002", "实收签字": "班组长-赵磊",
            "领料点": "北料具点", "领料日期": "2026-10-20",
            "补传状态": "待补传", "补传时间": "", "关联结算编号": "",
            "补充核销": "", "登记编号": "HT23-002", "负责人": "库管-王强",
            "附注": "",
        },
        {
            "id": 4, "status": "已核对", "pending": True, "abnormal": False,
            "类型": "领料签字", "合同编号": "HT22",
            "工具名称": "游标卡尺", "规格型号": "0-150mm",
            "数量": 4, "原号": "HT22-001", "实收签字": "接手人-陈立",
            "领料点": "西料具点", "领料日期": "2026-11-26",
            "补传状态": "待补传", "补传时间": "", "关联结算编号": "",
            "补充核销": "", "登记编号": "HT22-001", "负责人": "库管-王强",
            "附注": "断网前发出 4 套量具，接手人已在原领料簿实收签字；仓库清点页尚无这四套",
        },
    ],
    SUBTASK_MODULE: [],
}
SEED_ROWS.update(LEDGERS)

store = Store()
