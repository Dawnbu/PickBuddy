"""Create a portable bootstrap file without storing plaintext passwords."""

import getpass
import json
import os
import re
from pathlib import Path

from argon2 import PasswordHasher

os.umask(0o077)
path = Path("secrets/admins.json")
if path.exists():
    raise SystemExit("已有初始化文件，拒绝覆盖")
accounts = {}
for role in ("SUPER_ADMIN", "ADMIN"):
    username = input(f"{role} 用户名: ").strip().lower()
    if not re.fullmatch("[a-z0-9_.-]{3,60}", username) or any(
        x["username"] == username for x in accounts.values()
    ):
        raise SystemExit("用户名无效或重复")
    password = getpass.getpass("密码: ")
    if not 12 <= len(password) <= 128 or password != password.strip():
        raise SystemExit("请使用 12 至 128 位密码，首尾不能含空格")
    if password != getpass.getpass("确认密码: "):
        raise SystemExit("两次密码不一致")
    accounts[role] = {"username": username, "passwordHash": PasswordHasher().hash(password)}
path.parent.mkdir(exist_ok=True)
with path.open("x", encoding="utf8") as f:
    json.dump(accounts, f, indent=2)
print("已生成 secrets/admins.json，请单独保管凭据")
