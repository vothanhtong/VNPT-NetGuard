"""Lệnh quản trị, chạy trong container:

    python -m app.cli create-manager     tạo quản lý (hỏi email, họ tên, mật khẩu)
    python -m app.cli set-password       đặt lại mật khẩu cho một tài khoản
    python -m app.cli create-demo        tạo tài khoản demo, mật khẩu ngẫu nhiên in ra một lần
    python -m app.cli migrate            nâng cấp DB (tự sao lưu trước)
    python -m app.cli backup             sao lưu DB
"""
import getpass
import secrets
import sys

from . import migrate
from .auth import MIN_PASSWORD, ROLES, AccountError, Accounts
from .config import settings
from .store import Store

DEMO = [("quanly.demo@lab.local", "Quản lý Demo", "manager"),
        ("nhanvien1.demo@lab.local", "Nhân viên Demo 1", "staff"),
        ("nhanvien2.demo@lab.local", "Nhân viên Demo 2", "staff")]


def _ask_password() -> str:
    pw = getpass.getpass(f"Mật khẩu (ít nhất {MIN_PASSWORD} ký tự): ")
    if pw != getpass.getpass("Nhập lại mật khẩu: "):
        raise AccountError("Hai lần nhập mật khẩu không khớp")
    return pw


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd not in ("create-manager", "set-password", "create-demo", "migrate", "backup"):
        print(__doc__)
        return 2
    store = Store(settings.db_path)     # tự nâng cấp DB nếu cần
    acc = Accounts(store)
    try:
        if cmd == "create-manager":
            u = acc.create(input("Email: "), input("Họ tên: "), "manager", _ask_password())
            print(f"Đã tạo {ROLES[u['role']]}: {u['name']} <{u['email']}>")
        elif cmd == "set-password":
            u = acc.by_email(input("Email: "))
            if not u:
                raise AccountError("Không có tài khoản này")
            acc.set_password(u["id"], _ask_password())
            print(f"Đã đổi mật khẩu của {u['email']}, mọi phiên cũ đã bị huỷ")
        elif cmd == "create-demo":
            print("Tài khoản demo (mật khẩu ngẫu nhiên, chỉ hiện một lần):")
            for email, name, role in DEMO:
                pw = secrets.token_urlsafe(9)
                if u := acc.by_email(email):
                    acc.set_password(u["id"], pw)
                else:
                    acc.create(email, name, role, pw)
                print(f"  {ROLES[role]:<10} {email:<28} {pw}")
        elif cmd == "backup":
            print("Đã sao lưu:", migrate.backup(store.conn))
        else:
            print("DB đã ở phiên bản mới nhất")
    except AccountError as exc:
        print("Lỗi:", exc, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nĐã huỷ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
