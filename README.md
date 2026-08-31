

# GPT Team Manager

ChatGPT Team 工作区管理工具，提供完整的 Team 成员管理、邀请、Token 获取等功能。支持 CLI 命令行和 Python API 两种使用方式。

## 功能概览

| 模块 | 功能 | CLI 命令 |
|------|------|----------|
| 邀请 | 邀请成员加入 Team | `invite` |
| 接受 | 被邀请者接受邀请 | `accept` |
| 查询 | 查看成员、邀请、座位容量 | `members` / `invites` / `capacity` / `view` / `dashboard` |
| 删除 | 移除成员、撤销邀请 | `remove` / `revoke` |
| Token | 获取绑定 Team 的 OAuth Token | `get-token` |
| 组合 | 批量邀请+接受、智能填充 | `join` / `fill` |

## 安装

```bash
pip install curl-cffi pyyaml
```

### 依赖说明

| 包 | 用途 | 必需 |
|---|------|------|
| `curl-cffi` | HTTP 请求（TLS 指纹模拟） | 是 |
| `pyyaml` | 读取 config.yaml 配置文件 | 否（不用配置文件时可不装） |

`get-token` / `get_team_token` 需要可导入的 `chatgpt_register` 模块（默认尝试项目根目录 `register/`，也可通过 `REGISTER_MODULE_PATH` 指定）。

## 配置

所有配置均通过 **环境变量** 或 **命令行参数** 传入，不在代码中存储任何敏感数据。

### 环境变量

```bash
# 必需
export TEAM_ADMIN_TOKEN="your-admin-oauth-token"
export TEAM_ID="your-team-workspace-uuid"

# OAuth（refresh_token 功能需要）
export OPENAI_OAUTH_CLIENT_ID="your-oauth-client-id"

# 可选
export PROXY="http://127.0.0.1:7890"
export CHATGPT_BACKEND_URL="https://chatgpt.com/backend-api"
export OPENAI_AUTH_URL="https://auth.openai.com"
export TEAM_MAX_SEATS="10"

# MoeMail OTP（可选）
export MOEMAIL_URL="https://your-moemail-host.example.com"

# 模块路径（可选）
export REGISTER_MODULE_PATH="/path/to/register/module"
export RESERVOIR_DB_PATH="/path/to/reservoir.db"
```

也可以在项目根目录放置 `config.yaml`（已在 `.gitignore` 中排除）：

```yaml
proxy:
  http: "http://127.0.0.1:7890"
cpa:
  auths_dir: "/path/to/auths"
```

### .env 文件

推荐使用 `.env` 文件管理敏感配置（已在 `.gitignore` 中排除）：

```bash
cp .env.example .env
# 编辑 .env 填入你的实际值
```

## CLI 使用

```bash
python -m team <command> [options]
```

### 全局参数

所有子命令都支持以下参数：

```
--admin-token     管理员 OAuth token（或设置 TEAM_ADMIN_TOKEN 环境变量）
--admin-auth-file 管理员 auth JSON 文件路径
--team-id         Team 工作区 UUID（或设置 TEAM_ID 环境变量）
--proxy           HTTP 代理地址（或设置 PROXY 环境变量）
```

---

### 1. 邀请成员

```bash
python -m team invite --emails user1@example.com user2@example.com

# 指定角色（默认 standard-user）
python -m team invite --emails user@example.com --role account-admin
```

可用角色：`account-owner`、`account-admin`、`analytics-viewer`、`standard-user`

### 2. 接受邀请

```bash
# 使用 token
python -m team accept --token <invitee-oauth-token>

# 使用 auth 文件
python -m team accept --auth-file path/to/auth.json
```

### 3. 查询信息

```bash
# 查看成员列表
python -m team members

# 查看待处理邀请
python -m team invites

# 查看座位容量
python -m team capacity

# 成员视角查看
python -m team view --member-token <token>
python -m team view --member-auth-file path/to/member.json

# 总览所有 Team（需要 config.yaml 中配置 cpa.auths_dir）
python -m team dashboard
```

### 4. 删除成员

```bash
# 通过邮箱移除
python -m team remove --email user@example.com

# 通过成员 ID 移除
python -m team remove --member-id user-xxxxx

# 撤销待处理邀请
python -m team revoke --invite-id <invite-uuid>
```

### 5. 获取 Team Token

```bash
python -m team get-token \
  --email user@example.com \
  --password yourpassword \
  --team-id <team-uuid>

# 使用 MoeMail 获取 OTP 验证码
python -m team get-token \
  --email user@example.com \
  --password yourpassword \
  --team-id <team-uuid> \
  --moemail-url https://your-moemail.example.com

# 使用 DuckMail 获取 OTP
python -m team get-token \
  --email user@example.com \
  --password yourpassword \
  --team-id <team-uuid> \
  --mail-token <duckmail-token>

# 保存结果到文件
python -m team get-token ... --output token.json

# 写入 CPA auths 目录
python -m team get-token ... --write-cpa /path/to/auths/
```

### 6. 组合操作

```bash
# 邀请 + 接受一步到位（使用 auth 文件）
python -m team join --auth-files user1.json user2.json

# 邀请 + 接受（使用 email + token）
python -m team join --emails u1@ex.com u2@ex.com --tokens token1 token2

# 从 reservoir.db 智能填充 Team
python -m team fill --reservoir-db /path/to/reservoir.db --count 5
```

## Python API 使用

### 基本用法

```python
from team.api import TeamAPI

api = TeamAPI(
    admin_token="your-admin-token",
    team_id="your-team-uuid",
    proxy="http://127.0.0.1:7890",  # 可选
)

# 查看成员
members = api.list_members()

# 查看座位容量
capacity = api.check_capacity()
print(f"剩余座位: {capacity['remaining']}")

# 邀请成员
api.invite(["user@example.com"])

# 接受邀请
api.accept_invite(invitee_token="member-oauth-token")

# 移除成员
api.remove_member_by_email("user@example.com")
```

### 批量操作

```python
# 批量邀请 + 接受
accounts = [
    {"email": "user1@example.com", "token": "token1"},
    {"email": "user2@example.com", "token": "token2"},
]
results = api.batch_invite_and_accept(accounts)

# 智能填充（自动检查剩余容量）
results = api.fill_team(accounts)
```

### 获取 Team Token

```python
from team.api import get_team_token, write_cpa_auth

token_data = get_team_token(
    email="user@example.com",
    password="password",
    team_account_id="team-uuid",
    proxy="http://127.0.0.1:7890",
    moemail_url="https://your-moemail.example.com",  # 可选
)

if token_data:
    print(f"plan: {token_data['plan_type']}")
    print(f"过期: {token_data['expired']}")

    # 写入 CPA auth 目录
    write_cpa_auth(token_data, "/path/to/auths", team_account_id="team-uuid")
```

### Token 工具函数

```python
from team.api import (
    refresh_token,
    check_account_status,
    decode_jwt_payload,
    get_token_plan_type,
    load_token_from_file,
    load_all_tokens,
)

# 刷新 token
new_tokens = refresh_token("your-refresh-token", client_id="your-client-id")

# 检查账号状态
status = check_account_status("access-token")
print(f"存活: {status['alive']}, 停用: {status['deactivated']}")

# 解析 JWT
payload = decode_jwt_payload("eyJhbGci...")
plan = get_token_plan_type("eyJhbGci...")

# 从文件加载
data = load_token_from_file("auth.json")
all_data = load_all_tokens("/path/to/auths/")
```

### MoeMail OTP 客户端

```python
from team.moemail import MoeMailClient

client = MoeMailClient(
    base_url="https://your-moemail.example.com",
    proxy="http://127.0.0.1:7890",  # 可选
)

# 健康检查
client.health()

# 获取验证码
code = client.get_otp_code("user@example.com")

# 轮询等待验证码
code = client.wait_for_otp(
    email="user@example.com",
    timeout=120,
    poll_interval=3,
)
```

## Auth JSON 文件格式

各命令中 `--auth-file` / `--admin-auth-file` 接受以下格式的 JSON 文件：

```json
{
  "email": "user@example.com",
  "access_token": "eyJhbGci...",
  "refresh_token": "...",
  "account_id": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
}
```

## 项目结构

```
team/
├── __init__.py   # 模块文档与环境变量说明
├── __main__.py   # python -m team 入口
├── api.py        # 核心 API（TeamAPI 类 + Token 工具函数）
├── cli.py        # CLI 命令行实现
└── moemail.py    # MoeMail OTP 获取客户端
```

## License

MIT
