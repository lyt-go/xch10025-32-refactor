"""跨资源动作的统一存储边界。

所有领域读写都在 :meth:`Store.transaction` 打开的单个 SQLite 事务里完成：
事务持有涉及模块的快照，校验读到的是同一份快照，提交时一次性落盘。
连接在提交前中断（回滚/关闭）不会留下任何资源数据，也就不会出现
“物种一侧已改、设备端读不到”或反过来的半成品状态。

除模块记录表外，本层还持有三类只追加/可追踪的持久数据：

- ``action_journal``：动作层的原执行结果（成功/拒绝、原消息、校验名册、请求号）；
- ``prep_order``：设备确认部署前的准备单与现场资料；
- ``recycling_check``：凭存档拒绝领取的设备回收核查。
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from app.seed import SEED_ROWS


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # (连接, {模块: 快照列表})；事务内的所有读取都经由该上下文。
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
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS action_journal (
                    request_no TEXT PRIMARY KEY,
                    module TEXT NOT NULL,
                    entry_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    message TEXT NOT NULL,
                    entry TEXT,
                    roster TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS prep_order (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id INTEGER NOT NULL,
                    device_code TEXT NOT NULL,
                    title TEXT NOT NULL,
                    materials TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS recycling_check (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_no TEXT NOT NULL,
                    device_id INTEGER NOT NULL,
                    device_code TEXT NOT NULL,
                    species TEXT NOT NULL,
                    status TEXT NOT NULL,
                    evidence TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(request_no, device_id)
                )
                """
            )
            self._seed_prep_orders(db)

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    # ── 事务边界 ──
    @contextmanager
    def transaction(self, *modules: str) -> Iterator[None]:
        """打开一个可跨模块的即时事务，退出 with 块时统一提交；异常则回滚。"""
        conn = self.connect()
        conn.execute("BEGIN IMMEDIATE")
        snapshots = {module: self._read(conn, module) for module in modules}
        token = self.active.set((conn, snapshots))
        try:
            yield
        except BaseException:
            conn.rollback()
            raise
        else:
            for module, records in snapshots.items():
                conn.execute(
                    "UPDATE modules SET records=? WHERE name=?",
                    (json.dumps(records, ensure_ascii=False), module),
                )
            conn.commit()
        finally:
            self.active.reset(token)
            conn.close()

    @contextmanager
    def edit(self, module: str) -> Iterator[None]:
        """单模块事务的兼容入口，内部走统一的跨模块事务边界。"""
        with self.transaction(module):
            yield

    def _txn_conn(self) -> sqlite3.Connection:
        active = self.active.get()
        if active is None:
            raise RuntimeError("该操作必须在 store.transaction 事务内执行")
        return active[0]

    @staticmethod
    def _read(db: sqlite3.Connection, module: str) -> list[dict[str, Any]]:
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self) -> list[str]:
        return sorted(SEED_ROWS)

    def rows(self, module: str) -> list[dict[str, Any]]:
        """事务内返回本事务持有的快照；事务外返回已提交的最新数据。"""
        active = self.active.get()
        if active is not None:
            conn, snapshots = active
            if module in snapshots:
                return snapshots[module]
            return self._read(conn, module)
        with closing(self.connect()) as db:
            return self._read(db, module)

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    # ── 动作执行结果台账 ──
    def journal_put(
        self,
        *,
        request_no: str,
        module: str,
        entry_id: int,
        action: str,
        outcome: str,
        message: str,
        entry: dict[str, Any] | None,
        roster: list[dict[str, Any]] | None,
    ) -> None:
        self._txn_conn().execute(
            """
            INSERT INTO action_journal
                (request_no, module, entry_id, action, outcome, message, entry, roster, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                request_no,
                module,
                entry_id,
                action,
                outcome,
                message,
                json.dumps(entry, ensure_ascii=False) if entry is not None else None,
                json.dumps(roster or [], ensure_ascii=False),
                _now(),
            ),
        )

    def journal_get(self, request_no: str) -> dict[str, Any] | None:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            row = conn.execute(
                "SELECT request_no, module, entry_id, action, outcome, message, entry, roster, created_at"
                " FROM action_journal WHERE request_no=?",
                (request_no,),
            ).fetchone()
        finally:
            if active is None:
                conn.close()
        if row is None:
            return None
        return {
            "request_no": row[0],
            "module": row[1],
            "entry_id": row[2],
            "action": row[3],
            "outcome": row[4],
            "message": row[5],
            "entry": json.loads(row[6]) if row[6] else None,
            "roster": json.loads(row[7]) if row[7] else [],
            "created_at": row[8],
        }

    def journal_list(self, module: str, entry_id: int) -> list[dict[str, Any]]:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            fetched = conn.execute(
                "SELECT request_no, module, entry_id, action, outcome, message, entry, roster, created_at"
                " FROM action_journal WHERE module=? AND entry_id=? ORDER BY created_at",
                (module, entry_id),
            ).fetchall()
        finally:
            if active is None:
                conn.close()
        return [
            {
                "request_no": r[0],
                "module": r[1],
                "entry_id": r[2],
                "action": r[3],
                "outcome": r[4],
                "message": r[5],
                "entry": json.loads(r[6]) if r[6] else None,
                "roster": json.loads(r[7]) if r[7] else [],
                "created_at": r[8],
            }
            for r in fetched
        ]

    # ── 设备准备单 ──
    def prep_create(
        self, *, device_id: int, device_code: str, title: str, materials: list[dict[str, Any]]
    ) -> dict[str, Any]:
        now = _now()
        conn = self._txn_conn()
        cur = conn.execute(
            "INSERT INTO prep_order (device_id, device_code, title, materials, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                device_id,
                device_code,
                title,
                json.dumps(materials, ensure_ascii=False),
                "准备中",
                now,
                now,
            ),
        )
        return self._prep_load(cur.lastrowid)

    def _prep_load(self, prep_id: int) -> dict[str, Any] | None:
        row = self._txn_conn().execute(
            "SELECT id, device_id, device_code, title, materials, status, created_at, updated_at"
            " FROM prep_order WHERE id=?",
            (prep_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "device_id": row[1],
            "device_code": row[2],
            "title": row[3],
            "materials": json.loads(row[4]),
            "status": row[5],
            "created_at": row[6],
            "updated_at": row[7],
        }

    def prep_get(self, prep_id: int) -> dict[str, Any] | None:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            row = conn.execute(
                "SELECT id, device_id, device_code, title, materials, status, created_at, updated_at"
                " FROM prep_order WHERE id=?",
                (prep_id,),
            ).fetchone()
        finally:
            if active is None:
                conn.close()
        if row is None:
            return None
        return {
            "id": row[0],
            "device_id": row[1],
            "device_code": row[2],
            "title": row[3],
            "materials": json.loads(row[4]),
            "status": row[5],
            "created_at": row[6],
            "updated_at": row[7],
        }

    def prep_list_for_device(self, device_id: int) -> list[dict[str, Any]]:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            rows = conn.execute(
                "SELECT id FROM prep_order WHERE device_id=? ORDER BY id",
                (device_id,),
            ).fetchall()
        finally:
            if active is None:
                conn.close()
        return [r for r in (self.prep_get(row[0]) for row in rows) if r is not None]

    def prep_save(self, prep: dict[str, Any]) -> None:
        materials = prep["materials"]
        self._txn_conn().execute(
            "UPDATE prep_order SET title=?, materials=?, status=?, updated_at=? WHERE id=?",
            (
                prep["title"],
                json.dumps(materials, ensure_ascii=False),
                prep["status"],
                _now(),
                prep["id"],
            ),
        )

    def _seed_prep_orders(self, db: sqlite3.Connection) -> None:
        """给种子数据里真正完成部署的设备补两张已确认准备单。"""
        count = db.execute("SELECT COUNT(*) FROM prep_order").fetchone()[0]
        if count:
            return
        now = _now()
        for device_id, code in ((1, "GPS-CLA-001"), (2, "GPS-PAN-002")):
            materials = [
                {"name": "部署点位坐标", "provided": True},
                {"name": "现场签收单", "provided": True},
            ]
            db.execute(
                "INSERT INTO prep_order (device_id, device_code, title, materials, status, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    device_id,
                    code,
                    f"{code}部署准备单",
                    json.dumps(materials, ensure_ascii=False),
                    "已确认",
                    now,
                    now,
                ),
            )

    # ── 回收核查 ──
    def check_create(
        self, *, request_no: str, device_id: int, device_code: str, species: str
    ) -> dict[str, Any]:
        now = _now()
        conn = self._txn_conn()
        cur = conn.execute(
            "INSERT INTO recycling_check (request_no, device_id, device_code, species, status, evidence, created_at, completed_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (request_no, device_id, device_code, species, "待核查", None, now, None),
        )
        return self.check_get(cur.lastrowid)

    def check_get(self, check_id: int) -> dict[str, Any] | None:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            row = conn.execute(
                "SELECT id, request_no, device_id, device_code, species, status, evidence, created_at, completed_at"
                " FROM recycling_check WHERE id=?",
                (check_id,),
            ).fetchone()
        finally:
            if active is None:
                conn.close()
        if row is None:
            return None
        return {
            "id": row[0],
            "request_no": row[1],
            "device_id": row[2],
            "device_code": row[3],
            "species": row[4],
            "status": row[5],
            "evidence": row[6],
            "created_at": row[7],
            "completed_at": row[8],
        }

    def check_find_open(self, request_no: str, device_id: int) -> dict[str, Any] | None:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            row = conn.execute(
                "SELECT id FROM recycling_check WHERE request_no=? AND device_id=? ORDER BY id",
                (request_no, device_id),
            ).fetchone()
        finally:
            if active is None:
                conn.close()
        return self.check_get(row[0]) if row else None

    def check_list_all(self) -> list[dict[str, Any]]:
        active = self.active.get()
        conn = active[0] if active is not None else self.connect()
        try:
            ids = [r[0] for r in conn.execute("SELECT id FROM recycling_check ORDER BY id")]
        finally:
            if active is None:
                conn.close()
        return [r for r in (self.check_get(i) for i in ids) if r is not None]

    def check_save(self, check: dict[str, Any]) -> None:
        self._txn_conn().execute(
            "UPDATE recycling_check SET status=?, evidence=?, completed_at=? WHERE id=?",
            (check["status"], check.get("evidence"), check.get("completed_at"), check["id"]),
        )

    def overview(self) -> dict[str, Any]:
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


store = Store()
