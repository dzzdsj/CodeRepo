"""种子管理员初始化：向 MySQL 写入 admin 账号（幂等）。

用法：
    # 通过环境变量（推荐，避免密码出现在 shell 历史）
    export ADMIN_USERNAME=admin
    export ADMIN_PASSWORD='your-strong-password'
    export DATABASE_URL='mysql+pymysql://dev:dev@127.0.0.1:3306/dev_assistant'
    python seed_admin.py

    # 或命令行参数
    python seed_admin.py --username admin --password 'your-strong-password'

依赖：backend 虚拟环境（sqlalchemy / pymysql / bcrypt）。
"""

from __future__ import annotations

import argparse
import os
import sys

import bcrypt
from sqlalchemy import create_engine, text

DEFAULT_DATABASE_URL = "mysql+pymysql://dev:dev@127.0.0.1:3306/dev_assistant"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def seed_admin(database_url: str, username: str, password: str, role: str = "admin") -> str:
    if len(password) < 8:
        raise ValueError("密码长度至少 8 位")

    engine = create_engine(database_url)
    password_hash = hash_password(password)
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM users WHERE username = :username"),
            {"username": username},
        ).fetchone()
        if existing:
            conn.execute(
                text(
                    "UPDATE users SET password_hash = :ph, role = :role, status = 'active' "
                    "WHERE username = :username"
                ),
                {"ph": password_hash, "role": role, "username": username},
            )
            return f"已更新账号 {username}（id={existing[0]}）密码与角色为 {role}"
        result = conn.execute(
            text(
                "INSERT INTO users (username, password_hash, role, status) "
                "VALUES (:username, :ph, :role, 'active')"
            ),
            {"username": username, "ph": password_hash, "role": role},
        )
        return f"已创建账号 {username}（id={result.lastrowid}），角色 {role}"


def main() -> None:
    parser = argparse.ArgumentParser(description="dev-assistant 种子管理员初始化")
    parser.add_argument("--username", default=os.getenv("ADMIN_USERNAME", "admin"))
    parser.add_argument("--password", default=os.getenv("ADMIN_PASSWORD"))
    parser.add_argument("--role", default=os.getenv("ADMIN_ROLE", "admin"))
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL),
    )
    args = parser.parse_args()

    if not args.password:
        print("错误：请通过 --password 或环境变量 ADMIN_PASSWORD 提供密码", file=sys.stderr)
        sys.exit(2)

    message = seed_admin(args.database_url, args.username, args.password, args.role)
    print(message)


if __name__ == "__main__":
    main()
