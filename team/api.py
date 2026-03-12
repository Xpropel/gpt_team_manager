"""
ChatGPT Team API — 五大功能模块

模块 1: 邀请 (invite, batch_invite_and_accept, fill_team)
模块 2: 接受 (accept_invite)
模块 3: 查询 (list_members, list_invites, check_capacity, member_view, get_account_info)
模块 4: 删除 (remove_member, remove_member_by_email, revoke_invite)
模块 5: 获取 Team Token (get_team_token, refresh_team_token, write_cpa_auth)
"""
from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from curl_cffi.requests import Session

logger = logging.getLogger(__name__)

BACKEND = os.environ.get("CHATGPT_BACKEND_URL", "https://chatgpt.com/backend-api")
AUTH_BASE = os.environ.get("OPENAI_AUTH_URL", "https://auth.openai.com")
OAUTH_CLIENT_ID = os.environ.get("OPENAI_OAUTH_CLIENT_ID", "")
VALID_ROLES = ("account-owner", "account-admin", "analytics-viewer", "standard-user")
MAX_SEATS_FREE_TRIAL = int(os.environ.get("TEAM_MAX_SEATS", "10"))


# ======================================================================
# TeamAPI 主类
# ======================================================================

@dataclass
class TeamAPI:
    """对一个 Team 工作区的操作句柄。

    Parameters
    ----------
    admin_token : str
        Team 管理员 (account-owner) 的 OAuth access_token。
    team_id : str
        Team 工作区的 account_id (UUID)。
    proxy : str, optional
        HTTP 代理地址，例如 "http://127.0.0.1:7890"。
    """

    admin_token: str
    team_id: str
    proxy: str = ""
    impersonate: str = "chrome131"

    def _new_session(self, timeout: int = 30) -> Session:
        kwargs = {"impersonate": self.impersonate, "timeout": timeout}
        if self.proxy:
            kwargs["proxy"] = self.proxy
        return Session(**kwargs)

    def _request_with_retry(self, method: str, url: str, retries: int = 3, **kwargs) -> "Response":
        """带重试的 HTTP 请求，处理 TLS 瞬时错误。"""
        import time as _time
        kwargs.setdefault("headers", self._headers())
        for attempt in range(retries):
            try:
                s = self._new_session()
                if method == "GET":
                    return s.get(url, **kwargs)
                elif method == "POST":
                    return s.post(url, **kwargs)
                elif method == "DELETE":
                    return s.delete(url, **kwargs)
            except Exception as e:
                if attempt < retries - 1:
                    logger.debug("请求重试 (%d/%d): %s", attempt + 1, retries, e)
                    _time.sleep(2 * (attempt + 1))
                else:
                    raise

    def _headers(self, token: str | None = None, with_team_ctx: bool = True) -> dict:
        h = {
            "Authorization": f"Bearer {token or self.admin_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if with_team_ctx:
            h["ChatGPT-Account-ID"] = self.team_id
        return h

    # ------------------------------------------------------------------
    # 模块 3: 查询
    # ------------------------------------------------------------------

    def list_members(self) -> list[dict]:
        """列出 Team 工作区的所有成员。"""
        r = self._request_with_retry("GET", f"{BACKEND}/accounts/{self.team_id}/users")
        r.raise_for_status()
        return r.json().get("items", [])

    def list_invites(self) -> list[dict]:
        """列出所有待处理的邀请。"""
        r = self._request_with_retry("GET", f"{BACKEND}/accounts/{self.team_id}/invites")
        r.raise_for_status()
        return r.json().get("items", [])

    def get_account_info(self, token: str | None = None) -> dict:
        """获取账号信息（含所属 workspace 列表）。"""
        s = self._new_session()
        r = s.get(
            f"{BACKEND}/accounts/check/v4-2023-04-27",
            headers=self._headers(token=token, with_team_ctx=False),
        )
        r.raise_for_status()
        return r.json()

    def check_capacity(self) -> dict:
        """检查 Team 当前座位使用情况。"""
        members = self.list_members()
        invites = self.list_invites()
        total = len(members) + len(invites)
        return {
            "members": len(members),
            "pending": len(invites),
            "total_used": total,
            "max_seats": MAX_SEATS_FREE_TRIAL,
            "remaining": max(0, MAX_SEATS_FREE_TRIAL - total),
        }

    def member_view(self, member_token: str) -> dict:
        """以普通成员身份查看 Team 信息。"""
        s = self._new_session()
        h_team = self._headers(token=member_token, with_team_ctx=True)
        h_plain = self._headers(token=member_token, with_team_ctx=False)

        result = {"members": [], "workspaces": [], "is_team_member": False}

        r = s.get(f"{BACKEND}/accounts/{self.team_id}/users", headers=h_team)
        if r.status_code == 200:
            result["members"] = r.json().get("items", [])
            result["is_team_member"] = True
        else:
            result["error"] = r.text[:200]

        r2 = s.get(f"{BACKEND}/accounts/check/v4-2023-04-27", headers=h_plain)
        if r2.status_code == 200:
            for aid, det in r2.json().get("accounts", {}).items():
                acct = det.get("account", {})
                ent = det.get("entitlement", {})
                result["workspaces"].append({
                    "id": aid,
                    "plan": ent.get("subscription_plan", "?"),
                    "role": acct.get("account_user_role", "?"),
                    "is_default": acct.get("is_default", False),
                })

        return result

    # ------------------------------------------------------------------
    # 模块 1: 邀请
    # ------------------------------------------------------------------

    def invite(self, emails: list[str], role: str = "standard-user") -> dict:
        """邀请一批邮箱加入 Team。"""
        if role not in VALID_ROLES:
            raise ValueError(f"无效角色 '{role}'，可选: {VALID_ROLES}")
        r = self._request_with_retry(
            "POST", f"{BACKEND}/accounts/{self.team_id}/invites",
            json={"email_addresses": emails, "role": role},
        )
        if r.status_code == 401 and "maximum" in r.text.lower():
            raise SeatLimitError(r.text)
        r.raise_for_status()
        data = r.json()
        ok = [inv["email_address"] for inv in data.get("account_invites", [])]
        err = data.get("errored_emails", [])
        if ok:
            logger.info("邀请成功: %s", ok)
        if err:
            logger.warning("邀请失败: %s", err)
        return data

    # ------------------------------------------------------------------
    # 模块 2: 接受
    # ------------------------------------------------------------------

    def accept_invite(self, invitee_token: str) -> bool:
        """被邀请者接受邀请，加入 Team 工作区。

        每次调用创建全新 HTTP session，避免 cookie 污染。
        """
        s = self._new_session()
        h = {
            "Authorization": f"Bearer {invitee_token}",
            "Content-Type": "application/json",
        }
        r = s.post(
            f"{BACKEND}/accounts/{self.team_id}/invites/accept",
            json={},
            headers=h,
        )
        if r.status_code == 200 and r.json().get("success"):
            logger.info("接受邀请成功")
            return True
        logger.warning("接受邀请失败: %s %s", r.status_code, r.text[:200])
        return False

    # ------------------------------------------------------------------
    # 模块 4: 删除
    # ------------------------------------------------------------------

    def remove_member(self, member_id: str) -> bool:
        """移除一个成员。member_id 为 'user-xxx' 格式。"""
        r = self._request_with_retry(
            "DELETE", f"{BACKEND}/accounts/{self.team_id}/users/{member_id}",
        )
        if r.status_code == 200 and r.json().get("success"):
            logger.info("已移除成员 %s", member_id)
            return True
        logger.warning("移除失败: %s %s", r.status_code, r.text[:200])
        return False

    def remove_member_by_email(self, email: str) -> bool:
        """通过邮箱移除成员。"""
        members = self.list_members()
        for m in members:
            if m.get("email") == email:
                return self.remove_member(m["id"])
        logger.warning("未找到成员: %s", email)
        return False

    def revoke_invite(self, invite_id: str) -> bool:
        """撤销一个待处理的邀请。"""
        s = self._new_session()
        r = s.delete(
            f"{BACKEND}/accounts/{self.team_id}/invites/{invite_id}",
            headers=self._headers(),
        )
        return r.status_code in (200, 204)

    # ------------------------------------------------------------------
    # 组合操作
    # ------------------------------------------------------------------

    def invite_and_accept(self, email: str, invitee_token: str,
                          role: str = "standard-user") -> bool:
        """邀请 + 接受一步到位。"""
        result = self.invite([email], role=role)
        ok_emails = [inv["email_address"] for inv in result.get("account_invites", [])]
        if email not in ok_emails:
            logger.error("邀请 %s 失败", email)
            return False
        return self.accept_invite(invitee_token)

    def batch_invite_and_accept(self, accounts: list[dict],
                                role: str = "standard-user") -> list[dict]:
        """批量邀请 + 接受。accounts: [{"email": str, "token": str}]"""
        emails = [a["email"] for a in accounts]
        token_map = {a["email"]: a["token"] for a in accounts}
        try:
            result = self.invite(emails, role=role)
        except SeatLimitError:
            logger.error("Team 座位已满")
            return [{"email": e, "invited": False, "accepted": False} for e in emails]
        invited = {inv["email_address"] for inv in result.get("account_invites", [])}
        outcomes = []
        for email in emails:
            if email not in invited:
                outcomes.append({"email": email, "invited": False, "accepted": False})
                continue
            ok = self.accept_invite(token_map[email])
            outcomes.append({"email": email, "invited": True, "accepted": ok})
        return outcomes

    def fill_team(self, accounts: list[dict],
                  role: str = "standard-user") -> list[dict]:
        """智能填充 Team：检查剩余容量后精确邀请。"""
        cap = self.check_capacity()
        remaining = cap["remaining"]
        if remaining <= 0:
            logger.info("Team 已满: %d 成员, %d 待处理", cap["members"], cap["pending"])
            return []
        existing_emails = {m["email"] for m in self.list_members()}
        existing_emails.update(inv["email_address"] for inv in self.list_invites())
        to_add = [a for a in accounts
                  if a["email"] not in existing_emails][:remaining]
        if not to_add:
            logger.info("没有需要添加的新账号")
            return []
        logger.info("填充 %d/%d 个空位", len(to_add), remaining)
        return self.batch_invite_and_accept(to_add, role=role)


class SeatLimitError(Exception):
    """Team 座位数已达上限。"""
    pass


# ======================================================================
# 模块 5: 获取 Team Token
# ======================================================================

def decode_jwt_payload(token: str) -> dict:
    """解码 JWT access_token 的 payload 部分。"""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        pb = parts[1]
        pad = 4 - len(pb) % 4
        if pad != 4:
            pb += "=" * pad
        return json.loads(base64.urlsafe_b64decode(pb))
    except Exception:
        return {}


def get_token_plan_type(token: str) -> str:
    """从 JWT 中提取 chatgpt_plan_type (free/plus/team)。"""
    payload = decode_jwt_payload(token)
    return payload.get("https://api.openai.com/auth", {}).get("chatgpt_plan_type", "unknown")


def get_token_account_id(token: str) -> str:
    """从 JWT 中提取 chatgpt_account_id。"""
    payload = decode_jwt_payload(token)
    return payload.get("https://api.openai.com/auth", {}).get("chatgpt_account_id", "")


def _ensure_register_module():
    """确保 chatgpt_register 模块可被导入。"""
    import sys
    candidates = [
        str(Path(__file__).resolve().parent.parent / "register"),
    ]
    extra = os.environ.get("REGISTER_MODULE_PATH", "")
    if extra:
        candidates.append(extra)
    for c in candidates:
        if Path(c).exists() and c not in sys.path:
            sys.path.insert(0, c)
    if not os.environ.get("DUCKMAIL_BEARER"):
        os.environ["DUCKMAIL_BEARER"] = "public"


def _parse_token_result(tokens: dict, email: str, team_account_id: str = "") -> Optional[dict]:
    """将 OAuth 返回的 tokens 解析为标准化结果。"""
    at = tokens.get("access_token", "")
    if not at:
        return None

    payload = decode_jwt_payload(at)
    auth_info = payload.get("https://api.openai.com/auth", {})
    actual_plan = auth_info.get("chatgpt_plan_type", "")
    actual_aid = auth_info.get("chatgpt_account_id", "")

    if team_account_id and (actual_plan != "team" or actual_aid != team_account_id):
        logger.warning(
            "Token 未绑定到 Team workspace: plan=%s, account_id=%s (期望 %s)",
            actual_plan, actual_aid, team_account_id,
        )

    exp = payload.get("exp", 0)
    expired_str = ""
    if exp:
        expired_str = datetime.fromtimestamp(
            exp, tz=timezone(timedelta(hours=8))
        ).strftime("%Y-%m-%dT%H:%M:%S+08:00")

    return {
        "access_token": at,
        "refresh_token": tokens.get("refresh_token", ""),
        "id_token": tokens.get("id_token", ""),
        "account_id": actual_aid,
        "plan_type": actual_plan,
        "expired": expired_str,
        "email": email,
    }


def get_team_token(
    email: str,
    password: str,
    team_account_id: str,
    proxy: str = "",
    mail_token: str = None,
    moemail_url: str = "",
) -> Optional[dict]:
    """获取绑定到 Team workspace 的 OAuth token。

    核心原理：在 OAuth 登录的 workspace 选择步骤中，
    指定 team_account_id 而非默认的个人空间，
    使得返回的 JWT 中 chatgpt_plan_type=team。

    OTP 验证支持两种来源:
      - mail_token: DuckMail 邮件 token
      - moemail_url: MoeMail API 地址

    Parameters
    ----------
    email : str
        账号邮箱。
    password : str
        账号密码。
    team_account_id : str
        Team 工作区的 UUID。
    proxy : str
        HTTP 代理地址。
    mail_token : str, optional
        DuckMail 邮件 token。
    moemail_url : str, optional
        MoeMail API 地址，用于获取 OTP。
    """
    _ensure_register_module()

    try:
        from chatgpt_register import ChatGPTRegister
    except ImportError:
        logger.error("无法导入 chatgpt_register 模块")
        return None

    otp_callback = None
    if moemail_url and not mail_token:
        from .moemail import MoeMailClient
        mmc = MoeMailClient(base_url=moemail_url, proxy=proxy)
        otp_callback = lambda: mmc.wait_for_otp(email, timeout=120, poll_interval=3, after_time=time.time())

    reg = ChatGPTRegister(proxy=proxy)
    tokens = reg.perform_codex_oauth_login_http(
        email, password,
        mail_token=mail_token,
        team_account_id=team_account_id,
        otp_callback=otp_callback,
    )

    if not tokens or not tokens.get("access_token"):
        logger.error("OAuth 登录失败: %s", email)
        return None

    return _parse_token_result(tokens, email, team_account_id)


def refresh_token(refresh_tok: str, proxy: str = "", client_id: str = "") -> Optional[dict]:
    """使用 refresh_token 刷新 access_token。"""
    cid = client_id or OAUTH_CLIENT_ID
    if not cid:
        raise ValueError("缺少 OAuth client_id，请通过参数传入或设置 OPENAI_OAUTH_CLIENT_ID 环境变量")
    s = Session(impersonate="chrome131", timeout=30)
    if proxy:
        s = Session(impersonate="chrome131", timeout=30, proxy=proxy)
    r = s.post(
        f"{AUTH_BASE}/oauth/token",
        json={
            "grant_type": "refresh_token",
            "client_id": cid,
            "refresh_token": refresh_tok,
        },
    )
    if r.status_code != 200:
        logger.error("refresh_token 失败: %s %s", r.status_code, r.text[:200])
        return None
    return r.json()


def check_account_status(token: str, proxy: str = "") -> dict:
    """检查账号状态：是否被停用、所属 workspace 等。"""
    s = Session(impersonate="chrome131", timeout=15)
    if proxy:
        s = Session(impersonate="chrome131", timeout=15, proxy=proxy)
    r = s.get(
        f"{BACKEND}/accounts/check/v4-2023-04-27",
        headers={"Authorization": f"Bearer {token}"},
    )
    result = {"alive": False, "deactivated": False, "workspaces": []}
    if r.status_code != 200:
        err = r.text[:200] if r.text else ""
        result["error"] = err
        if "deactivated" in err.lower():
            result["deactivated"] = True
        return result

    result["alive"] = True
    for aid, det in r.json().get("accounts", {}).items():
        acct = det.get("account", {})
        ws = {
            "id": aid,
            "plan": acct.get("plan_type", "?"),
            "role": acct.get("account_user_role", "?"),
            "deactivated": acct.get("is_deactivated", False),
        }
        result["workspaces"].append(ws)
    own_workspaces = [w for w in result["workspaces"]
                      if w["role"] == "account-owner" and w["plan"] != "free"]
    if own_workspaces and all(w["deactivated"] for w in own_workspaces):
        result["deactivated"] = True
    elif not own_workspaces:
        all_deact = [w for w in result["workspaces"] if w["deactivated"]]
        if len(all_deact) == len(result["workspaces"]):
            result["deactivated"] = True
    return result


def test_model_via_cpa(
    cpa_url: str,
    api_key: str,
    model: str,
) -> dict:
    """通过 CPA 代理测试模型。"""
    s = Session(impersonate="chrome131", timeout=30)
    r = s.post(
        f"{cpa_url}/v1/chat/completions",
        json={"model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 10},
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    result = {"model": model, "status": r.status_code, "ok": False}
    if r.status_code == 200:
        result["ok"] = True
        try:
            result["reply"] = r.json()["choices"][0]["message"]["content"]
        except Exception:
            result["reply"] = "(parse error)"
    else:
        try:
            result["error"] = r.json().get("error", {}).get("message", "")[:100]
        except Exception:
            result["error"] = r.text[:100]
    return result


def write_cpa_auth(
    token_data: dict,
    cpa_dir: str,
    team_account_id: str = "",
) -> str:
    """将 token 数据写入 CPA auth 目录。

    Parameters
    ----------
    token_data : dict
        get_team_token() 的返回值。
    cpa_dir : str
        CPA auths 目录路径。
    team_account_id : str, optional
        强制覆盖 account_id（用于确保绑定到 Team workspace）。

    Returns
    -------
    str  写入的文件路径。
    """
    email = token_data["email"]
    auth_out = {
        "type": "codex",
        "email": email,
        "expired": token_data.get("expired", ""),
        "id_token": token_data.get("id_token", ""),
        "access_token": token_data["access_token"],
        "refresh_token": token_data.get("refresh_token", ""),
        "account_id": team_account_id or token_data.get("account_id", ""),
    }
    out_path = os.path.join(cpa_dir, f"{email}.json")
    with open(out_path, "w") as f:
        json.dump(auth_out, f, indent=2, ensure_ascii=False)
    logger.info("CPA auth 已写入: %s (plan=%s)", out_path, token_data.get("plan_type"))
    return out_path


# ======================================================================
# 工具函数
# ======================================================================

def load_token_from_file(path: str) -> dict:
    """从 CPA auth JSON 文件加载 token 和账号信息。"""
    with open(path) as f:
        data = json.load(f)
    return {
        "email": data.get("email", ""),
        "token": data.get("access_token", ""),
        "account_id": data.get("account_id", ""),
        "plan_type": get_token_plan_type(data.get("access_token", "")),
    }


def load_all_tokens(auth_dir: str) -> list[dict]:
    """加载一个目录下所有 auth JSON 文件。"""
    import glob
    tokens = []
    for path in sorted(glob.glob(f"{auth_dir}/*.json")):
        try:
            tokens.append(load_token_from_file(path))
        except Exception as e:
            logger.warning("加载 %s 失败: %s", path, e)
    return tokens


def load_reservoir_accounts(db_path: str, limit: int = 0, offset: int = 0) -> list[dict]:
    """从 reservoir.db 加载账号（含密码）。"""
    import sqlite3
    db = sqlite3.connect(db_path)
    sql = "SELECT email, password, access_token FROM accounts WHERE status='imported' ORDER BY id"
    if limit > 0:
        sql += f" LIMIT {limit}"
    if offset > 0:
        sql += f" OFFSET {offset}"
    rows = db.execute(sql).fetchall()
    db.close()
    return [{"email": r[0], "password": r[1], "token": r[2]} for r in rows]
