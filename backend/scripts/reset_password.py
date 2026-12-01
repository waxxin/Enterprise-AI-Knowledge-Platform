"""管理员密码重置工具（服务器端运维）。

适用场景：
- 私有化部署未配置 SMTP，用户无法自助找回密码；
- SMTP 投递故障时的兜底手段。

用法（在 backend 目录执行）：
    python scripts/reset_password.py --email user@example.com
    python scripts/reset_password.py --email user@example.com --password 'NewPass@123' --yes

行为：更新密码并将 token_version +1（该用户所有已签发 JWT 立即失效），
同时作废其未使用的密码重置凭证。
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")

from app.core.security import hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.invitation import PasswordResetToken  # noqa: E402
from app.models.user import User  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="管理员重置用户密码")
    parser.add_argument("--email", required=True, help="目标用户邮箱")
    parser.add_argument("--password", help="新密码（不传则交互输入）")
    parser.add_argument("--yes", action="store_true", help="跳过确认")
    args = parser.parse_args()

    password = args.password
    if not password:
        password = getpass.getpass("新密码（至少 8 位）: ")
        confirm = getpass.getpass("确认新密码: ")
        if password != confirm:
            print("两次输入不一致，已取消")
            return 1
    if len(password) < 8:
        print("密码长度至少 8 位")
        return 1

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if user is None:
            print(f"用户不存在: {args.email}")
            return 1
        if not args.yes:
            answer = input(f"确认重置 {user.email} 的密码? [y/N] ").strip().lower()
            if answer != "y":
                print("已取消")
                return 0
        user.password_hash = hash_password(password)
        user.token_version = (user.token_version or 0) + 1
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).update(
            {"used_at": datetime.now(timezone.utc).replace(tzinfo=None)},
            synchronize_session=False,
        )
        db.commit()
        print(f"已重置 {user.email} 的密码；其旧登录凭证已全部失效")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
