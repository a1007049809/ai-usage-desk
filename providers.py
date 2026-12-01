"""本机读取 Cursor / Grok Bot / Antigravity 用量（不上传、不写回凭据）。"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import os
import sqlite3
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


USER_AGENT = "AI-Usage-Desk/1.2 (Local-Only)"
CURSOR_CLIENT_ID = "KbZUR41cY7W6zRSdpSUJ7I7mLYBKOCmB"
CURSOR_USAGE_URL = (
    "https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage"
)
CURSOR_TOKEN_URL = "https://api2.cursor.sh/oauth/token"
GROK_BOT_USAGE_URL = (
    "https://api2.cursor.sh/aiserver.v1.DashboardService/GetSandUsageStatus"
)


@dataclass
class QuotaLine:
    label: str
    used_percent: float | None = None
    remaining_percent: float | None = None
    reset_text: str = ""
    detail: str = ""


@dataclass
class ProviderResult:
    provider_id: str
    name: str
    ok: bool
    plan: str = ""
    email: str = ""
    mode_label: str = "本机读取"
    status: str = "ok"  # ok | warn | error
    summary: str = ""
    used_percent: float = 0.0
    # 圆环数字；None 时用 used_percent。Antigravity 填剩余%以对齐官方
    ring_percent: float | None = None
    reset_text: str = ""
    lines: list[QuotaLine] = field(default_factory=list)
    updated_at: str = ""
    error: str = ""


def _now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _format_duration(seconds: float) -> str:
    if seconds <= 0:
        return "已到重置时间"
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}天 {hours}小时后重置"
    if hours > 0:
        return f"{hours}小时 {mins}分后重置"
    return f"{max(1, mins)}分钟后重置"


def _parse_reset(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        if isinstance(value, (int, float)) or (
            isinstance(value, str) and value.strip().isdigit()
        ):
            ts = float(value)
            if ts > 1e12:
                ts /= 1000.0
            return _format_duration(ts - time.time())
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return _format_duration(dt.timestamp() - time.time())
    except Exception:
        return str(value)[:32]


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 12,
    insecure_ssl: bool = False,
) -> Any:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    data = None
    if body is not None or method.upper() == "POST":
        data = json.dumps(body if body is not None else {}).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())
    context = ssl._create_unverified_context() if insecure_ssl else None
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_unprotect(data: bytes) -> bytes:
    blob_in = DATA_BLOB(
        len(data),
        ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)),
    )
    blob_out = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _load_chromium_aes_key(local_state_path: Path) -> bytes:
    state = json.loads(local_state_path.read_text(encoding="utf-8"))
    enc_b64 = ((state.get("os_crypt") or {}).get("encrypted_key"))
    if not isinstance(enc_b64, str) or not enc_b64:
        raise ValueError(f"缺少 os_crypt.encrypted_key: {local_state_path}")
    raw = base64.b64decode(enc_b64)
    if not raw.startswith(b"DPAPI"):
        raise ValueError("encrypted_key 不是 DPAPI 格式")
    return _dpapi_unprotect(raw[5:])


def _aesgcm_decrypt_v10(token_b64: str, aes_key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    raw = base64.b64decode(token_b64)
    if not raw.startswith(b"v10"):
        raise ValueError("密文缺少 v10 前缀")
    payload = raw[3:]
    if len(payload) < 13:
        raise ValueError("密文过短")
    return AESGCM(aes_key).decrypt(payload[:12], payload[12:], None)


def _decrypt_cursor_safe_storage(value: str, aes_key: bytes) -> str:
    if value.startswith("cursor-safe-storage:v1:"):
        blob_b64 = value.split(":", 2)[2]
        return _aesgcm_decrypt_v10(blob_b64, aes_key).decode("utf-8")
    # 兼容旧版明文 JWT
    return value


# ─── Cursor ───────────────────────────────────────────────


def _cursor_paths() -> tuple[Path, Path]:
    appdata = Path(os.environ.get("APPDATA", ""))
    return (
        appdata / "Cursor" / "User" / "globalStorage" / "state.vscdb",
        appdata / "Cursor" / "Local State",
    )


def _load_cursor_tokens() -> tuple[str, str, str, str]:
    db_path, local_state = _cursor_paths()
    if not db_path.exists():
        raise FileNotFoundError("未找到 Cursor 登录库，请先登录 Cursor")
    if not local_state.exists():
        raise FileNotFoundError("未找到 Cursor Local State")

    aes_key = _load_chromium_aes_key(local_state)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        def get(key: str) -> str:
            row = conn.execute(
                "SELECT value FROM ItemTable WHERE key = ?", (key,)
            ).fetchone()
            return row[0] if row and isinstance(row[0], str) else ""

        access_enc = get("cursorAuth/accessToken")
        refresh_enc = get("cursorAuth/refreshToken")
        email = get("cursorAuth/cachedEmail")
        plan = get("cursorAuth/stripeMembershipType")
    finally:
        conn.close()

    if not access_enc:
        raise RuntimeError("Cursor 未登录（缺少 accessToken）")

    access = _decrypt_cursor_safe_storage(access_enc, aes_key)
    refresh = _decrypt_cursor_safe_storage(refresh_enc, aes_key) if refresh_enc else ""
    return access, refresh, email, plan


def _refresh_cursor_access(refresh_token: str) -> str | None:
    if not refresh_token:
        return None
    try:
        data = _http_json(
            CURSOR_TOKEN_URL,
            method="POST",
            body={
                "grant_type": "refresh_token",
                "client_id": CURSOR_CLIENT_ID,
                "refresh_token": refresh_token,
            },
        )
    except Exception:
        return None
    if data.get("shouldLogout"):
        return None
    token = data.get("access_token")
    return token if isinstance(token, str) and token else None


def fetch_cursor() -> ProviderResult:
    name = "Cursor"
    try:
        access, refresh, email, plan = _load_cursor_tokens()
        try:
            usage = _http_json(
                CURSOR_USAGE_URL,
                method="POST",
                token=access,
                body={},
                headers={"Connect-Protocol-Version": "1"},
            )
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            fresh = _refresh_cursor_access(refresh)
            if not fresh:
                return ProviderResult(
                    provider_id="cursor",
                    name=name,
                    ok=False,
                    plan=plan,
                    email=email,
                    status="error",
                    summary="登录已失效，请在 Cursor 重新登录",
                    error="auth_expired",
                    updated_at=_now_str(),
                )
            usage = _http_json(
                CURSOR_USAGE_URL,
                method="POST",
                token=fresh,
                body={},
                headers={"Connect-Protocol-Version": "1"},
            )

        plan_usage = usage.get("planUsage") or {}
        total_pct = plan_usage.get("totalPercentUsed")
        auto_pct = plan_usage.get("autoPercentUsed")
        api_pct = plan_usage.get("apiPercentUsed")
        if not isinstance(total_pct, (int, float)):
            limit = float(plan_usage.get("limit") or 0)
            remaining = plan_usage.get("remaining")
            included = float(plan_usage.get("includedSpend") or 0)
            if isinstance(remaining, (int, float)) and limit > 0:
                total_pct = max(0.0, min(100.0, (limit - float(remaining)) / limit * 100.0))
            elif limit > 0:
                total_pct = max(0.0, min(100.0, included / limit * 100.0))
            else:
                total_pct = 0.0

        cycle_end = usage.get("billingCycleEnd")
        reset_text = _parse_reset(cycle_end) or "按计费周期重置"
        display = usage.get("displayMessage") or ""
        lines = [
            QuotaLine("总用量", used_percent=float(total_pct), reset_text=reset_text),
        ]
        if isinstance(auto_pct, (int, float)):
            lines.append(QuotaLine("Auto", used_percent=float(auto_pct)))
        if isinstance(api_pct, (int, float)):
            lines.append(QuotaLine("API / 指定模型", used_percent=float(api_pct)))

        status = "ok"
        if float(total_pct) >= 85:
            status = "warn"
        if float(total_pct) >= 99 or "limit" in display.lower():
            status = "warn"

        return ProviderResult(
            provider_id="cursor",
            name=name,
            ok=True,
            plan=plan or "Cursor",
            email=email,
            summary=display or f"已用 {float(total_pct):.1f}%",
            used_percent=float(total_pct),
            reset_text=reset_text,
            lines=lines,
            status=status,
            updated_at=_now_str(),
        )
    except Exception as e:
        return ProviderResult(
            provider_id="cursor",
            name=name,
            ok=False,
            status="error",
            summary=f"读取失败：{str(e)[:80]}",
            error=str(e),
            updated_at=_now_str(),
        )


# ─── Grok Bot ─────────────────────────────────────────────


def _grok_bot_paths() -> tuple[Path, Path]:
    appdata = Path(os.environ.get("APPDATA", ""))
    root = appdata / "Grok Bot"
    return root / "sand-secrets.json", root / "Local State"


@dataclass
class SavedAccount:
    """本机已保存、可供监视器点选的凭据项（只读，不写回客户端）。"""

    account_id: str
    provider_id: str
    label: str
    email: str = ""
    is_active: bool = False


def _grok_accounts_blob() -> tuple[dict[str, Any], bytes]:
    secrets_path, local_state = _grok_bot_paths()
    if not secrets_path.exists() or not local_state.exists():
        raise FileNotFoundError("未找到 Grok Bot 登录文件，请先登录桌面客户端")
    aes_key = _load_chromium_aes_key(local_state)
    secrets = json.loads(secrets_path.read_text(encoding="utf-8"))
    ca_raw = secrets.get("cursor-accounts")
    ca = json.loads(ca_raw) if isinstance(ca_raw, str) else ca_raw
    if not isinstance(ca, dict):
        raise RuntimeError("sand-secrets.json 格式异常")
    return ca, aes_key


def _grok_entry_email(entry: dict[str, Any], aes_key: bytes) -> str | None:
    prof_b64 = entry.get("cursor-account-profile")
    if not isinstance(prof_b64, str) or not prof_b64:
        return None
    try:
        prof = json.loads(_aesgcm_decrypt_v10(prof_b64, aes_key).decode("utf-8"))
        if isinstance(prof, dict):
            email = prof.get("email")
            return email if isinstance(email, str) else None
    except Exception:
        return None
    return None


def list_grok_accounts() -> list[tuple[str, str | None, bool]]:
    """返回 [(account_key, email, is_active), ...]。"""
    ca, aes_key = _grok_accounts_blob()
    active = ca.get("active")
    accounts = ca.get("accounts") if isinstance(ca.get("accounts"), dict) else {}
    out: list[tuple[str, str | None, bool]] = []
    for key, entry in accounts.items():
        if not isinstance(entry, dict):
            continue
        if not entry.get("cursor-access-token"):
            continue
        email = _grok_entry_email(entry, aes_key)
        out.append((str(key), email, key == active))
    # 活动账号排前面
    out.sort(key=lambda x: (not x[2], (x[1] or x[0]).lower()))
    return out


def _load_grok_bot_access(account_key: str | None = None) -> tuple[str, str | None, str | None]:
    ca, aes_key = _grok_accounts_blob()
    active = ca.get("active")
    accounts = ca.get("accounts") if isinstance(ca.get("accounts"), dict) else {}
    key = account_key or active
    entry = accounts.get(key) if key else None
    if not isinstance(entry, dict):
        raise RuntimeError("未找到所选 Grok Bot 账号")

    access_b64 = entry.get("cursor-access-token")
    if not isinstance(access_b64, str) or not access_b64:
        raise RuntimeError("缺少 access token")
    access = _aesgcm_decrypt_v10(access_b64, aes_key).decode("utf-8")
    email = _grok_entry_email(entry, aes_key)

    refresh_b64 = entry.get("cursor-refresh-token")
    refresh = None
    if isinstance(refresh_b64, str) and refresh_b64:
        try:
            refresh = _aesgcm_decrypt_v10(refresh_b64, aes_key).decode("utf-8")
        except Exception:
            refresh = None

    return access, email, refresh


def list_saved_accounts() -> list[SavedAccount]:
    """扫描本机已保存凭据，供菜单点选。"""
    items: list[SavedAccount] = []
    try:
        _access, _refresh, email, plan = _load_cursor_tokens()
        label = f"Cursor · {email}" if email else "Cursor · 已登录"
        if plan:
            label = f"{label}（{plan}）"
        items.append(
            SavedAccount(
                account_id="cursor",
                provider_id="cursor",
                label=label,
                email=email or "",
                is_active=True,
            )
        )
    except Exception:
        pass

    try:
        for key, email, is_active in list_grok_accounts():
            who = email or key[:10]
            mark = " · 客户端当前" if is_active else ""
            items.append(
                SavedAccount(
                    account_id=f"grokbot:{key}",
                    provider_id="grokbot",
                    label=f"Grok Bot · {who}{mark}",
                    email=email or "",
                    is_active=is_active,
                )
            )
    except Exception:
        pass

    try:
        _find_antigravity_hub()
        items.append(
            SavedAccount(
                account_id="antigravity",
                provider_id="antigravity",
                label="Antigravity · 本机会话",
                is_active=True,
            )
        )
    except Exception:
        pass

    return items


def fetch_grok_bot(account_key: str | None = None) -> ProviderResult:
    name = "Grok Bot"
    try:
        access, email, refresh = _load_grok_bot_access(account_key)
        try:
            usage = _http_json(
                GROK_BOT_USAGE_URL,
                method="POST",
                token=access,
                body={},
                headers={"Connect-Protocol-Version": "1"},
            )
        except urllib.error.HTTPError as e:
            if e.code != 401 or not refresh:
                raise
            fresh = _refresh_cursor_access(refresh)
            if not fresh:
                return ProviderResult(
                    provider_id="grokbot",
                    name=name,
                    ok=False,
                    email=email or "",
                    status="error",
                    summary="登录已失效，请重新打开并登录 Grok Bot",
                    error="auth_expired",
                    updated_at=_now_str(),
                )
            usage = _http_json(
                GROK_BOT_USAGE_URL,
                method="POST",
                token=fresh,
                body={},
                headers={"Connect-Protocol-Version": "1"},
            )

        has_limit = bool(usage.get("hasNonZeroIncludedLimit"))
        used_pct = float(usage.get("usagePercent") or 0) if has_limit else 0.0
        reset_text = _parse_reset(usage.get("nextResetTimestampUtc")) or "按周重置"
        plan = (
            usage.get("grokPlanLabel")
            or usage.get("includedUsageSuperGrokPlan")
            or usage.get("cursorPlanName")
            or "Grok Bot"
        )
        available = usage.get("hasAvailableUsage")
        status = "ok"
        if has_limit and used_pct >= 85:
            status = "warn"
        if available is False or (has_limit and used_pct >= 99):
            status = "warn"

        summary = (
            f"已用 {used_pct:.1f}%"
            if has_limit
            else ("仍有可用额度" if available else "无计入额度 / 不可用")
        )
        lines = [
            QuotaLine(
                "周用量池",
                used_percent=used_pct if has_limit else None,
                remaining_percent=(100.0 - used_pct) if has_limit else None,
                reset_text=reset_text,
                detail=f"可用={available}",
            )
        ]
        return ProviderResult(
            provider_id="grokbot",
            name=name,
            ok=True,
            plan=str(plan),
            email=email or "",
            summary=summary,
            used_percent=used_pct,
            reset_text=reset_text,
            lines=lines,
            status=status,
            updated_at=_now_str(),
        )
    except Exception as e:
        return ProviderResult(
            provider_id="grokbot",
            name=name,
            ok=False,
            status="error",
            summary=f"读取失败：{str(e)[:80]}",
            error=str(e),
            updated_at=_now_str(),
        )


# ─── Antigravity ──────────────────────────────────────────


def _hub_alive(hub: dict[str, Any]) -> bool:
    """探测 Language Server 是否真能应答，避免旧 hub 导致一直读到过期配额。"""
    try:
        _antigravity_ls_post(
            hub,
            "GetUserStatus",
            {
                "metadata": {
                    "ideName": "antigravity",
                    "extensionName": "antigravity",
                    "ideVersion": str(hub.get("lsVersion") or "unknown"),
                    "locale": "zh-CN",
                }
            },
        )
        return True
    except Exception:
        return False


def _find_antigravity_hub() -> dict[str, Any]:
    daemon = Path.home() / ".gemini" / "antigravity" / "daemon"
    if not daemon.exists():
        raise FileNotFoundError("未找到 Antigravity daemon 目录，请先打开 Antigravity")
    files = sorted(daemon.glob("hub_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError("未找到 hub 配置，请先打开 Antigravity")

    last_err: Exception | None = None
    for path in files[:8]:
        try:
            hub = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(hub, dict) or not hub.get("csrfToken"):
                continue
            if not hub.get("httpsPort") and not hub.get("httpPort"):
                continue
            if _hub_alive(hub):
                return hub
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"无法读取有效 hub：{last_err}")


def _antigravity_ls_post(hub: dict[str, Any], method: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    csrf = hub["csrfToken"]
    https_port = hub.get("httpsPort")
    http_port = hub.get("httpPort")
    payload = body if body is not None else {
        "metadata": {
            "ideName": "antigravity",
            "extensionName": "antigravity",
            "ideVersion": str(hub.get("lsVersion") or "unknown"),
            "locale": "zh-CN",
        }
    }
    headers = {
        "Connect-Protocol-Version": "1",
        "x-codeium-csrf-token": csrf,
    }
    errors: list[str] = []
    for scheme, port, insecure in (
        ("https", https_port, True),
        ("http", http_port, False),
    ):
        if not port:
            continue
        url = f"{scheme}://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService/{method}"
        try:
            return _http_json(
                url,
                method="POST",
                body=payload,
                headers=headers,
                insecure_ssl=insecure,
                timeout=8,
            )
        except Exception as e:
            errors.append(f"{scheme}:{port} -> {e}")
    raise RuntimeError("；".join(errors) or "Language Server 无响应")


def _bucket_line(label: str, bucket: dict[str, Any] | None) -> QuotaLine | None:
    if not isinstance(bucket, dict):
        return None
    frac = bucket.get("remainingFraction")
    if not isinstance(frac, (int, float)):
        return None
    remain_pct = max(0.0, min(100.0, float(frac) * 100.0))
    used_pct = 100.0 - remain_pct
    return QuotaLine(
        label=label,
        used_percent=used_pct,
        remaining_percent=remain_pct,
        reset_text=_parse_reset(bucket.get("resetTime")),
        detail=str(bucket.get("bucketId") or ""),
    )


def _pick_antigravity_group(groups: list[dict[str, Any]]) -> dict[str, Any] | None:
    """优先 Gemini 组；否则取 5h 剩余最少的一组。"""
    if not groups:
        return None
    for group in groups:
        name = str(group.get("displayName") or "").lower()
        buckets = group.get("buckets") or []
        ids = {str(b.get("bucketId") or "") for b in buckets if isinstance(b, dict)}
        if "gemini" in name or any(i.startswith("gemini-") for i in ids):
            return group

    def scarcest_5h(group: dict[str, Any]) -> float:
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            window = str(bucket.get("window") or "").lower()
            bid = str(bucket.get("bucketId") or "").lower()
            if window in {"5h", "five_hour", "session"} or bid.endswith("-5h"):
                frac = bucket.get("remainingFraction")
                if isinstance(frac, (int, float)):
                    return float(frac)
        return 1.0

    return min(groups, key=scarcest_5h)


def _extract_5h_weekly(group: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    five = None
    weekly = None
    for bucket in group.get("buckets") or []:
        if not isinstance(bucket, dict):
            continue
        window = str(bucket.get("window") or "").lower()
        bid = str(bucket.get("bucketId") or "").lower()
        if five is None and (window in {"5h", "five_hour", "session"} or bid.endswith("-5h")):
            five = bucket
        if weekly is None and (window in {"weekly", "week", "7d"} or bid.endswith("-weekly")):
            weekly = bucket
    return five, weekly


def fetch_antigravity() -> ProviderResult:
    name = "Antigravity"
    try:
        hub = _find_antigravity_hub()
        meta = {
            "metadata": {
                "ideName": "antigravity",
                "extensionName": "antigravity",
                "ideVersion": str(hub.get("lsVersion") or "unknown"),
                "locale": "zh-CN",
            }
        }
        # 计划名可从 GetUserStatus 取；配额以 RetrieveUserQuotaSummary 为准
        plan = "Antigravity"
        try:
            status_data = _antigravity_ls_post(hub, "GetUserStatus", meta)
            user_status = status_data.get("userStatus") or {}
            plan = (
                ((user_status.get("planStatus") or {}).get("planInfo") or {}).get("planName")
                or (user_status.get("userTier") or {}).get("name")
                or plan
            )
        except Exception:
            pass

        summary_data = _antigravity_ls_post(hub, "RetrieveUserQuotaSummary", meta)
        response = summary_data.get("response") or summary_data
        groups = response.get("groups") if isinstance(response, dict) else None
        if not isinstance(groups, list) or not groups:
            raise RuntimeError("未返回配额分组，请确认 Antigravity 已登录")

        group = _pick_antigravity_group(groups) or groups[0]
        group_name = str(group.get("displayName") or "Gemini")
        five, weekly = _extract_5h_weekly(group)
        line_5h = _bucket_line("5小时限额", five)
        line_week = _bucket_line("周限额", weekly)
        lines = [x for x in (line_5h, line_week) if x is not None]
        if len(lines) < 2:
            raise RuntimeError("未同时拿到 5 小时与周限额")

        # 主进度取更紧的一档（剩余更少）；圆环仍显示已用%
        primary = min(lines, key=lambda x: x.remaining_percent if x.remaining_percent is not None else 999)
        used_pct = float(primary.used_percent or 0)
        remain_pct = float(
            primary.remaining_percent
            if primary.remaining_percent is not None
            else max(0.0, 100.0 - used_pct)
        )
        reset_text = primary.reset_text
        status = "ok"
        if used_pct >= 85:
            status = "warn"
        if used_pct >= 99:
            status = "warn"

        summary = f"{group_name} · {primary.label} 已用 {used_pct:.0f}%（剩余 {remain_pct:.0f}%）"
        return ProviderResult(
            provider_id="antigravity",
            name=name,
            ok=True,
            plan=str(plan),
            summary=summary,
            used_percent=used_pct,
            ring_percent=used_pct,
            reset_text=reset_text,
            lines=lines,
            status=status,
            updated_at=_now_str(),
        )
    except Exception as e:
        return ProviderResult(
            provider_id="antigravity",
            name=name,
            ok=False,
            status="error",
            summary=f"读取失败：{str(e)[:80]}（请保持 Antigravity 打开）",
            error=str(e),
            updated_at=_now_str(),
        )


PROVIDERS = {
    "cursor": fetch_cursor,
    "grokbot": fetch_grok_bot,
    "antigravity": fetch_antigravity,
}


def parse_account_id(account_id: str) -> tuple[str, str | None]:
    """account_id -> (provider_id, grok_account_key|None)。"""
    if account_id.startswith("grokbot:"):
        return "grokbot", account_id.split(":", 1)[1]
    if account_id in PROVIDERS:
        return account_id, None
    return account_id, None


def fetch_one(provider_id: str, *, account_id: str | None = None) -> ProviderResult:
    pid = provider_id
    grok_key: str | None = None
    if account_id:
        pid, grok_key = parse_account_id(account_id)
    fn = PROVIDERS.get(pid)
    if not fn:
        return ProviderResult(
            provider_id=pid,
            name=pid,
            ok=False,
            status="error",
            summary="未知客户端",
            error="unknown_provider",
            updated_at=_now_str(),
        )
    if pid == "grokbot":
        return fetch_grok_bot(grok_key)
    return fn()


def fetch_all() -> list[ProviderResult]:
    return [fetch_one(pid) for pid in ("cursor", "grokbot", "antigravity")]
