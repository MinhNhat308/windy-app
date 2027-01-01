"""Unified storage layer for Windy VPT License Server.

Tự động chọn backend theo biến môi trường:
  1. MONGODB_URI (MongoDB Atlas — ưu tiên nếu có)
  2. DATABASE_URL (PostgreSQL — Neon/Supabase/Render)
  3. SQLite cục bộ (licenses.db — mặc định khi chạy local)
"""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

DB_PATH = os.environ.get(
    "WINDY_LICENSE_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "licenses.db"),
)
MONGODB_URI = os.environ.get("MONGODB_URI", "").strip()
MONGODB_DB = os.environ.get("MONGODB_DB", "windy_vpt").strip() or "windy_vpt"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


class _MongoStore:
    kind = "mongodb"

    def __init__(self, uri: str, db_name: str) -> None:
        from pymongo import MongoClient

        self._client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        self._db = self._client[db_name]
        self._lic = self._db["licenses"]
        self._ord = self._db["orders"]
        self._flags = self._db["feature_flags"]
        self._lic.create_index("key", unique=True)
        self._ord.create_index("order_code", unique=True)
        self._flags.create_index("feature", unique=True)

    @staticmethod
    def _clean(doc: dict[str, Any] | None) -> dict[str, Any] | None:
        if not doc:
            return None
        d = dict(doc)
        d.pop("_id", None)
        return d

    def get_license(self, key: str) -> dict[str, Any] | None:
        return self._clean(self._lic.find_one({"key": key}))

    def insert_license(self, doc: dict[str, Any]) -> None:
        self._lic.insert_one(dict(doc))

    def update_license(self, key: str, fields: dict[str, Any], inc: dict[str, int] | None = None) -> None:
        upd: dict[str, Any] = {}
        if fields:
            upd["$set"] = dict(fields)
        if inc:
            upd["$inc"] = dict(inc)
        if upd:
            self._lic.update_one({"key": key}, upd)

    def list_licenses(self) -> list[dict[str, Any]]:
        return [self._clean(d) for d in self._lic.find().sort("created_at", -1)]  # type: ignore[misc]

    def get_order(self, order_code: str) -> dict[str, Any] | None:
        return self._clean(self._ord.find_one({"order_code": order_code}))

    def insert_order(self, doc: dict[str, Any]) -> None:
        self._ord.insert_one(dict(doc))

    def update_order(self, order_code: str, fields: dict[str, Any]) -> None:
        if fields:
            self._ord.update_one({"order_code": order_code}, {"$set": dict(fields)})

    def list_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        return [self._clean(d) for d in self._ord.find().sort("created_at", -1).limit(limit)]  # type: ignore[misc]

    def get_feature_flags(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for d in self._flags.find():
            c = self._clean(d)
            if c and c.get("feature"):
                out[str(c["feature"])] = {
                    "feature": str(c["feature"]),
                    "enabled": bool(c.get("enabled", True)),
                    "message": str(c.get("message") or ""),
                    "updated_at": int(c.get("updated_at") or 0),
                }
        return out

    def set_feature_flag(self, feature: str, enabled: bool, message: str, updated_at: int) -> None:
        self._flags.update_one(
            {"feature": feature},
            {"$set": {"feature": feature, "enabled": bool(enabled), "message": message, "updated_at": int(updated_at)}},
            upsert=True,
        )


class _SQLStore:
    def __init__(self) -> None:
        self.is_pg = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")
        self.kind = "postgres" if self.is_pg else "sqlite"
        self._init_tables()

    def _connect(self):
        if self.is_pg:
            import psycopg2
            import psycopg2.extras

            dsn = DATABASE_URL.replace("postgres://", "postgresql://", 1)
            return psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _exec(self, conn, sql: str, params: tuple[Any, ...] = ()):
        if self.is_pg:
            cur = conn.cursor()
            cur.execute(sql.replace("?", "%s"), params)
            return cur
        return conn.execute(sql, params)

    def _init_tables(self) -> None:
        conn = self._connect()
        try:
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS licenses (
                    key TEXT PRIMARY KEY,
                    plan TEXT NOT NULL,
                    max_windows INTEGER NOT NULL DEFAULT 1,
                    hwid TEXT DEFAULT '',
                    hwid_resets INTEGER NOT NULL DEFAULT 0,
                    expires_at BIGINT NOT NULL,
                    active_session TEXT DEFAULT '',
                    last_seen BIGINT DEFAULT 0,
                    note TEXT DEFAULT '',
                    revoked INTEGER NOT NULL DEFAULT 0,
                    created_at BIGINT NOT NULL,
                    entitlements_json TEXT DEFAULT '{}',
                    skip_max_windows INTEGER NOT NULL DEFAULT 0
                )
                """,
            )
            for col_sql in (
                "ALTER TABLE licenses ADD COLUMN entitlements_json TEXT DEFAULT '{}'",
                "ALTER TABLE licenses ADD COLUMN skip_max_windows INTEGER NOT NULL DEFAULT 0",
            ):
                try:
                    self._exec(conn, col_sql)
                except Exception:
                    pass
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_code TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL,
                    max_windows INTEGER NOT NULL,
                    days INTEGER NOT NULL,
                    amount_vnd INTEGER NOT NULL,
                    hwid TEXT DEFAULT '',
                    existing_key TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    issued_key TEXT DEFAULT '',
                    tx_id TEXT DEFAULT '',
                    created_at BIGINT NOT NULL,
                    paid_at BIGINT DEFAULT 0
                )
                """,
            )
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS feature_flags (
                    feature TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    message TEXT DEFAULT '',
                    updated_at BIGINT DEFAULT 0
                )
                """,
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _unpack_lic(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        d = dict(row)
        raw_e = d.pop("entitlements_json", None)
        if "entitlements" not in d:
            try:
                d["entitlements"] = json.loads(raw_e) if raw_e else {}
            except Exception:
                d["entitlements"] = {}
        d["skip_max_windows"] = int(d.get("skip_max_windows") or 0)
        return d

    @staticmethod
    def _pack_lic(doc: dict[str, Any]) -> dict[str, Any]:
        d = dict(doc)
        if "entitlements" in d:
            d["entitlements_json"] = json.dumps(d.pop("entitlements") or {}, ensure_ascii=False)
        return d

    def get_license(self, key: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            r = self._exec(conn, "SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
            return self._unpack_lic(dict(r)) if r else None
        finally:
            conn.close()

    def insert_license(self, doc: dict[str, Any]) -> None:
        packed = self._pack_lic(doc)
        cols = list(packed.keys())
        qs = ",".join("?" for _ in cols)
        conn = self._connect()
        try:
            self._exec(
                conn,
                f"INSERT INTO licenses ({','.join(cols)}) VALUES ({qs})",
                tuple(packed[c] for c in cols),
            )
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS feature_flags (
                    feature TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    message TEXT DEFAULT '',
                    updated_at BIGINT DEFAULT 0
                )
                """,
            )
            conn.commit()
        finally:
            conn.close()

    def update_license(self, key: str, fields: dict[str, Any], inc: dict[str, int] | None = None) -> None:
        packed = self._pack_lic(fields)
        sets: list[str] = []
        vals: list[Any] = []
        for k, v in packed.items():
            sets.append(f"{k} = ?")
            vals.append(v)
        if inc:
            for k, dv in inc.items():
                sets.append(f"{k} = {k} + ?")
                vals.append(int(dv))
        if not sets:
            return
        vals.append(key)
        conn = self._connect()
        try:
            self._exec(conn, f"UPDATE licenses SET {', '.join(sets)} WHERE key = ?", tuple(vals))
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS feature_flags (
                    feature TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    message TEXT DEFAULT '',
                    updated_at BIGINT DEFAULT 0
                )
                """,
            )
            conn.commit()
        finally:
            conn.close()

    def list_licenses(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = self._exec(conn, "SELECT * FROM licenses ORDER BY created_at DESC").fetchall()
            return [self._unpack_lic(dict(r)) for r in rows]  # type: ignore[misc]
        finally:
            conn.close()

    def get_order(self, order_code: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            r = self._exec(conn, "SELECT * FROM orders WHERE order_code = ?", (order_code,)).fetchone()
            return dict(r) if r else None
        finally:
            conn.close()

    def insert_order(self, doc: dict[str, Any]) -> None:
        cols = list(doc.keys())
        qs = ",".join("?" for _ in cols)
        conn = self._connect()
        try:
            self._exec(
                conn,
                f"INSERT INTO orders ({','.join(cols)}) VALUES ({qs})",
                tuple(doc[c] for c in cols),
            )
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS feature_flags (
                    feature TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    message TEXT DEFAULT '',
                    updated_at BIGINT DEFAULT 0
                )
                """,
            )
            conn.commit()
        finally:
            conn.close()

    def update_order(self, order_code: str, fields: dict[str, Any]) -> None:
        if not fields:
            return
        sets = [f"{k} = ?" for k in fields]
        vals = list(fields.values()) + [order_code]
        conn = self._connect()
        try:
            self._exec(conn, f"UPDATE orders SET {', '.join(sets)} WHERE order_code = ?", tuple(vals))
            self._exec(
                conn,
                """
                CREATE TABLE IF NOT EXISTS feature_flags (
                    feature TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    message TEXT DEFAULT '',
                    updated_at BIGINT DEFAULT 0
                )
                """,
            )
            conn.commit()
        finally:
            conn.close()

    def list_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = self._exec(conn, "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_feature_flags(self) -> dict[str, dict[str, Any]]:
        conn = self._connect()
        try:
            rows = self._exec(conn, "SELECT * FROM feature_flags").fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                d = dict(r)
                f = str(d.get("feature") or "")
                if f:
                    out[f] = {
                        "feature": f,
                        "enabled": bool(int(d.get("enabled", 1))),
                        "message": str(d.get("message") or ""),
                        "updated_at": int(d.get("updated_at") or 0),
                    }
            return out
        finally:
            conn.close()

    def set_feature_flag(self, feature: str, enabled: bool, message: str, updated_at: int) -> None:
        conn = self._connect()
        try:
            if self.is_pg:
                self._exec(
                    conn,
                    """
                    INSERT INTO feature_flags (feature, enabled, message, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT (feature) DO UPDATE
                    SET enabled = EXCLUDED.enabled, message = EXCLUDED.message, updated_at = EXCLUDED.updated_at
                    """,
                    (feature, 1 if enabled else 0, message, int(updated_at)),
                )
            else:
                self._exec(
                    conn,
                    "INSERT OR REPLACE INTO feature_flags (feature, enabled, message, updated_at) VALUES (?, ?, ?, ?)",
                    (feature, 1 if enabled else 0, message, int(updated_at)),
                )
            conn.commit()
        finally:
            conn.close()


def create_store():
    if MONGODB_URI:
        try:
            return _MongoStore(MONGODB_URI, MONGODB_DB)
        except Exception as ex:
            print(f"[storage] WARNING: MongoDB failed ({ex}); falling back to SQLite", flush=True)
            s = _SQLStore()
            s.fallback_error = str(ex)
            return s
    return _SQLStore()
