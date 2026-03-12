"""
ChatGPT Team 工作区管理模块

六大功能模块:
  1. 邀请 (invite)          - 邀请成员加入 Team
  2. 接受 (accept)          - 被邀请者接受邀请
  3. 查询 (query)           - 查看成员/邀请/容量
  4. 删除 (remove)          - 移除成员/撤销邀请
  5. 获取 Team Token        - 获取绑定 Team workspace 的 OAuth token
  6. MoeMail OTP            - 通过 MoeMail 获取邮箱验证码

支持的 OTP 来源:
  - DuckMail (mail_token)
  - MoeMail (moemail_url, 通过参数或环境变量 MOEMAIL_URL 配置)

环境变量:
  CHATGPT_BACKEND_URL    - 后端 API 地址
  OPENAI_AUTH_URL         - OAuth 认证地址
  OPENAI_OAUTH_CLIENT_ID  - OAuth client_id
  MOEMAIL_URL             - MoeMail 服务地址
  REGISTER_MODULE_PATH    - chatgpt_register 模块路径
  TEAM_MAX_SEATS          - Team 最大座位数
  TEAM_ADMIN_TOKEN        - 管理员 token
  TEAM_ID                 - Team 工作区 ID

使用方式:
  from team.api import TeamAPI, get_team_token, write_cpa_auth
  from team.moemail import MoeMailClient

  api = TeamAPI(admin_token, team_id, proxy=proxy)
  api.invite(["user@example.com"])
  api.accept_invite(invitee_token)

  token_data = get_team_token(email, password, team_id, proxy,
                               moemail_url=moemail_url)
  write_cpa_auth(token_data, cpa_dir, team_account_id=team_id)
"""
