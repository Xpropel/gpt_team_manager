"""
ChatGPT Team 管理 CLI

用法:
  python -m team invite      --emails <email1> <email2>
  python -m team accept      --token <invitee_token>
  python -m team members
  python -m team invites
  python -m team capacity
  python -m team remove      --email <email>
  python -m team get-token   --email <email> --password <pwd> [--mail-token <token>]
  python -m team join        --auth-files <file1.json> <file2.json>
  python -m team fill        [--reservoir-db <path>]
  python -m team dashboard
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .api import (
    TeamAPI, SeatLimitError,
    load_token_from_file, load_all_tokens, load_reservoir_accounts,
    get_team_token, write_cpa_auth, get_token_plan_type, get_token_account_id,
    MAX_SEATS_FREE_TRIAL,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("team")


def _load_config() -> dict:
    for p in [Path("config.yaml"), Path(__file__).resolve().parent.parent / "config.yaml"]:
        if p.exists():
            try:
                import yaml
                with open(p) as f:
                    return yaml.safe_load(f) or {}
            except ImportError:
                pass
    return {}


def _resolve_params(args) -> tuple[str, str, str]:
    cfg = _load_config()
    proxy = getattr(args, "proxy", "") or os.environ.get("PROXY") or cfg.get("proxy", {}).get("http", "")
    admin_token = getattr(args, "admin_token", "") or os.environ.get("TEAM_ADMIN_TOKEN", "")
    team_id = getattr(args, "team_id", "") or os.environ.get("TEAM_ID", "")

    if not admin_token and getattr(args, "admin_auth_file", None):
        data = load_token_from_file(args.admin_auth_file)
        admin_token = data["token"]
        if not team_id:
            team_id = data["account_id"]

    if not admin_token:
        cpa_dir = cfg.get("cpa", {}).get("auths_dir", "")
        if cpa_dir and os.path.isdir(cpa_dir):
            all_tokens = load_all_tokens(cpa_dir)
            if all_tokens:
                admin_token = all_tokens[0]["token"]
                if not team_id:
                    team_id = all_tokens[0]["account_id"]
                log.info("自动加载: %s", all_tokens[0]["email"])

    if not admin_token:
        log.error("缺少 admin token，使用 --admin-token 或 --admin-auth-file")
        sys.exit(1)
    if not team_id:
        log.error("缺少 team_id，使用 --team-id")
        sys.exit(1)

    return admin_token, team_id, proxy


# ------------------------------------------------------------------
# 模块 1: 邀请
# ------------------------------------------------------------------

def cmd_invite(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    try:
        result = api.invite(args.emails, role=args.role)
    except SeatLimitError:
        print("座位已满，无法邀请")
        sys.exit(1)
    ok = result.get("account_invites", [])
    err = result.get("errored_emails", [])
    for inv in ok:
        print(f"  [OK] {inv['email_address']}")
    for em in err:
        print(f"  [FAIL] {em}")
    print(f"\n成功: {len(ok)}, 失败: {len(err)}")


# ------------------------------------------------------------------
# 模块 2: 接受
# ------------------------------------------------------------------

def cmd_accept(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    if args.token:
        ok = api.accept_invite(args.token)
        print(f"接受邀请: {'成功' if ok else '失败'}")
    elif args.auth_file:
        data = load_token_from_file(args.auth_file)
        ok = api.accept_invite(data["token"])
        print(f"{data['email']}: {'成功' if ok else '失败'}")
    else:
        log.error("需要 --token 或 --auth-file")
        sys.exit(1)


# ------------------------------------------------------------------
# 模块 3: 查询
# ------------------------------------------------------------------

def cmd_members(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    members = api.list_members()
    print(f"Team {team_id[:12]}... 成员 ({len(members)}):\n")
    for m in members:
        plan_tag = ""
        print(f"  {m.get('email','?'):40s}  role={m.get('role','?'):20s}  name={m.get('name','-')}")


def cmd_invites(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    invites = api.list_invites()
    print(f"待处理邀请 ({len(invites)}):\n")
    for inv in invites:
        print(f"  {inv.get('email_address','?'):40s}  role={inv.get('role','?'):20s}  id={inv.get('id','?')}")


def cmd_capacity(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    cap = api.check_capacity()
    print(f"Team {team_id[:12]}... 容量:")
    print(f"  活跃成员:     {cap['members']}")
    print(f"  待处理邀请:   {cap['pending']}")
    print(f"  已占座位:     {cap['total_used']}")
    print(f"  上限:         {cap['max_seats']}")
    print(f"  剩余:         {cap['remaining']}")


def cmd_view(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    member_token = args.member_token
    if args.member_auth_file:
        data = load_token_from_file(args.member_auth_file)
        member_token = data["token"]
        print(f"成员: {data['email']}\n")

    info = api.member_view(member_token)
    if info["is_team_member"]:
        print(f"该成员属于 Team，可看到 {len(info['members'])} 名成员:")
        for m in info["members"]:
            print(f"  {m.get('email','?'):40s}  role={m.get('role','?')}")
    else:
        print(f"该成员不在 Team 中: {info.get('error','')}")

    print(f"\n该成员的所有 workspace ({len(info['workspaces'])}):")
    for ws in info["workspaces"]:
        tag = " <-- Team" if ws["id"] == team_id else ""
        print(f"  {ws['id'][:12]}...  plan={ws['plan']:20s}  role={ws['role']}{tag}")


def cmd_dashboard(args):
    cfg = _load_config()
    proxy = getattr(args, "proxy", "") or os.environ.get("PROXY") or cfg.get("proxy", {}).get("http", "")
    auth_dir = cfg.get("cpa", {}).get("auths_dir", "")
    if not auth_dir or not os.path.isdir(auth_dir):
        log.error("config.yaml 中未配置 cpa.auths_dir")
        sys.exit(1)

    all_admins = load_all_tokens(auth_dir)
    print(f"{'邮箱':45s} {'plan':8s} {'team_id':10s} {'成员':>4s} {'剩余':>4s}")
    print("-" * 85)

    for admin in all_admins:
        plan = admin.get("plan_type", "?")
        if plan != "team":
            print(f"  {admin['email']:43s} {plan:8s} {'N/A':10s}    -    -  (非 Team 账户)")
            continue
        api = TeamAPI(admin["token"], admin["account_id"], proxy=proxy)
        try:
            cap = api.check_capacity()
            print(f"  {admin['email']:43s} {plan:8s} {admin['account_id'][:8]:10s}"
                  f" {cap['members']:4d} {cap['remaining']:4d}")
        except Exception as e:
            print(f"  {admin['email']:43s} {plan:8s} {admin['account_id'][:8]:10s}    -    -  错误: {str(e)[:30]}")


# ------------------------------------------------------------------
# 模块 4: 删除
# ------------------------------------------------------------------

def cmd_remove(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    if args.email:
        ok = api.remove_member_by_email(args.email)
        print(f"移除 {args.email}: {'成功' if ok else '失败'}")
    elif args.member_id:
        ok = api.remove_member(args.member_id)
        print(f"移除 {args.member_id}: {'成功' if ok else '失败'}")
    else:
        log.error("需要 --email 或 --member-id")
        sys.exit(1)


def cmd_revoke(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    ok = api.revoke_invite(args.invite_id)
    print(f"撤销邀请 {args.invite_id}: {'成功' if ok else '失败'}")


# ------------------------------------------------------------------
# 模块 5: 获取 Team Token
# ------------------------------------------------------------------

def cmd_get_token(args):
    cfg = _load_config()
    proxy = getattr(args, "proxy", "") or os.environ.get("PROXY") or cfg.get("proxy", {}).get("http", "")
    team_id = getattr(args, "team_id", "") or os.environ.get("TEAM_ID", "")

    if not team_id:
        log.error("缺少 --team-id")
        sys.exit(1)

    result = get_team_token(
        email=args.email,
        password=args.password,
        team_account_id=team_id,
        proxy=proxy,
        mail_token=args.mail_token,
        moemail_url=getattr(args, "moemail_url", ""),
    )

    if not result:
        print("获取 Team Token 失败")
        sys.exit(1)

    print(f"邮箱:       {result['email']}")
    print(f"plan_type:  {result['plan_type']}")
    print(f"account_id: {result['account_id']}")
    print(f"过期时间:   {result['expired']}")
    print(f"token长度:  {len(result['access_token'])}")

    if result["plan_type"] == "team":
        print("\n>>> Token 已绑定到 Team workspace <<<")
    else:
        print(f"\n!!! 警告: Token 绑定到 {result['plan_type']}，非 Team !!!")

    if args.write_cpa:
        cpa_dir = args.write_cpa
        if not os.path.isdir(cpa_dir):
            cpa_dir = cfg.get("cpa", {}).get("auths_dir", "")
        if cpa_dir and os.path.isdir(cpa_dir):
            path = write_cpa_auth(result, cpa_dir, team_account_id=team_id)
            print(f"\n已写入 CPA: {path}")
        else:
            log.error("CPA 目录无效: %s", args.write_cpa)

    if args.output:
        with open(args.output, "w") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"已保存到: {args.output}")


# ------------------------------------------------------------------
# 组合操作
# ------------------------------------------------------------------

def cmd_join(args):
    token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(token, team_id, proxy)
    if args.auth_files:
        accounts = []
        for f in args.auth_files:
            data = load_token_from_file(f)
            accounts.append({"email": data["email"], "token": data["token"]})
        results = api.batch_invite_and_accept(accounts, role=args.role)
    elif args.emails and args.tokens:
        if len(args.emails) != len(args.tokens):
            log.error("--emails 和 --tokens 数量不匹配")
            sys.exit(1)
        accounts = [{"email": e, "token": t} for e, t in zip(args.emails, args.tokens)]
        results = api.batch_invite_and_accept(accounts, role=args.role)
    else:
        log.error("需要 --auth-files 或 (--emails + --tokens)")
        sys.exit(1)
    for r in results:
        status = "已加入" if r["accepted"] else ("已邀请" if r["invited"] else "失败")
        print(f"  [{status}] {r['email']}")


def cmd_fill(args):
    admin_token, team_id, proxy = _resolve_params(args)
    api = TeamAPI(admin_token, team_id, proxy)
    db_path = args.reservoir_db or os.environ.get("RESERVOIR_DB_PATH", "")
    if not db_path:
        log.error("缺少 --reservoir-db 或设置 RESERVOIR_DB_PATH 环境变量")
        sys.exit(1)
    if not os.path.exists(db_path):
        log.error("reservoir.db 不存在: %s", db_path)
        sys.exit(1)
    count = args.count or MAX_SEATS_FREE_TRIAL
    candidates = load_reservoir_accounts(db_path, limit=count + 20)
    log.info("加载 %d 个候选账号", len(candidates))
    results = api.fill_team(candidates)
    if not results:
        print("无需操作")
        return
    for r in results:
        status = "已加入" if r["accepted"] else ("已邀请" if r["invited"] else "失败")
        print(f"  [{status}] {r['email']}")
    cap = api.check_capacity()
    print(f"\n当前: {cap['members']} 成员 / {cap['max_seats']} 上限")


# ------------------------------------------------------------------
# 主入口
# ------------------------------------------------------------------

def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--admin-token", help="管理员 OAuth token")
    common.add_argument("--admin-auth-file", help="管理员 auth JSON 文件")
    common.add_argument("--team-id", help="Team 工作区 ID (UUID)")
    common.add_argument("--proxy", help="HTTP 代理")

    parser = argparse.ArgumentParser(
        prog="team",
        description="ChatGPT Team 工作区管理工具 (5大模块: 邀请/接受/查询/删除/获取Token)",
    )
    sub = parser.add_subparsers(dest="command", help="子命令")

    # 模块 1: 邀请
    p = sub.add_parser("invite", parents=[common], help="邀请成员加入 Team")
    p.add_argument("--emails", nargs="+", required=True)
    p.add_argument("--role", default="standard-user")

    # 模块 2: 接受
    p = sub.add_parser("accept", parents=[common], help="接受 Team 邀请")
    p.add_argument("--token", help="被邀请者 OAuth token")
    p.add_argument("--auth-file", help="被邀请者 auth JSON 文件")

    # 模块 3: 查询
    sub.add_parser("members", parents=[common], help="查看 Team 成员列表")
    sub.add_parser("invites", parents=[common], help="查看待处理邀请")
    sub.add_parser("capacity", parents=[common], help="查看座位容量")
    p = sub.add_parser("view", parents=[common], help="成员视角查看 Team")
    p.add_argument("--member-token", help="成员 OAuth token")
    p.add_argument("--member-auth-file", help="成员 auth JSON 文件")
    sub.add_parser("dashboard", parents=[common], help="总览所有 Team 状态")

    # 模块 4: 删除
    p = sub.add_parser("remove", parents=[common], help="移除 Team 成员")
    p.add_argument("--email", help="成员邮箱")
    p.add_argument("--member-id", help="成员 ID (user-xxx)")
    p = sub.add_parser("revoke", parents=[common], help="撤销待处理邀请")
    p.add_argument("--invite-id", required=True)

    # 模块 5: 获取 Team Token
    p = sub.add_parser("get-token", parents=[common], help="获取绑定 Team workspace 的 OAuth token")
    p.add_argument("--email", required=True, help="子号邮箱")
    p.add_argument("--password", required=True, help="子号密码")
    p.add_argument("--mail-token", help="DuckMail token (OTP 验证用)")
    p.add_argument("--moemail-url", default="", help="MoeMail API 地址 (或设置 MOEMAIL_URL 环境变量)")
    p.add_argument("--write-cpa", metavar="DIR", help="写入 CPA auths 目录")
    p.add_argument("--output", "-o", help="保存 token JSON 到文件")

    # 组合操作
    p = sub.add_parser("join", parents=[common], help="邀请+接受一步到位")
    p.add_argument("--emails", nargs="+")
    p.add_argument("--tokens", nargs="+")
    p.add_argument("--auth-files", nargs="+")
    p.add_argument("--role", default="standard-user")
    p = sub.add_parser("fill", parents=[common], help="从 reservoir.db 智能填充")
    p.add_argument("--reservoir-db", help="reservoir.db 路径")
    p.add_argument("--count", type=int, help="目标填充数")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    commands = {
        "invite": cmd_invite, "accept": cmd_accept,
        "members": cmd_members, "invites": cmd_invites,
        "capacity": cmd_capacity, "view": cmd_view, "dashboard": cmd_dashboard,
        "remove": cmd_remove, "revoke": cmd_revoke,
        "get-token": cmd_get_token,
        "join": cmd_join, "fill": cmd_fill,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
