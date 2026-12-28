"""Windy VPT License & VietQR Payment Server (FastAPI + SQLite).

Tính năng:
  - Quản lý Key theo HWID (số máy), max_windows (1 / 3 / 99), hạn sử dụng, 1 phiên online/key.
  - Tạo đơn thanh toán VietQR tự động cho Techcombank 9528677537.
  - Webhook nhận tiền tự động tương thích SePay & Casso (/api/webhook/sepay).
  - Trang quản trị Admin tích hợp (/admin) để tạo key người quen, reset HWID, gia hạn, duyệt đơn tay.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

# --- Cấu hình (có thể ghi đè qua biến môi trường khi deploy VPS/Render/Railway) ---
DB_PATH = os.environ.get(
    "WINDY_LICENSE_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "licenses.db"),
)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_PG = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")
ADMIN_TOKEN = os.environ.get("WINDY_ADMIN_TOKEN", "windy-admin-2026")
WEBHOOK_SECRET = os.environ.get("WINDY_WEBHOOK_SECRET", "windy-sepay-secret-2026")
SIGNING_SECRET = os.environ.get("WINDY_SIGNING_SECRET", "windy-hmac-secret-2026")

BANK_BIN = os.environ.get("WINDY_BANK_BIN", "TCB")
BANK_NAME = os.environ.get("WINDY_BANK_NAME", "Techcombank")
BANK_ACCOUNT = os.environ.get("WINDY_BANK_ACCOUNT", "9528677537")
BANK_OWNER = os.environ.get("WINDY_BANK_OWNER", "WINDY VPT")

PLANS: dict[str, dict[str, Any]] = {
    "solo_7": {
        "id": "solo_7",
        "name": "Solo 7 ngày (1 cửa sổ)",
        "tier": "solo",
        "max_windows": 1,
        "days": 7,
        "amount_vnd": 20000,
        "desc": "Chạy auto 1 cửa sổ cùng lúc (vẫn mở nhiều tab game chơi bình thường).",
    },
    "solo_30": {
        "id": "solo_30",
        "name": "Solo 30 ngày (1 cửa sổ)",
        "tier": "solo",
        "max_windows": 1,
        "days": 30,
        "amount_vnd": 50000,
        "desc": "Chạy auto 1 cửa sổ cùng lúc, đổi cửa sổ bất cứ lúc nào.",
    },
    "team3_30": {
        "id": "team3_30",
        "name": "Team 30 ngày (3 cửa sổ)",
        "tier": "team3",
        "max_windows": 3,
        "days": 30,
        "amount_vnd": 120000,
        "desc": "Chạy auto tối đa 3 cửa sổ cùng lúc — chuẩn kéo tổ đội SVHD & sự kiện.",
    },
    "multi_30": {
        "id": "multi_30",
        "name": "Multi 30 ngày (Không giới hạn)",
        "tier": "multi",
        "max_windows": 99,
        "days": 30,
        "amount_vnd": 200000,
        "desc": "Chạy auto không giới hạn số cửa sổ trên cùng 1 máy.",
    },
}

app = FastAPI(title="Windy VPT License & VietQR Server", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _DBWrapper:
    """Thin wrapper unifying SQLite (local) and PostgreSQL (DATABASE_URL on Render/Neon/Supabase)."""

    def __init__(self) -> None:
        self.is_pg = USE_PG
        if self.is_pg:
            import psycopg2
            import psycopg2.extras

            dsn = DATABASE_URL.replace("postgres://", "postgresql://", 1)
            self._conn = psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            self._conn = sqlite3.connect(DB_PATH, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row

    def execute(self, sql: str, params: tuple[Any, ...] = ()):
        if self.is_pg:
            cur = self._conn.cursor()
            cur.execute(sql.replace("?", "%s"), params)
            return cur
        return self._conn.execute(sql, params)

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def _db() -> _DBWrapper:
    return _DBWrapper()


def _init_db() -> None:
    conn = _db()
    try:
        conn.execute(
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
                created_at BIGINT NOT NULL
            )
            """
        )
        conn.execute(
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
            """
        )
        conn.commit()
    finally:
        conn.close()


_init_db()


def _now() -> int:
    return int(time.time())


def _gen_key(prefix: str = "WND") -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    parts = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return f"{prefix}-{'-'.join(parts)}"


def _gen_order_code() -> str:
    return f"WND{secrets.randbelow(900000) + 100000}"


def _sign_license(key: str, hwid: str, max_windows: int, expires_at: int, session_token: str) -> str:
    payload = f"{key}|{hwid}|{max_windows}|{expires_at}|{session_token}".encode("utf-8")
    return hmac.new(SIGNING_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _vietqr_url(amount_vnd: int, order_code: str) -> str:
    return (
        f"https://img.vietqr.io/image/{BANK_BIN}-{BANK_ACCOUNT}-compact2.png"
        f"?amount={amount_vnd}&addInfo={quote(order_code)}&accountName={quote(BANK_OWNER)}"
    )


def _require_admin(token: str | None) -> None:
    if not token or not hmac.compare_digest(token.strip(), ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="Sai Admin Token")


def _issue_or_extend_for_order(conn: _DBWrapper, order: Any, tx_id: str) -> str:
    now = _now()
    add_sec = int(order["days"]) * 86400
    existing_key = (order["existing_key"] or "").strip().upper()
    if existing_key:
        row = conn.execute("SELECT * FROM licenses WHERE key = ?", (existing_key,)).fetchone()
        if row is not None:
            base_exp = max(int(row["expires_at"]), now)
            new_exp = base_exp + add_sec
            new_max = max(int(row["max_windows"]), int(order["max_windows"]))
            conn.execute(
                "UPDATE licenses SET expires_at = ?, max_windows = ?, plan = ?, revoked = 0 WHERE key = ?",
                (new_exp, new_max, order["plan_id"], existing_key),
            )
            conn.execute(
                "UPDATE orders SET status = 'paid', issued_key = ?, tx_id = ?, paid_at = ? WHERE order_code = ?",
                (existing_key, tx_id, now, order["order_code"]),
            )
            return existing_key

    new_key = _gen_key("WND")
    conn.execute(
        """
        INSERT INTO licenses (key, plan, max_windows, hwid, expires_at, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_key,
            order["plan_id"],
            int(order["max_windows"]),
            (order["hwid"] or "").strip(),
            now + add_sec,
            f"QR Order {order['order_code']}",
            now,
        ),
    )
    conn.execute(
        "UPDATE orders SET status = 'paid', issued_key = ?, tx_id = ?, paid_at = ? WHERE order_code = ?",
        (new_key, tx_id, now, order["order_code"]),
    )
    return new_key


# --- Models ---
class ActivateReq(BaseModel):
    key: str
    hwid: str


class HeartbeatReq(BaseModel):
    key: str
    hwid: str
    session_token: str


class CreateOrderReq(BaseModel):
    plan_id: str
    hwid: str = ""
    existing_key: str = ""


class AdminCreateKeyReq(BaseModel):
    plan: str = "friend"
    max_windows: int = 1
    days: int = 30
    note: str = ""
    hwid: str = ""


class AdminExtendReq(BaseModel):
    days: int = 30
    max_windows: int | None = None


# --- Public / Client Endpoints ---
@app.get("/api/health")
def health():
    return {"ok": True, "ts": _now(), "db": "postgres" if USE_PG else "sqlite"}


@app.get("/api/plans")
def get_plans():
    return {
        "ok": True,
        "bank": {
            "bin": BANK_BIN,
            "name": BANK_NAME,
            "account": BANK_ACCOUNT,
            "owner": BANK_OWNER,
        },
        "plans": list(PLANS.values()),
    }


@app.post("/api/license/activate")
def activate_license(body: ActivateReq):
    key = body.key.strip().upper()
    hwid = body.hwid.strip().upper()
    if not key or not hwid:
        raise HTTPException(status_code=400, detail="Thiếu Key hoặc Mã máy (HWID)")

    conn = _db()
    try:
        row = conn.execute("SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Key không tồn tại")
        if int(row["revoked"]):
            raise HTTPException(status_code=403, detail="Key đã bị thu hồi")
        now = _now()
        if int(row["expires_at"]) <= now:
            raise HTTPException(status_code=403, detail="Key đã hết hạn — vui lòng gia hạn qua QR")

        bound_hwid = (row["hwid"] or "").strip().upper()
        if bound_hwid and bound_hwid != hwid:
            raise HTTPException(
                status_code=403,
                detail=f"Key này đã gắn với máy khác ({bound_hwid[:12]}...). Liên hệ Admin để reset HWID.",
            )

        session_token = secrets.token_hex(24)
        conn.execute(
            "UPDATE licenses SET hwid = ?, active_session = ?, last_seen = ? WHERE key = ?",
            (hwid, session_token, now, key),
        )
        conn.commit()
        max_w = int(row["max_windows"])
        exp = int(row["expires_at"])
        return {
            "ok": True,
            "key": key,
            "plan": row["plan"],
            "max_windows": max_w,
            "hwid": hwid,
            "expires_at": exp,
            "days_left": max(0, round((exp - now) / 86400, 1)),
            "session_token": session_token,
            "signature": _sign_license(key, hwid, max_w, exp, session_token),
        }
    finally:
        conn.close()


@app.post("/api/license/heartbeat")
def heartbeat(body: HeartbeatReq):
    key = body.key.strip().upper()
    hwid = body.hwid.strip().upper()
    tok = body.session_token.strip()
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
        if row is None or int(row["revoked"]):
            return {"ok": False, "reason": "Key không hợp lệ hoặc đã bị thu hồi"}
        now = _now()
        if int(row["expires_at"]) <= now:
            return {"ok": False, "reason": "Key đã hết hạn"}
        if (row["hwid"] or "").strip().upper() != hwid:
            return {"ok": False, "reason": "Sai mã máy (HWID)"}
        if (row["active_session"] or "") != tok:
            return {"ok": False, "reason": "Key đang được mở ở phiên khác"}
        conn.execute("UPDATE licenses SET last_seen = ? WHERE key = ?", (now, key))
        conn.commit()
        return {
            "ok": True,
            "plan": row["plan"],
            "max_windows": int(row["max_windows"]),
            "expires_at": int(row["expires_at"]),
            "days_left": max(0, round((int(row["expires_at"]) - now) / 86400, 1)),
        }
    finally:
        conn.close()


@app.post("/api/order/create")
def create_order(body: CreateOrderReq):
    plan = PLANS.get(body.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Gói không hợp lệ")
    order_code = _gen_order_code()
    now = _now()
    conn = _db()
    try:
        conn.execute(
            """
            INSERT INTO orders (order_code, plan_id, max_windows, days, amount_vnd, hwid, existing_key, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                order_code,
                plan["id"],
                int(plan["max_windows"]),
                int(plan["days"]),
                int(plan["amount_vnd"]),
                body.hwid.strip().upper(),
                body.existing_key.strip().upper(),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "ok": True,
        "order_code": order_code,
        "plan": plan,
        "amount_vnd": int(plan["amount_vnd"]),
        "bank_name": BANK_NAME,
        "bank_account": BANK_ACCOUNT,
        "bank_owner": BANK_OWNER,
        "qr_url": _vietqr_url(int(plan["amount_vnd"]), order_code),
        "expires_in": 900,
    }


@app.get("/api/order/status/{order_code}")
def order_status(order_code: str):
    code = order_code.strip().upper()
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM orders WHERE order_code = ?", (code,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
        return {
            "ok": True,
            "order_code": row["order_code"],
            "status": row["status"],
            "plan_id": row["plan_id"],
            "max_windows": int(row["max_windows"]),
            "amount_vnd": int(row["amount_vnd"]),
            "issued_key": row["issued_key"] or "",
            "paid_at": int(row["paid_at"] or 0),
        }
    finally:
        conn.close()


# --- SePay / Casso Auto Payment Webhook ---
def _verify_sepay_auth(raw_body: bytes, authorization: str | None, sig_header: str | None) -> bool:
    if not WEBHOOK_SECRET:
        return True
    # Mode 1: Authorization: Apikey <SECRET> or Bearer <SECRET>
    if authorization:
        provided = authorization.replace("Apikey ", "").replace("Bearer ", "").strip()
        if hmac.compare_digest(provided, WEBHOOK_SECRET):
            return True
    # Mode 2: HMAC-SHA256 signature header (hex or base64, optional "sha256=" prefix)
    if sig_header:
        import base64
        sig = sig_header.strip()
        if "=" in sig and sig.lower().startswith("sha256="):
            sig = sig.split("=", 1)[1].strip()
        mac = hmac.new(WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256)
        hex_sig = mac.hexdigest()
        b64_sig = base64.b64encode(mac.digest()).decode("ascii")
        if hmac.compare_digest(sig.lower(), hex_sig.lower()) or hmac.compare_digest(sig, b64_sig):
            return True
    return False


@app.post("/api/payments/sepay/webhook")
@app.post("/api/webhook/sepay")
async def sepay_webhook(
    request: Request,
    authorization: str | None = Header(default=None),
    x_sepay_signature: str | None = Header(default=None),
    x_signature: str | None = Header(default=None),
    x_webhook_signature: str | None = Header(default=None),
):
    """Nhận webhook biến động số dư từ SePay (hoặc Casso) cho Techcombank 9528677537."""
    raw_body = await request.body()
    sig_header = x_sepay_signature or x_signature or x_webhook_signature
    if not _verify_sepay_auth(raw_body, authorization, sig_header):
        raise HTTPException(status_code=401, detail="Invalid webhook signature or secret")

    import json as _json
    payload = _json.loads(raw_body.decode("utf-8"))
    # Hỗ trợ cả format SePay (object đơn) và Casso ({ "data": [...] })
    txs = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), list) else [payload]

    processed = []
    conn = _db()
    try:
        for tx in txs:
            if not isinstance(tx, dict):
                continue
            if tx.get("transferType") and str(tx.get("transferType")).lower() != "in":
                continue
            amount = int(float(tx.get("transferAmount") or tx.get("amount") or 0))
            content = str(tx.get("content") or tx.get("description") or "")
            tx_id = str(tx.get("id") or tx.get("referenceCode") or f"tx-{_now()}")
            m = re.search(r"WND\s*(\d{6})", content.upper())
            if not m:
                continue
            code = f"WND{m.group(1)}"
            order = conn.execute("SELECT * FROM orders WHERE order_code = ?", (code,)).fetchone()
            if order is None or order["status"] == "paid":
                continue
            if amount < int(order["amount_vnd"]):
                continue
            issued_key = _issue_or_extend_for_order(conn, order, tx_id)
            processed.append({"order_code": code, "key": issued_key, "amount": amount})
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "success": True, "processed": processed}


# --- Admin API ---
@app.get("/api/admin/overview")
def admin_overview(x_admin_token: str | None = Header(default=None), token: str | None = Query(default=None)):
    _require_admin(x_admin_token or token)
    conn = _db()
    try:
        now = _now()
        lics = [dict(r) for r in conn.execute("SELECT * FROM licenses ORDER BY created_at DESC").fetchall()]
        for l in lics:
            l["online"] = bool(l["last_seen"] and (now - int(l["last_seen"])) < 120)
            l["expired"] = int(l["expires_at"]) <= now
        ords = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 100").fetchall()]
        return {"ok": True, "licenses": lics, "orders": ords}
    finally:
        conn.close()


@app.post("/api/admin/keys")
def admin_create_key(body: AdminCreateKeyReq, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    now = _now()
    key = _gen_key("VIP" if body.plan == "friend" else "WND")
    exp = now + max(1, int(body.days)) * 86400
    conn = _db()
    try:
        conn.execute(
            """
            INSERT INTO licenses (key, plan, max_windows, hwid, expires_at, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (key, body.plan, max(1, int(body.max_windows)), body.hwid.strip().upper(), exp, body.note.strip(), now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "key": key, "expires_at": exp, "max_windows": max(1, int(body.max_windows))}


@app.post("/api/admin/keys/{key}/reset-hwid")
def admin_reset_hwid(key: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    conn = _db()
    try:
        conn.execute(
            "UPDATE licenses SET hwid = '', active_session = '', hwid_resets = hwid_resets + 1 WHERE key = ?",
            (key.strip().upper(),),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@app.post("/api/admin/keys/{key}/extend")
def admin_extend_key(key: str, body: AdminExtendReq, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    k = key.strip().upper()
    conn = _db()
    try:
        row = conn.execute("SELECT * FROM licenses WHERE key = ?", (k,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Key không tồn tại")
        base_exp = max(int(row["expires_at"]), _now())
        new_exp = base_exp + int(body.days) * 86400
        new_max = int(body.max_windows) if body.max_windows is not None else int(row["max_windows"])
        conn.execute("UPDATE licenses SET expires_at = ?, max_windows = ?, revoked = 0 WHERE key = ?", (new_exp, new_max, k))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "expires_at": new_exp, "max_windows": new_max}


@app.post("/api/admin/keys/{key}/revoke")
def admin_revoke_key(key: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    conn = _db()
    try:
        conn.execute("UPDATE licenses SET revoked = 1, active_session = '' WHERE key = ?", (key.strip().upper(),))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@app.post("/api/admin/orders/{order_code}/approve")
def admin_approve_order(order_code: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    conn = _db()
    try:
        order = conn.execute("SELECT * FROM orders WHERE order_code = ?", (order_code.strip().upper(),)).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Không thấy đơn")
        if order["status"] == "paid":
            return {"ok": True, "key": order["issued_key"], "already_paid": True}
        key = _issue_or_extend_for_order(conn, order, f"manual-{_now()}")
        conn.commit()
        return {"ok": True, "key": key}
    finally:
        conn.close()


# --- Built-in Admin Web UI (/admin) ---
ADMIN_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Windy VPT — Quản trị Key & Đơn QR</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; margin:0; padding:24px; }
  .wrap { max-width:1100px; margin:0 auto; }
  h1 { margin:0 0 8px; font-size:22px; color:#38bdf8; }
  .card { background:#1e293b; border:1px solid #334155; border-radius:12px; padding:16px; margin-bottom:16px; }
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
  input, select, button { padding:8px 12px; border-radius:8px; border:1px solid #475569; background:#0f172a; color:#f8fafc; font-size:13px; }
  button { background:#0284c7; border:none; cursor:pointer; font-weight:600; }
  button:hover { background:#0369a1; }
  button.warn { background:#d97706; } button.danger { background:#dc2626; } button.ok { background:#16a34a; }
  table { width:100%; border-collapse:collapse; font-size:13px; margin-top:10px; }
  th, td { text-align:left; padding:8px; border-bottom:1px solid #334155; }
  .badge { padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
  .on { background:#166534; color:#bbf7d0; } .off { background:#334155; color:#cbd5e1; } .bad { background:#7f1d1d; color:#fecaca; }
  code { background:#0f172a; padding:2px 6px; border-radius:6px; color:#7dd3fc; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Windy VPT — Quản trị License Key & Thanh toán QR</h1>
  <div class="card row">
    <input id="tok" type="password" placeholder="Admin Token" style="min-width:240px" />
    <button onclick="loadAll()">Đăng nhập / Tải lại</button>
    <span id="msg" style="color:#fbbf24;font-size:13px"></span>
  </div>

  <div class="card">
    <h3 style="margin:0 0 10px">Tạo Key mới (Tặng bạn bè toàn quyền / Cấp khách)</h3>
    <div class="row" style="margin-bottom:8px">
      <button class="ok" onclick="presetFriend(7)">+ Tặng bạn 7 ngày (Toàn quyền)</button>
      <button class="ok" onclick="presetFriend(30)">+ Tặng bạn 30 ngày (Toàn quyền)</button>
      <button class="ok" onclick="presetFriend(365)">+ Tặng bạn 1 năm (Toàn quyền)</button>
      <button class="warn" onclick="presetFriend(3650)">+ Tặng bạn Vĩnh viễn (Toàn quyền)</button>
    </div>
    <div class="row">
      <select id="c_plan">
        <option value="friend">Tặng bạn bè (VIP Toàn quyền)</option>
        <option value="solo_30">Solo (1 cửa sổ)</option>
        <option value="team3_30">Team (3 cửa sổ)</option>
        <option value="multi_30">Multi (Không giới hạn)</option>
      </select>
      <select id="c_win">
        <option value="99">Toàn quyền (Không giới hạn CS)</option>
        <option value="1">1 cửa sổ</option>
        <option value="3">3 cửa sổ</option>
      </select>
      <input id="c_days" type="number" min="1" value="30" style="width:90px" /> ngày
      <input id="c_note" placeholder="Tên bạn bè / ghi chú..." style="min-width:220px" />
      <button class="ok" onclick="createKey()">+ Tạo Key tùy chọn</button>
    </div>
    <div id="created" style="margin-top:10px"></div>
  </div>

  <div class="card">
    <h3 style="margin:0 0 8px">Danh sách License Key</h3>
    <table>
      <thead><tr><th>Key</th><th>Gói / Cửa sổ</th><th>Mã máy (HWID)</th><th>Hết hạn</th><th>Trạng thái</th><th>Ghi chú</th><th>Thao tác</th></tr></thead>
      <tbody id="tb_lic"></tbody>
    </table>
  </div>

  <div class="card">
    <h3 style="margin:0 0 8px">Đơn thanh toán VietQR (Techcombank 9528677537)</h3>
    <table>
      <thead><tr><th>Mã đơn</th><th>Gói</th><th>Số tiền</th><th>HWID</th><th>Trạng thái</th><th>Key đã cấp</th><th>Thao tác</th></tr></thead>
      <tbody id="tb_ord"></tbody>
    </table>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
$("tok").value = localStorage.getItem("wnd_adm_tok") || "windy-admin-2026";
const hdr = () => ({ "Content-Type": "application/json", "X-Admin-Token": $("tok").value.trim() });
const fmtDate = ts => new Date(ts * 1000).toLocaleString("vi-VN");

async function loadAll() {
  localStorage.setItem("wnd_adm_tok", $("tok").value.trim());
  $("msg").textContent = "Đang tải...";
  const r = await fetch("/api/admin/overview", { headers: hdr() });
  if (!r.ok) { $("msg").textContent = "Sai Admin Token!"; return; }
  const d = await r.json();
  $("msg").textContent = `Đã tải ${d.licenses.length} key, ${d.orders.length} đơn.`;
  $("tb_lic").innerHTML = d.licenses.map(l => `
    <tr>
      <td><code>${l.key}</code></td>
      <td>${l.plan} · <b>${l.max_windows >= 99 ? 'Multi' : l.max_windows + ' CS'}</b></td>
      <td><code>${l.hwid || '(chưa gắn)'}</code></td>
      <td>${fmtDate(l.expires_at)}</td>
      <td>${l.revoked ? '<span class="badge bad">Thu hồi</span>' : l.expired ? '<span class="badge bad">Hết hạn</span>' : l.online ? '<span class="badge on">Online</span>' : '<span class="badge off">Offline</span>'}</td>
      <td>${l.note || ''}</td>
      <td class="row">
        <button class="warn" onclick="resetHwid('${l.key}')">Reset HWID</button>
        <button class="ok" onclick="extendKey('${l.key}')">+30d</button>
        <button class="danger" onclick="revokeKey('${l.key}')">Khóa</button>
      </td>
    </tr>`).join("");
  $("tb_ord").innerHTML = d.orders.map(o => `
    <tr>
      <td><code>${o.order_code}</code></td>
      <td>${o.plan_id} (${o.max_windows >= 99 ? 'Multi' : o.max_windows + ' CS'})</td>
      <td>${Number(o.amount_vnd).toLocaleString('vi-VN')}đ</td>
      <td><code>${o.hwid || '-'}</code></td>
      <td>${o.status === 'paid' ? '<span class="badge on">Đã TT</span>' : '<span class="badge off">Chờ TT</span>'}</td>
      <td><code>${o.issued_key || '-'}</code></td>
      <td>${o.status !== 'paid' ? `<button class="ok" onclick="approveOrder('${o.order_code}')">Duyệt tay</button>` : ''}</td>
    </tr>`).join("");
}

function presetFriend(days) {
  $("c_plan").value = "friend";
  $("c_win").value = "99";
  $("c_days").value = String(days);
  if (!$("c_note").value.trim()) $("c_note").value = days >= 3650 ? "Bạn bè VIP (Vĩnh viễn)" : `Bạn bè VIP (${days} ngày)`;
  createKey();
}

function copyKey(k) {
  navigator.clipboard?.writeText(k);
  $("msg").textContent = "Đã copy key: " + k;
}

async function createKey() {
  const days = Math.max(1, Number($("c_days").value) || 30);
  const r = await fetch("/api/admin/keys", {
    method: "POST", headers: hdr(),
    body: JSON.stringify({ plan: $("c_plan").value, max_windows: Number($("c_win").value), days, note: $("c_note").value })
  });
  const d = await r.json();
  if (d.ok) {
    $("created").innerHTML = `Key mới: <code style="font-size:15px">${d.key}</code> (${d.max_windows >= 99 ? 'Toàn quyền Multi' : d.max_windows + ' cửa sổ'} · ${days >= 3650 ? 'Vĩnh viễn' : days + ' ngày'}) <button class="ok" style="margin-left:8px;padding:4px 10px" onclick="copyKey('${d.key}')">Copy Key</button>`;
    loadAll();
  }
}
async function resetHwid(k) { await fetch(`/api/admin/keys/${k}/reset-hwid`, { method:"POST", headers:hdr() }); loadAll(); }
async function extendKey(k) { await fetch(`/api/admin/keys/${k}/extend`, { method:"POST", headers:hdr(), body: JSON.stringify({ days: 30 }) }); loadAll(); }
async function revokeKey(k) { if (confirm("Thu hồi key " + k + "?")) { await fetch(`/api/admin/keys/${k}/revoke`, { method:"POST", headers:hdr() }); loadAll(); } }
async function approveOrder(c) { await fetch(`/api/admin/orders/${c}/approve`, { method:"POST", headers:hdr() }); loadAll(); }
loadAll();
</script>
</body>
</html>
"""


@app.get("/admin", response_class=HTMLResponse)
def admin_page():
    return ADMIN_HTML
