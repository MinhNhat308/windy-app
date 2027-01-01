"""Windy VPT License & VietQR Payment Server (FastAPI + MongoDB / PostgreSQL / SQLite).

Tính năng:
  - Lưu trữ tự động theo biến môi trường: MONGODB_URI (MongoDB Atlas) -> DATABASE_URL (PostgreSQL) -> SQLite.
  - Quản lý Key theo HWID (số máy), max_windows (1 / 3 / 99), hạn sử dụng, 1 phiên online/key.
  - Tạo đơn thanh toán VietQR tự động cho Techcombank 9528677537.
  - Webhook nhận tiền tự động tương thích SePay (HMAC-SHA256 & Apikey) & Casso.
  - Trang quản trị Admin tích hợp (/admin) với nút tạo nhanh Key Free Tặng Bạn Bè (Toàn quyền).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import storage

ADMIN_TOKEN = os.environ.get("WINDY_ADMIN_TOKEN", "windy-admin-2026")
WEBHOOK_SECRET = os.environ.get("WINDY_WEBHOOK_SECRET", "windy-sepay-secret-2026")
SIGNING_SECRET = os.environ.get("WINDY_SIGNING_SECRET", "windy-hmac-secret-2026")
ED25519_PRIV_B64 = os.environ.get("WINDY_ED25519_PRIV_B64", "").strip()
SKIP_PAYLOAD_B64 = os.environ.get("WINDY_SKIP_PAYLOAD_B64", "").strip()

_ED25519_KEY = None
if ED25519_PRIV_B64:
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        _ED25519_KEY = Ed25519PrivateKey.from_private_bytes(base64.b64decode(ED25519_PRIV_B64))
    except Exception as _e:
        print(f"[license-server] WARNING: Invalid WINDY_ED25519_PRIV_B64: {_e}", flush=True)


def _ed25519_sign(obj: dict[str, Any]) -> str:
    if _ED25519_KEY is None:
        return ""
    msg = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(_ED25519_KEY.sign(msg)).decode("ascii")

BANK_BIN = os.environ.get("WINDY_BANK_BIN", "TCB")
BANK_NAME = os.environ.get("WINDY_BANK_NAME", "Techcombank")
BANK_ACCOUNT = os.environ.get("WINDY_BANK_ACCOUNT", "9528677537")
BANK_OWNER = os.environ.get("WINDY_BANK_OWNER", "WINDY VPT")

ALL_FEATURES = ("daily_pack", "train_oc", "train_svhd", "train_thai_co", "tbd", "skip_anim")

CONTROLLABLE_FEATURES: list[tuple[str, str]] = [
    ("daily_pack", "Q Ngày + Bắt Pet + KNS (Trả phí)"),
    ("train_oc", "Train Ốc (Trả phí)"),
    ("train_svhd", "Train SVHD (Trả phí)"),
    ("train_thai_co", "Train Thái Cổ (Trả phí)"),
    ("tbd", "Tàng Bảo Đồ (Trả phí)"),
    ("skip_anim", "Skip Animation (Trả phí)"),
    ("farm", "Auto Farm (Miễn phí)"),
    ("boss", "Auto Boss Tộc (Miễn phí)"),
    ("matam", "Auto Ma Tâm (Miễn phí)"),
    ("events", "Sự Kiện Mùa (Miễn phí)"),
    ("aomathap", "Ảo Ma Tháp (Miễn phí)"),
    ("chumadien", "Chu Ma Điện (Miễn phí)"),
    ("vohan", "Auto Vô Hạn (Miễn phí)"),
    ("autoclick", "Auto Click (Miễn phí)"),
]
CONTROLLABLE_FEATURE_IDS = {fid for fid, _ in CONTROLLABLE_FEATURES}


def _get_disabled_features() -> dict[str, str]:
    flags = store.get_feature_flags()
    out: dict[str, str] = {}
    for fid, fname in CONTROLLABLE_FEATURES:
        row = flags.get(fid)
        if row and not row.get("enabled", True):
            msg = (row.get("message") or "").strip() or f"Tính năng [{fname}] hiện đang tạm tắt bảo trì từ máy chủ."
            out[fid] = msg
    return out

FEATURE_META: dict[str, dict[str, str]] = {
    "daily_pack": {
        "name": "Q Ngày + Bắt Pet & Dung Hợp + KNS",
        "desc": "Trọn bộ Auto Q Ngày, Bắt Pet + Tự Động Dung Hợp và Kỹ Năng Sống (không giới hạn cửa sổ / 1 máy).",
    },
    "train_oc": {
        "name": "Train Ốc",
        "desc": "Auto Train Ốc tự động không giới hạn cửa sổ trên 1 máy.",
    },
    "train_svhd": {
        "name": "Train SVHD",
        "desc": "Auto Train SVHD (gộp Cua TPC) không giới hạn cửa sổ trên 1 máy.",
    },
    "train_thai_co": {
        "name": "Train Thái Cổ",
        "desc": "Auto Train Thái Cổ không giới hạn cửa sổ trên 1 máy.",
    },
    "tbd": {
        "name": "Tàng Bảo Đồ",
        "desc": "Auto Tàng Bảo Đồ không giới hạn cửa sổ trên 1 máy.",
    },
    "skip_anim": {
        "name": "Skip Animation",
        "desc": "Bỏ qua hoạt ảnh chiến đấu siêu tốc — tính theo số cửa sổ bật đồng thời (5 / +5 cửa sổ).",
    },
}


def _build_plans() -> dict[str, dict[str, Any]]:
    plans: dict[str, dict[str, Any]] = {}
    # 1) Daily + Bắt Pet & Dung Hợp + KNS (gốc 5k/ngày)
    for tag, label, days, price in (
        ("7d", "1 tuần", 7, 35_000),
        ("30d", "1 tháng", 30, 140_000),
        ("90d", "3 tháng", 90, 390_000),
        ("180d", "6 tháng", 180, 740_000),
        ("365d", "1 năm", 365, 1_350_000),
    ):
        pid = f"daily_pack_{tag}"
        plans[pid] = {
            "id": pid,
            "name": f"Q Ngày + Pet + KNS · {label}",
            "feature": "daily_pack",
            "tier": "daily_pack",
            "max_windows": 99,
            "skip_windows": 0,
            "add_windows": 0,
            "days": days,
            "amount_vnd": price,
            "desc": FEATURE_META["daily_pack"]["desc"],
        }
    # 2) Train Ốc / Train SVHD / Train Thái Cổ (gốc 10k/ngày mỗi module)
    for feat, fname in (
        ("train_oc", "Train Ốc"),
        ("train_svhd", "Train SVHD"),
        ("train_thai_co", "Train Thái Cổ"),
    ):
        for tag, label, days, price in (
            ("7d", "1 tuần", 7, 70_000),
            ("30d", "1 tháng", 30, 280_000),
            ("90d", "3 tháng", 90, 780_000),
            ("180d", "6 tháng", 180, 1_480_000),
            ("365d", "1 năm", 365, 2_700_000),
        ):
            pid = f"{feat}_{tag}"
            plans[pid] = {
                "id": pid,
                "name": f"{fname} · {label}",
                "feature": feat,
                "tier": feat,
                "max_windows": 99,
                "skip_windows": 0,
                "add_windows": 0,
                "days": days,
                "amount_vnd": price,
                "desc": FEATURE_META[feat]["desc"],
            }
    # 3) Tàng Bảo Đồ (gốc 15k/ngày)
    for tag, label, days, price in (
        ("7d", "1 tuần", 7, 105_000),
        ("30d", "1 tháng", 30, 420_000),
        ("90d", "3 tháng", 90, 1_170_000),
        ("180d", "6 tháng", 180, 2_220_000),
        ("365d", "1 năm", 365, 4_050_000),
    ):
        pid = f"tbd_{tag}"
        plans[pid] = {
            "id": pid,
            "name": f"Tàng Bảo Đồ · {label}",
            "feature": "tbd",
            "tier": "tbd",
            "max_windows": 99,
            "skip_windows": 0,
            "add_windows": 0,
            "days": days,
            "amount_vnd": price,
            "desc": FEATURE_META["tbd"]["desc"],
        }
    # 4) Skip Animation (3 / 6 / 9 / 12 tháng: 5 cửa sổ gốc & +5 cửa sổ mở rộng)
    for tag, label, days, p5, padd5 in (
        ("90d", "3 tháng", 90, 600_000, 300_000),
        ("180d", "6 tháng", 180, 1_100_000, 550_000),
        ("270d", "9 tháng", 270, 1_600_000, 800_000),
        ("365d", "1 năm", 365, 2_000_000, 1_000_000),
    ):
        pid5 = f"skip_5_{tag}"
        plans[pid5] = {
            "id": pid5,
            "name": f"Skip Animate (5 cửa sổ) · {label}",
            "feature": "skip_anim",
            "tier": "skip_anim",
            "max_windows": 99,
            "skip_windows": 5,
            "add_windows": 0,
            "days": days,
            "amount_vnd": p5,
            "desc": f"Bật Skip Animation tối đa 5 cửa sổ đồng thời trong {label}.",
        }
        pida = f"skip_add5_{tag}"
        plans[pida] = {
            "id": pida,
            "name": f"Skip Animate (+5 cửa sổ) · {label}",
            "feature": "skip_anim",
            "tier": "skip_anim",
            "max_windows": 99,
            "skip_windows": 0,
            "add_windows": 5,
            "days": days,
            "amount_vnd": padd5,
            "desc": f"Cộng thêm +5 cửa sổ Skip Animation đồng thời (gia hạn {label}).",
        }
    return plans


PLANS: dict[str, dict[str, Any]] = _build_plans()

app = FastAPI(title="Windy VPT License & VietQR Server", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

store = storage.create_store()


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


def _resolve_entitlements(row: dict[str, Any], now: int) -> tuple[dict[str, int], int]:
    """Chuẩn hóa quyền theo từng module + số cửa sổ Skip Animate.
    Key VIP/friend hoặc key cũ không có entitlements tự hưởng toàn quyền theo expires_at."""
    key_u = str(row.get("key") or "").upper()
    plan_s = str(row.get("plan") or "").lower()
    exp = int(row.get("expires_at") or 0)
    raw_ent = row.get("entitlements")
    ent: dict[str, int] = {}
    if isinstance(raw_ent, dict):
        for k, v in raw_ent.items():
            try:
                ent[str(k)] = int(v)
            except Exception:
                pass
    skip_w = int(row.get("skip_max_windows") or 0)
    # Key VIP / friend (tặng bạn bè) hoặc key đời cũ chưa tách module → toàn quyền
    if plan_s == "friend" or key_u.startswith("VIP-") or (not ent and plan_s in ("solo_7", "solo_30", "team3_30", "multi_30")):
        for f in ALL_FEATURES:
            ent[f] = max(ent.get(f, 0), exp)
        skip_w = max(skip_w, int(row.get("max_windows") or 99))
    return ent, skip_w


def _issue_or_extend_for_order(order: dict[str, Any], tx_id: str) -> str:
    now = _now()
    add_sec = int(order["days"]) * 86400
    plan = PLANS.get(order["plan_id"], {})
    feat = str(plan.get("feature") or "daily_pack")
    set_skip_w = int(plan.get("skip_windows") or 0)
    add_skip_w = int(plan.get("add_windows") or 0)

    existing_key = (order.get("existing_key") or "").strip().upper()
    if existing_key:
        row = store.get_license(existing_key)
        if row is not None:
            ent, cur_skip_w = _resolve_entitlements(row, now)
            base_f = max(int(ent.get(feat, 0)), now)
            ent[feat] = base_f + add_sec
            new_skip_w = cur_skip_w + add_skip_w if add_skip_w > 0 else max(cur_skip_w, set_skip_w)
            new_exp = max(int(row["expires_at"]), max(ent.values(), default=now + add_sec))
            new_max = max(int(row["max_windows"]), int(order["max_windows"]))
            store.update_license(
                existing_key,
                {
                    "expires_at": new_exp,
                    "max_windows": new_max,
                    "plan": order["plan_id"] if row.get("plan") != "friend" else "friend",
                    "entitlements": ent,
                    "skip_max_windows": new_skip_w,
                    "revoked": 0,
                },
            )
            store.update_order(
                order["order_code"],
                {"status": "paid", "issued_key": existing_key, "tx_id": tx_id, "paid_at": now},
            )
            return existing_key

    new_key = _gen_key("WND")
    ent_new = {feat: now + add_sec}
    skip_new = set_skip_w if set_skip_w > 0 else add_skip_w
    store.insert_license(
        {
            "key": new_key,
            "plan": order["plan_id"],
            "max_windows": int(order["max_windows"]),
            "hwid": (order.get("hwid") or "").strip(),
            "hwid_resets": 0,
            "expires_at": now + add_sec,
            "active_session": "",
            "last_seen": 0,
            "note": f"QR Order {order['order_code']}",
            "revoked": 0,
            "created_at": now,
            "entitlements": ent_new,
            "skip_max_windows": skip_new,
        }
    )
    store.update_order(
        order["order_code"],
        {"status": "paid", "issued_key": new_key, "tx_id": tx_id, "paid_at": now},
    )
    return new_key


# --- Models ---
class ActivateReq(BaseModel):
    key: str
    hwid: str
    nonce: str = ""


class HeartbeatReq(BaseModel):
    key: str
    hwid: str
    session_token: str
    nonce: str = ""


class SkipPayloadReq(BaseModel):
    key: str
    hwid: str
    session_token: str
    nonce: str


class CreateOrderReq(BaseModel):
    plan_id: str
    hwid: str = ""
    existing_key: str = ""


class AdminCreateKeyReq(BaseModel):
    plan: str = "friend"
    max_windows: int = 99
    days: int = 30
    note: str = ""
    hwid: str = ""


class AdminExtendReq(BaseModel):
    days: int = 30
    max_windows: int | None = None


class AdminFeatureFlagReq(BaseModel):
    enabled: bool = True
    message: str = ""


# --- Public / Client Endpoints ---
@app.get("/api/health")
def health():
    out: dict[str, Any] = {"ok": True, "ts": _now(), "db": store.kind}
    err = getattr(store, "fallback_error", "")
    if err:
        out["mongo_error"] = err
    return out


_REL_CACHE: dict[str, Any] = {"ts": 0, "data": None}
GITHUB_REPO = os.environ.get("WINDY_GITHUB_REPO", "MinhNhat308/windy-app")
DEFAULT_RELEASE_VER = os.environ.get("WINDY_RELEASE_VERSION", "v1.3.5").strip() or "v1.3.5"
CUSTOM_DOWNLOAD_URL = os.environ.get("WINDY_DOWNLOAD_URL", "").strip()


@app.get("/api/release/latest")
def latest_release():
    """Lấy link tải trực tiếp .zip mới nhất qua update_manifest.json (không bị giới hạn rate-limit GitHub API)."""
    if CUSTOM_DOWNLOAD_URL:
        return {
            "ok": True,
            "version": DEFAULT_RELEASE_VER,
            "name": f"Windy VPT App {DEFAULT_RELEASE_VER}",
            "download_url": CUSTOM_DOWNLOAD_URL,
            "release_page": CUSTOM_DOWNLOAD_URL,
            "size_mb": 240.7,
            "published_at": "",
        }
    now = _now()
    if _REL_CACHE["data"] and (now - _REL_CACHE["ts"]) < 60:
        return _REL_CACHE["data"]
    import urllib.request

    fallback = {
        "ok": True,
        "version": DEFAULT_RELEASE_VER,
        "name": f"Windy VPT App {DEFAULT_RELEASE_VER}",
        "download_url": f"https://github.com/{GITHUB_REPO}/releases/download/{DEFAULT_RELEASE_VER}/Windy-VPT-Release-{DEFAULT_RELEASE_VER}.zip",
        "release_page": f"https://github.com/{GITHUB_REPO}/releases/latest",
        "size_mb": 240.7,
        "published_at": "",
    }
    # Ưu tiên 1: đọc update_manifest.json (không bị GitHub API rate-limit 60 req/h)
    try:
        m_req = urllib.request.Request(
            f"https://github.com/{GITHUB_REPO}/releases/latest/download/update_manifest.json",
            headers={"User-Agent": "windy-vpt-server"},
        )
        with urllib.request.urlopen(m_req, timeout=8) as resp:
            m = json.loads(resp.read().decode("utf-8-sig"))
        ver_raw = str(m.get("version") or "").strip()
        tag = f"v{ver_raw}" if ver_raw and not ver_raw.startswith("v") else (ver_raw or DEFAULT_RELEASE_VER)
        dl_url = str(m.get("package_url") or fallback["download_url"]).strip()
        data = {
            "ok": True,
            "version": tag,
            "name": f"Windy VPT App {tag}",
            "download_url": dl_url,
            "release_page": f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}",
            "size_mb": 240.7,
            "notes": str(m.get("notes") or "").strip(),
            "published_at": "",
        }
        _REL_CACHE["ts"] = now
        _REL_CACHE["data"] = data
        return data
    except Exception:
        pass
    # Ưu tiên 2: fallback GitHub Releases API
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "windy-vpt-server"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
        tag = str(rel.get("tag_name") or DEFAULT_RELEASE_VER)
        dl_url = fallback["download_url"]
        size_mb = 240.7
        for a in rel.get("assets") or []:
            nm = str(a.get("name") or "").lower()
            if nm.endswith(".zip") or nm.endswith(".exe"):
                dl_url = a.get("browser_download_url") or dl_url
                size_mb = round(float(a.get("size") or 0) / (1024 * 1024), 1)
                break
        data = {
            "ok": True,
            "version": tag,
            "name": str(rel.get("name") or f"Windy VPT App {tag}"),
            "download_url": dl_url,
            "release_page": str(rel.get("html_url") or fallback["release_page"]),
            "size_mb": size_mb or 240.7,
            "published_at": str(rel.get("published_at") or ""),
        }
        _REL_CACHE["ts"] = now
        _REL_CACHE["data"] = data
        return data
    except Exception:
        return fallback


@app.get("/download")
def direct_download():
    """Tải thẳng file .zip bản mới nhất — không nhảy sang trang GitHub."""
    from fastapi.responses import RedirectResponse
    info = latest_release()
    return RedirectResponse(url=info["download_url"], status_code=302)


@app.get("/api/plans")
def get_plans():
    return {
        "ok": True,
        "bank": {"bin": BANK_BIN, "name": BANK_NAME, "account": BANK_ACCOUNT, "owner": BANK_OWNER},
        "features": FEATURE_META,
        "plans": list(PLANS.values()),
    }


@app.get("/api/features/status")
def features_status(nonce: str = Query(default="")):
    """Trả danh sách tính năng đang tạm tắt/bảo trì (có chữ ký Ed25519 chống giả mạo)."""
    disabled = _get_disabled_features()
    signed_obj = {"disabled_features": disabled, "nonce": nonce.strip(), "ts": _now()}
    return {
        "ok": True,
        **signed_obj,
        "ed25519_sig": _ed25519_sign(signed_obj),
    }


@app.post("/api/license/activate")
def activate_license(body: ActivateReq):
    key = body.key.strip().upper()
    hwid = body.hwid.strip().upper()
    if not key or not hwid:
        raise HTTPException(status_code=400, detail="Thiếu Key hoặc Mã máy (HWID)")

    row = store.get_license(key)
    if row is None:
        raise HTTPException(status_code=404, detail="Key không tồn tại")
    if int(row.get("revoked") or 0):
        raise HTTPException(status_code=403, detail="Key đã bị thu hồi")
    now = _now()
    if int(row["expires_at"]) <= now:
        raise HTTPException(status_code=403, detail="Key đã hết hạn — vui lòng gia hạn qua QR")

    bound_hwid = (row.get("hwid") or "").strip().upper()
    if bound_hwid and bound_hwid != hwid:
        raise HTTPException(
            status_code=403,
            detail=f"Key này đã gắn với máy khác ({bound_hwid[:12]}...). Liên hệ Admin để reset HWID.",
        )

    session_token = secrets.token_hex(24)
    store.update_license(key, {"hwid": hwid, "active_session": session_token, "last_seen": now})
    max_w = int(row["max_windows"])
    exp = int(row["expires_at"])
    ent, skip_w = _resolve_entitlements(row, now)
    disabled = _get_disabled_features()
    nonce = (body.nonce or "").strip()
    signed_obj = {
        "key": key,
        "hwid": hwid,
        "plan": row["plan"],
        "max_windows": max_w,
        "skip_max_windows": skip_w,
        "entitlements": ent,
        "expires_at": exp,
        "session_token": session_token,
        "nonce": nonce,
    }
    return {
        "ok": True,
        **signed_obj,
        "disabled_features": disabled,
        "days_left": max(0, round((exp - now) / 86400, 1)),
        "signature": _sign_license(key, hwid, max_w, exp, session_token),
        "ed25519_sig": _ed25519_sign(signed_obj),
    }


@app.post("/api/license/heartbeat")
def heartbeat(body: HeartbeatReq):
    key = body.key.strip().upper()
    hwid = body.hwid.strip().upper()
    tok = body.session_token.strip()
    row = store.get_license(key)
    if row is None or int(row.get("revoked") or 0):
        return {"ok": False, "reason": "Key không hợp lệ hoặc đã bị thu hồi"}
    now = _now()
    if int(row["expires_at"]) <= now:
        return {"ok": False, "reason": "Key đã hết hạn"}
    if (row.get("hwid") or "").strip().upper() != hwid:
        return {"ok": False, "reason": "Sai mã máy (HWID)"}
    if (row.get("active_session") or "") != tok:
        return {"ok": False, "reason": "Key đang được mở ở phiên khác"}
    store.update_license(key, {"last_seen": now})
    ent, skip_w = _resolve_entitlements(row, now)
    disabled = _get_disabled_features()
    nonce = (body.nonce or "").strip()
    signed_obj = {
        "key": key,
        "hwid": hwid,
        "plan": row["plan"],
        "max_windows": int(row["max_windows"]),
        "skip_max_windows": skip_w,
        "entitlements": ent,
        "expires_at": int(row["expires_at"]),
        "nonce": nonce,
    }
    resp_hb: dict[str, Any] = {
        "ok": True,
        **signed_obj,
        "days_left": max(0, round((int(row["expires_at"]) - now) / 86400, 1)),
        "ed25519_sig": _ed25519_sign(signed_obj),
    }
    # Chỉ gửi key `disabled_features` trong heartbeat khi có tính năng đang tắt (cứu 100% client v1.5.12 không bị deadlock khi bình thường!)
    if disabled:
        resp_hb["disabled_features"] = disabled
    return resp_hb


@app.post("/api/license/skip-payload")
def get_skip_payload(body: SkipPayloadReq):
    """Phát gói cấu hình Skip Animation đã mã hóa AES-256-GCM + ký Ed25519 cho phiên đã xác thực."""
    disabled = _get_disabled_features()
    if "skip_anim" in disabled:
        raise HTTPException(status_code=503, detail=disabled["skip_anim"])
    key = body.key.strip().upper()
    hwid = body.hwid.strip().upper()
    tok = body.session_token.strip()
    nonce = body.nonce.strip()
    if not key or not hwid or not tok or len(nonce) < 12:
        raise HTTPException(status_code=400, detail="Thiếu tham số xác thực phiên Skip")
    row = store.get_license(key)
    if row is None or int(row.get("revoked") or 0):
        raise HTTPException(status_code=403, detail="Key không hợp lệ hoặc đã bị thu hồi")
    now = _now()
    if int(row["expires_at"]) <= now:
        raise HTTPException(status_code=403, detail="Key đã hết hạn")
    if (row.get("hwid") or "").strip().upper() != hwid:
        raise HTTPException(status_code=403, detail="Sai mã máy (HWID)")
    if (row.get("active_session") or "") != tok:
        raise HTTPException(status_code=403, detail="Phiên bản quyền không hợp lệ")
    ent, skip_w = _resolve_entitlements(row, now)
    if int(ent.get("skip_anim") or 0) <= now or skip_w <= 0:
        raise HTTPException(status_code=403, detail="Key chưa có gói Skip Animation hoặc đã hết hạn")
    if not SKIP_PAYLOAD_B64:
        raise HTTPException(status_code=503, detail="Server chưa cấu hình WINDY_SKIP_PAYLOAD_B64")

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aes_key = hashlib.sha256(f"WINDY-SKIP-V1|{tok}|{hwid}|{nonce}".encode("utf-8")).digest()
    iv = os.urandom(12)
    ct = AESGCM(aes_key).encrypt(iv, SKIP_PAYLOAD_B64.encode("ascii"), nonce.encode("utf-8"))
    iv_b64 = base64.b64encode(iv).decode("ascii")
    ct_b64 = base64.b64encode(ct).decode("ascii")
    signed_obj = {
        "key": key,
        "hwid": hwid,
        "nonce": nonce,
        "iv": iv_b64,
        "ct": ct_b64,
        "skip_max_windows": skip_w,
    }
    return {
        "ok": True,
        **signed_obj,
        "ed25519_sig": _ed25519_sign(signed_obj),
    }


@app.post("/api/order/create")
def create_order(body: CreateOrderReq):
    plan = PLANS.get(body.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Gói không hợp lệ")
    order_code = _gen_order_code()
    now = _now()
    store.insert_order(
        {
            "order_code": order_code,
            "plan_id": plan["id"],
            "max_windows": int(plan["max_windows"]),
            "days": int(plan["days"]),
            "amount_vnd": int(plan["amount_vnd"]),
            "hwid": body.hwid.strip().upper(),
            "existing_key": body.existing_key.strip().upper(),
            "status": "pending",
            "issued_key": "",
            "tx_id": "",
            "created_at": now,
            "paid_at": 0,
        }
    )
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
    row = store.get_order(order_code.strip().upper())
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng")
    return {
        "ok": True,
        "order_code": row["order_code"],
        "status": row["status"],
        "plan_id": row["plan_id"],
        "max_windows": int(row["max_windows"]),
        "amount_vnd": int(row["amount_vnd"]),
        "issued_key": row.get("issued_key") or "",
        "paid_at": int(row.get("paid_at") or 0),
    }


# --- SePay / Casso Auto Payment Webhook ---
def _verify_sepay_auth(raw_body: bytes, authorization: str | None, sig_header: str | None) -> bool:
    if not WEBHOOK_SECRET:
        return True
    if authorization:
        provided = authorization.replace("Apikey ", "").replace("Bearer ", "").strip()
        if hmac.compare_digest(provided, WEBHOOK_SECRET):
            return True
    if sig_header:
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
    raw_body = await request.body()
    sig_header = x_sepay_signature or x_signature or x_webhook_signature
    if not _verify_sepay_auth(raw_body, authorization, sig_header):
        raise HTTPException(status_code=401, detail="Invalid webhook signature or secret")

    payload = json.loads(raw_body.decode("utf-8"))
    txs = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), list) else [payload]

    processed = []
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
        order = store.get_order(code)
        if order is None or order["status"] == "paid":
            continue
        if amount < int(order["amount_vnd"]):
            continue
        issued_key = _issue_or_extend_for_order(order, tx_id)
        processed.append({"order_code": code, "key": issued_key, "amount": amount})
    return {"ok": True, "success": True, "processed": processed}


# --- Admin API ---
@app.get("/api/admin/overview")
def admin_overview(x_admin_token: str | None = Header(default=None), token: str | None = Query(default=None)):
    _require_admin(x_admin_token or token)
    now = _now()
    lics = store.list_licenses()
    for l in lics:
        l["online"] = bool(l.get("last_seen") and (now - int(l["last_seen"])) < 120)
        l["expired"] = int(l["expires_at"]) <= now
    ords = store.list_orders(100)
    raw_flags = store.get_feature_flags()
    flags_list = []
    for fid, fname in CONTROLLABLE_FEATURES:
        row = raw_flags.get(fid)
        flags_list.append({
            "feature": fid,
            "name": fname,
            "enabled": bool(row.get("enabled", True)) if row else True,
            "message": str(row.get("message") or "") if row else "",
            "updated_at": int(row.get("updated_at") or 0) if row else 0,
        })
    return {"ok": True, "db": store.kind, "licenses": lics, "orders": ords, "feature_flags": flags_list}


@app.post("/api/admin/features/{feature}")
def admin_set_feature_flag(feature: str, body: AdminFeatureFlagReq, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    fid = feature.strip()
    if fid not in CONTROLLABLE_FEATURE_IDS:
        raise HTTPException(status_code=400, detail=f"Tính năng '{fid}' không hợp lệ")
    store.set_feature_flag(fid, bool(body.enabled), (body.message or "").strip(), _now())
    return {"ok": True, "feature": fid, "enabled": bool(body.enabled), "message": (body.message or "").strip()}


@app.post("/api/admin/keys")
def admin_create_key(body: AdminCreateKeyReq, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    now = _now()
    key = _gen_key("VIP" if body.plan == "friend" else "WND")
    exp = now + max(1, int(body.days)) * 86400
    max_w = max(1, int(body.max_windows))
    ent: dict[str, int] = {}
    skip_w = 0
    if body.plan == "friend":
        ent = {f: exp for f in ALL_FEATURES}
        skip_w = 99
    elif body.plan in PLANS:
        p = PLANS[body.plan]
        feat = str(p.get("feature") or "")
        if feat in ALL_FEATURES:
            ent = {feat: exp}
        if feat == "skip_anim":
            skip_w = max(5, int(body.max_windows) if int(body.max_windows) >= 5 else int(p.get("skip_windows") or 5))
        max_w = 99
    store.insert_license(
        {
            "key": key,
            "plan": body.plan,
            "max_windows": max_w,
            "hwid": body.hwid.strip().upper(),
            "hwid_resets": 0,
            "expires_at": exp,
            "active_session": "",
            "last_seen": 0,
            "note": body.note.strip(),
            "revoked": 0,
            "created_at": now,
            "entitlements": ent,
            "skip_max_windows": skip_w,
        }
    )
    return {"ok": True, "key": key, "expires_at": exp, "max_windows": max_w, "entitlements": ent, "skip_max_windows": skip_w}


@app.post("/api/admin/keys/{key}/reset-hwid")
def admin_reset_hwid(key: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    store.update_license(key.strip().upper(), {"hwid": "", "active_session": ""}, inc={"hwid_resets": 1})
    return {"ok": True}


@app.post("/api/admin/keys/{key}/extend")
def admin_extend_key(key: str, body: AdminExtendReq, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    k = key.strip().upper()
    row = store.get_license(k)
    if row is None:
        raise HTTPException(status_code=404, detail="Key không tồn tại")
    base_exp = max(int(row["expires_at"]), _now())
    new_exp = base_exp + int(body.days) * 86400
    new_max = int(body.max_windows) if body.max_windows is not None else int(row["max_windows"])
    store.update_license(k, {"expires_at": new_exp, "max_windows": new_max, "revoked": 0})
    return {"ok": True, "expires_at": new_exp, "max_windows": new_max}


@app.post("/api/admin/keys/{key}/revoke")
def admin_revoke_key(key: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    store.update_license(key.strip().upper(), {"revoked": 1, "active_session": ""})
    return {"ok": True}


@app.post("/api/admin/orders/{order_code}/approve")
def admin_approve_order(order_code: str, x_admin_token: str | None = Header(default=None)):
    _require_admin(x_admin_token)
    order = store.get_order(order_code.strip().upper())
    if order is None:
        raise HTTPException(status_code=404, detail="Không thấy đơn")
    if order["status"] == "paid":
        return {"ok": True, "key": order["issued_key"], "already_paid": True}
    key = _issue_or_extend_for_order(order, f"manual-{_now()}")
    return {"ok": True, "key": key}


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
  <div class="card row" id="login_box">
    <input id="tok" type="password" placeholder="Nhập mật khẩu Admin Token..." autocomplete="current-password" style="min-width:260px" onkeydown="if(event.key==='Enter')loadAll()" />
    <button onclick="loadAll()">Đăng nhập</button>
    <button id="btn_logout" class="danger" style="display:none" onclick="logout()">Đăng xuất</button>
    <span id="msg" style="color:#fbbf24;font-size:13px">Vui lòng nhập Admin Token để truy cập.</span>
  </div>

  <div id="admin_panel" style="display:none">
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
        <option value="friend">Tặng bạn bè (VIP Toàn quyền 6 gói + 99 CS)</option>
        <option value="daily_pack_30d">Q Ngày + Pet + KNS</option>
        <option value="train_oc_30d">Train Ốc</option>
        <option value="train_svhd_30d">Train SVHD</option>
        <option value="train_thai_co_30d">Train Thái Cổ</option>
        <option value="tbd_30d">Tàng Bảo Đồ</option>
        <option value="skip_5_90d">Skip Animate (5 cửa sổ)</option>
      </select>
      <select id="c_win">
        <option value="99">Không giới hạn cửa sổ (VIP / Gói thường)</option>
        <option value="5">5 cửa sổ Skip Animate</option>
        <option value="10">10 cửa sổ Skip Animate</option>
        <option value="15">15 cửa sổ Skip Animate</option>
        <option value="20">20 cửa sổ Skip Animate</option>
      </select>
      <input id="c_days" type="number" min="1" value="30" style="width:90px" /> ngày
      <input id="c_note" placeholder="Tên bạn bè / ghi chú..." style="min-width:220px" />
      <button class="ok" onclick="createKey()">+ Tạo Key tùy chọn</button>
    </div>
    <div id="created" style="margin-top:10px"></div>
  </div>

  <div class="card">
    <h3 style="margin:0 0 8px">Bật / Tắt bảo trì từng tính năng từ xa (Remote Kill-Switch)</h3>
    <div style="font-size:12px;color:#94a3b8;margin-bottom:8px">Khi tắt 1 tính năng tại đây, toàn bộ máy khách sẽ tự khóa &amp; tự dừng tính năng đó trong tối đa 45 giây (không cần cập nhật .exe).</div>
    <table>
      <thead><tr><th>Tính năng</th><th>Trạng thái</th><th>Thông báo bảo trì gửi tới khách</th><th>Thao tác</th></tr></thead>
      <tbody id="tb_flags"></tbody>
    </table>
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
</div>
<script>
const $ = id => document.getElementById(id);
const savedTok = sessionStorage.getItem("wnd_adm_tok") || "";
$("tok").value = savedTok;
const hdr = () => ({ "Content-Type": "application/json", "X-Admin-Token": $("tok").value.trim() });
const fmtDate = ts => new Date(ts * 1000).toLocaleString("vi-VN");

function logout() {
  sessionStorage.removeItem("wnd_adm_tok");
  $("tok").value = "";
  $("admin_panel").style.display = "none";
  $("btn_logout").style.display = "none";
  $("tb_lic").innerHTML = "";
  $("tb_ord").innerHTML = "";
  $("msg").textContent = "Đã đăng xuất.";
}

async function loadAll() {
  const tok = $("tok").value.trim();
  if (!tok) {
    $("admin_panel").style.display = "none";
    $("msg").textContent = "Vui lòng nhập Admin Token!";
    return;
  }
  $("msg").textContent = "Đang xác thực...";
  const r = await fetch("/api/admin/overview", { headers: hdr() });
  if (!r.ok) {
    sessionStorage.removeItem("wnd_adm_tok");
    $("admin_panel").style.display = "none";
    $("btn_logout").style.display = "none";
    $("msg").textContent = "Sai Admin Token!";
    return;
  }
  sessionStorage.setItem("wnd_adm_tok", tok);
  $("admin_panel").style.display = "block";
  $("btn_logout").style.display = "inline-block";
  const d = await r.json();
  $("msg").textContent = `Đã đăng nhập · DB: ${d.db} · ${d.licenses.length} key, ${d.orders.length} đơn.`;
  $("tb_flags").innerHTML = (d.feature_flags || []).map(f => `
    <tr>
      <td><b>${f.name}</b><br/><code style="font-size:11px">${f.feature}</code></td>
      <td>${f.enabled ? '<span class="badge on">Đang mở</span>' : '<span class="badge bad">Đang tắt / Bảo trì</span>'}</td>
      <td><input id="fm_${f.feature}" value="${(f.message || '').replace(/"/g, '&quot;')}" placeholder="VD: Đang bảo trì cập nhật theo game..." style="width:100%;min-width:240px" /></td>
      <td class="row">
        ${f.enabled
          ? `<button class="danger" onclick="toggleFeature('${f.feature}', false)">Tắt / Bảo trì</button>`
          : `<button class="ok" onclick="toggleFeature('${f.feature}', true)">Mở lại</button>`}
      </td>
    </tr>`).join("");
  $("tb_lic").innerHTML = d.licenses.map(l => `
    <tr>
      <td><code>${l.key}</code></td>
      <td>${l.plan} · <b>${(l.skip_max_windows || 0) >= 99 ? 'VIP (∞ CS)' : (l.skip_max_windows || 0) > 0 ? `Skip ${l.skip_max_windows} CS` : 'Không giới hạn CS'}</b></td>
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
async function toggleFeature(fid, enabled) {
  const msg = ($("fm_" + fid)?.value || "").trim();
  await fetch(`/api/admin/features/${fid}`, {
    method: "POST", headers: hdr(),
    body: JSON.stringify({ enabled, message: msg })
  });
  loadAll();
}
if (savedTok) loadAll();
</script>
</body>
</html>
"""


LANDING_HTML = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Windy VPT — Auto Vua Pháp Thuật Thông Minh & Chạy Nền</title>
<style>
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; background: radial-gradient(circle at top, #172554 0%, #090d1a 55%, #050811 100%); color:#f1f5f9; min-height:100vh; }
  .wrap { max-width:1060px; margin:0 auto; padding:28px 18px 64px; }
  nav { display:flex; align-items:center; justify-content:space-between; margin-bottom:44px; }
  .brand { font-weight:800; font-size:20px; letter-spacing:-0.02em; color:#38bdf8; display:flex; align-items:center; gap:8px; }
  .pill { font-size:12px; padding:4px 10px; border-radius:999px; background:rgba(56,189,248,0.14); color:#7dd3fc; border:1px solid rgba(56,189,248,0.3); }
  .hero { text-align:center; padding:26px 12px 42px; }
  .hero h1 { font-size:clamp(30px,5vw,48px); margin:14px 0 12px; line-height:1.12; background:linear-gradient(90deg,#fff,#7dd3fc,#38bdf8); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
  .hero p { color:#94a3b8; font-size:16px; max-width:650px; margin:0 auto 28px; line-height:1.6; }
  .dl-box { display:flex; flex-direction:column; align-items:center; gap:10px; }
  .btn-dl { display:inline-flex; align-items:center; gap:10px; padding:16px 34px; border-radius:16px; background:linear-gradient(135deg,#0284c7,#2563eb); color:#fff; font-weight:700; font-size:17px; text-decoration:none; box-shadow:0 12px 35px rgba(37,99,235,0.45); transition:transform .15s, box-shadow .15s; }
  .btn-dl:hover { transform:translateY(-2px); box-shadow:0 16px 42px rgba(56,189,248,0.55); }
  .meta { font-size:13px; color:#94a3b8; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:14px; margin:34px 0 46px; }
  .feat { background:rgba(30,41,59,0.55); border:1px solid rgba(148,163,184,0.16); border-radius:16px; padding:18px; backdrop-filter:blur(8px); }
  .feat h3 { margin:0 0 6px; font-size:15px; color:#e2e8f0; }
  .feat p { margin:0; font-size:13px; color:#94a3b8; line-height:1.5; }
  .sec-title { text-align:center; font-size:24px; margin:0 0 8px; }
  .sec-sub { text-align:center; color:#94a3b8; font-size:14px; margin:0 0 24px; }
  .prices { display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:16px; }
  .pcard { background:rgba(15,23,42,0.8); border:1px solid rgba(148,163,184,0.2); border-radius:18px; padding:22px; display:flex; flex-direction:column; justify-content:space-between; }
  .pcard.hot { border-color:#38bdf8; box-shadow:0 0 30px rgba(56,189,248,0.18); }
  .pcard .price { font-size:28px; font-weight:800; color:#38bdf8; margin:10px 0 6px; }
  .pcard ul { padding-left:18px; margin:10px 0 18px; color:#cbd5e1; font-size:13px; line-height:1.7; }
  .btn-buy { width:100%; padding:11px; border-radius:12px; border:none; background:#0ea5e9; color:#fff; font-weight:700; font-size:14px; cursor:pointer; }
  .btn-buy:hover { background:#0284c7; }
  .modal-bg { position:fixed; inset:0; background:rgba(0,0,0,0.72); display:none; align-items:center; justify-content:center; padding:16px; z-index:99; backdrop-filter:blur(4px); }
  .modal { background:#0f172a; border:1px solid #334155; border-radius:18px; max-width:420px; width:100%; padding:22px; text-align:center; }
  .modal img { width:220px; height:220px; background:#fff; padding:6px; border-radius:14px; margin:12px 0; }
  code { background:#1e293b; padding:3px 8px; border-radius:6px; color:#fbbf24; font-weight:700; }
  footer { text-align:center; margin-top:52px; font-size:12px; color:#64748b; }
</style>
</head>
<body>
<div class="wrap">
  <nav>
    <div class="brand">⚡ Windy VPT <span class="pill" id="ver_pill">Auto Update</span></div>
    <a href="#pricing" style="color:#7dd3fc;text-decoration:none;font-size:14px;font-weight:600">Bảng giá & Mua Key</a>
  </nav>

  <section class="hero">
    <span class="pill">Chạy nền không chiếm chuột · Tự động cập nhật</span>
    <h1>Auto Vua Pháp Thuật<br/>Mượt, Chuẩn & Nhanh Nhất</h1>
    <p>Hỗ trợ đầy đủ Auto Thái Cổ, Sinh Vật Hải Dương (Đảo Key tổ đội), Bắt Pet & Dung Hợp Pet, Auto Q Ngày, Tối ưu giảm lag. Mở nhiều tab game chơi thoải mái, cấp Key tự động qua VietQR trong 10 giây.</p>
    <div class="dl-box">
      <a id="dl_btn" class="btn-dl" href="/download">
        ⬇ Tải Windy VPT mới nhất
      </a>
      <div class="meta" id="dl_meta">Đang kiểm tra phiên bản mới nhất...</div>
    </div>
  </section>

  <section class="grid">
    <div class="feat"><h3>⚡ Chạy nền 100% (PostMessage)</h3><p>Không chiếm chuột, không cướp tiêu điểm — bạn vừa xem phim làm việc vừa treo auto thoải mái.</p></div>
    <div class="feat"><h3>🎯 Tele chuẩn 0.0 & Đọc RAM</h3><p>Nhận diện trạng thái trận qua RAM tức thì, bỏ thời gian chờ thừa, tự bấm Auto ngay khi vào trận.</p></div>
    <div class="feat"><h3>🐾 Bắt Pet & Dung Hợp chuẩn xác</h3><p>Tự phân loại phẩm chất Trắng/Lục/Lam, ghép đúng 5 con cùng loài, chỉ dùng đồ bắt khi tỷ lệ thấp.</p></div>
    <div class="feat"><h3>🔄 Tự động cập nhật (Auto-Update)</h3><p>Mỗi khi có bản vá lỗi hoặc sự kiện mới, App tự báo cập nhật — không cần tải lại thủ công.</p></div>
  </section>

  <section id="pricing">
    <h2 class="sec-title">Bảng giá License Key</h2>
    <p class="sec-sub">Thanh toán VietQR Techcombank tự động 24/7 — cấp Key ngay sau 5–15 giây</p>
    <div class="prices" id="price_grid"></div>
  </section>

  <footer>Windy VPT Ops · Hỗ trợ thanh toán VietQR tự động 24/7</footer>
</div>

<div class="modal-bg" id="qr_modal">
  <div class="modal">
    <h3 id="m_title" style="margin:0 0 4px;color:#38bdf8">Thanh toán VietQR</h3>
    <div id="m_sub" style="font-size:13px;color:#94a3b8"></div>
    <img id="m_img" src="" alt="VietQR" />
    <div style="font-size:13px;line-height:1.7">
      <div>Ngân hàng: <b id="m_bank"></b> · STK: <code id="m_acc"></code></div>
      <div>Số tiền: <b id="m_amt" style="color:#4ade80"></b></div>
      <div>Nội dung CK: <code id="m_code"></code></div>
    </div>
    <div id="m_status" style="margin-top:12px;font-size:13px;color:#fbbf24">⏳ Đang tự động chờ giao dịch...</div>
    <button onclick="closeModal()" style="margin-top:14px;padding:8px 18px;border-radius:10px;border:1px solid #475569;background:#1e293b;color:#e2e8f0;cursor:pointer">Đóng</button>
  </div>
</div>

<script>
let pollId = null;
fetch("/api/release/latest").then(r => r.json()).then(d => {
  const btn = document.getElementById("dl_btn");
  btn.href = "/download";
  document.getElementById("ver_pill").textContent = d.version || "Latest";
  btn.textContent = `⬇ Tải ngay Windy VPT (${d.version || "mới nhất"})`;
  document.getElementById("dl_meta").textContent = d.size_mb
    ? `Windows 10/11 · ${d.size_mb} MB · Tải thẳng file .zip (không nhảy trang · giải nén chạy ngay)`
    : `Windows 10/11 · Tải thẳng file .zip (không nhảy trang · giải nén chạy ngay)`;
}).catch(() => {});

fetch("/api/plans").then(r => r.json()).then(d => {
  const grid = document.getElementById("price_grid");
  grid.innerHTML = (d.plans || []).map((p, idx) => `
    <div class="pcard ${p.id === 'team3_30' ? 'hot' : ''}">
      <div>
        <div style="font-weight:700;font-size:16px">${p.name}</div>
        <div class="price">${Number(p.amount_vnd).toLocaleString('vi-VN')}đ</div>
        <div style="font-size:12px;color:#94a3b8">${p.days} ngày · ${p.max_windows >= 99 ? 'Không giới hạn cửa sổ' : p.max_windows + ' cửa sổ auto cùng lúc'}</div>
        <ul>
          <li>${p.desc}</li>
          <li>Vẫn mở nhiều tab game chơi tay tự do</li>
          <li>Cấp Key tự động trong 10 giây</li>
        </ul>
      </div>
      <button class="btn-buy" onclick="buyPlan('${p.id}')">Mua ngay bằng QR</button>
    </div>`).join("");
});

async function buyPlan(planId) {
  const r = await fetch("/api/order/create", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({ plan_id: planId }) });
  const d = await r.json();
  if (!d.ok) return alert(d.detail || "Lỗi tạo đơn");
  document.getElementById("m_title").textContent = d.plan.name;
  document.getElementById("m_sub").textContent = "Quét mã QR bằng app ngân hàng để nhận Key tự động";
  document.getElementById("m_img").src = d.qr_url;
  document.getElementById("m_bank").textContent = d.bank_name;
  document.getElementById("m_acc").textContent = d.bank_account;
  document.getElementById("m_amt").textContent = Number(d.amount_vnd).toLocaleString("vi-VN") + "đ";
  document.getElementById("m_code").textContent = d.order_code;
  document.getElementById("m_status").innerHTML = "⏳ Đang tự động chờ giao dịch...";
  document.getElementById("qr_modal").style.display = "flex";
  if (pollId) clearInterval(pollId);
  pollId = setInterval(async () => {
    const s = await fetch("/api/order/status/" + d.order_code).then(x => x.json()).catch(() => null);
    if (s && s.status === "paid" && s.issued_key) {
      clearInterval(pollId);
      document.getElementById("m_status").innerHTML =
        `<div style="color:#4ade80;font-weight:700">✅ Thanh toán thành công! Key của bạn:<br/><code style="font-size:16px">${s.issued_key}</code><br/><span style="font-size:12px;color:#cbd5e1">Copy Key này dán vào mục Bản quyền trong App nhé!</span></div>`;
    }
  }, 3000);
}
function closeModal() {
  if (pollId) clearInterval(pollId);
  document.getElementById("qr_modal").style.display = "none";
}
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def landing_page():
    return LANDING_HTML


@app.get("/admin", response_class=HTMLResponse)
def admin_page():
    return ADMIN_HTML
