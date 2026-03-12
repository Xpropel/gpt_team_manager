"""
MoeMail OTP 获取模块

通过 MoeMail Webhook 消费端获取邮箱验证码。
支持所有配置了 Webhook 的邮箱域名。

API 文档:
  GET /api/inboxes/:email/latest?minutes=N  -> 获取最新邮件（含自动提取的验证码）
  GET /api/inboxes/:email/messages?minutes=N -> 获取邮件列表
  GET /health                                -> 健康检查
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Optional

from curl_cffi.requests import Session

logger = logging.getLogger(__name__)

DEFAULT_MOEMAIL_URL = os.environ.get("MOEMAIL_URL", "")


class MoeMailClient:
    """MoeMail API 客户端。"""

    def __init__(self, base_url: str = DEFAULT_MOEMAIL_URL, proxy: str = ""):
        if not base_url:
            raise ValueError("MoeMail base_url 未配置，请通过参数传入或设置 MOEMAIL_URL 环境变量")
        self.base_url = base_url.rstrip("/")
        self.proxy = proxy

    def _session(self, timeout: int = 10) -> Session:
        kwargs = {"impersonate": "chrome131", "timeout": timeout}
        if self.proxy:
            kwargs["proxy"] = self.proxy
        return Session(**kwargs)

    def health(self) -> dict:
        s = self._session()
        r = s.get(f"{self.base_url}/health")
        r.raise_for_status()
        return r.json()

    def get_latest(self, email: str, minutes: int = 10) -> Optional[dict]:
        """获取指定邮箱的最新一封邮件。"""
        s = self._session()
        r = s.get(f"{self.base_url}/api/inboxes/{email}/latest", params={"minutes": minutes})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def get_messages(self, email: str, minutes: int = 10) -> list[dict]:
        """获取指定邮箱的所有邮件。"""
        s = self._session()
        r = s.get(f"{self.base_url}/api/inboxes/{email}/messages", params={"minutes": minutes})
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json().get("messages", [])

    def get_otp_code(self, email: str, minutes: int = 10) -> Optional[str]:
        """直接获取最新邮件中的验证码（MoeMail 自动提取）。"""
        data = self.get_latest(email, minutes)
        if not data:
            return None
        latest = data.get("latest")
        if not latest:
            return None
        code = latest.get("code")
        if code:
            return code
        candidates = latest.get("candidates", [])
        if candidates:
            return candidates[0]
        content = latest.get("content", "") or latest.get("html", "")
        return _extract_code_from_text(content)

    def wait_for_otp(
        self,
        email: str,
        timeout: int = 120,
        poll_interval: int = 3,
        after_time: float = 0,
    ) -> Optional[str]:
        """轮询等待验证码到达。

        Parameters
        ----------
        email : str
            目标邮箱地址。
        timeout : int
            最大等待秒数。
        poll_interval : int
            轮询间隔秒数。
        after_time : float
            仅接受此 Unix 时间戳之后收到的邮件（避免旧 OTP 干扰）。

        Returns
        -------
        str or None
            验证码字符串，或 None。
        """
        deadline = time.time() + timeout
        seen_ids = set()
        attempt = 0

        while time.time() < deadline:
            attempt += 1
            try:
                data = self.get_latest(email, minutes=10)
                if data and data.get("latest"):
                    latest = data["latest"]
                    msg_id = latest.get("messageId", "")

                    if msg_id in seen_ids:
                        pass
                    else:
                        seen_ids.add(msg_id)
                        received = latest.get("receivedAt", "")
                        if after_time and received:
                            from datetime import datetime, timezone
                            try:
                                recv_ts = datetime.fromisoformat(
                                    received.replace("Z", "+00:00")
                                ).timestamp()
                                if recv_ts < after_time:
                                    logger.debug("跳过旧邮件: %s", received)
                                    time.sleep(poll_interval)
                                    continue
                            except (ValueError, TypeError):
                                pass

                        code = latest.get("code")
                        if not code:
                            candidates = latest.get("candidates", [])
                            code = candidates[0] if candidates else None
                        if not code:
                            content = latest.get("content", "") or latest.get("html", "")
                            code = _extract_code_from_text(content)

                        if code:
                            logger.info("[MoeMail] OTP 获取成功: %s (邮箱=%s)", code, email)
                            return code

            except Exception as e:
                logger.debug("[MoeMail] 轮询异常: %s", e)

            remaining = int(deadline - time.time())
            if attempt % 5 == 0:
                logger.info("[MoeMail] 等待 OTP... (%ds/%ds)", timeout - remaining, timeout)
            time.sleep(poll_interval)

        logger.warning("[MoeMail] OTP 等待超时 (%ds, 邮箱=%s)", timeout, email)
        return None


def _extract_code_from_text(text: str) -> Optional[str]:
    """从文本中提取6位数字验证码。"""
    if not text:
        return None
    matches = re.findall(r'\b(\d{6})\b', text)
    return matches[-1] if matches else None
