"""Recover the administrator account: python -m database.tools.reset_admin_password.

Run it in the app container with a real terminal. The temporary password is printed once
and is never written to a file or a log.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.auth import mail, password_reset
from app.auth.security import AuthFailure
from app.integrations.daotao.snapshot import PortalFailure

FAILURES = {
    "account_not_found": "Không tìm thấy tài khoản quản trị này.",
    "account_disabled": "Tài khoản đang bị khóa. Chạy lại kèm --activate để mở lại.",
    "email_already_exists": "Email này đã thuộc về một tài khoản khác.",
    "invalid_email": "Địa chỉ email không hợp lệ.",
}


class Refused(Exception):
    """A plain-language reason to stop with exit code 1."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m database.tools.reset_admin_password",
        description="Cấp lại mật khẩu tạm cho quản trị viên, hoặc đặt email quản trị.",
    )
    parser.add_argument(
        "--status", action="store_true", help="chỉ xem tài khoản quản trị, không đổi gì"
    )
    parser.add_argument(
        "--account",
        metavar="NAME",
        help="tên đăng nhập hoặc email (khi có nhiều quản trị viên)",
    )
    parser.add_argument("--email", metavar="ADDRESS", help="đặt email cho quản trị viên")
    parser.add_argument(
        "--email-only", action="store_true", help="chỉ đặt email, giữ nguyên mật khẩu"
    )
    parser.add_argument("--activate", action="store_true", help="mở lại tài khoản đang bị khóa")
    parser.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    parser.add_argument(
        "--print-anyway",
        action="store_true",
        help="vẫn in mật khẩu khi đầu ra không phải màn hình (mật khẩu có thể lọt vào log)",
    )
    return parser


def describe(admin: dict) -> str:
    return f"{admin['username']} (email: {admin['email'] or 'chưa có'})"


def show_status(admins: list[dict]) -> None:
    if not admins:
        print("Chưa có tài khoản quản trị nào.")
    for admin in admins:
        print(f"- {describe(admin)}")
        print(f"    Trạng thái: {'đang hoạt động' if admin['is_active'] else 'đang bị khóa'}")
        print(f"    Phải đổi mật khẩu: {'có' if admin['must_change_password'] else 'không'}")
        print(f"    Đổi mật khẩu lần cuối: {admin['password_changed_at'] or 'chưa rõ'}")
        print(f"    Ngày tạo: {admin['created_at']}")
    if mail.mail_ready():
        print("Gửi thư: đã cấu hình (lệnh này không gửi thử).")
    else:
        print("Gửi thư: CHƯA cấu hình, nên chưa dùng được 'Quên mật khẩu?' trên trang web.")


def pick_admin(admins: list[dict], name: str | None) -> dict:
    if not admins:
        raise Refused("Chưa có tài khoản quản trị nào. Không có gì để khôi phục.")
    if name:
        wanted = name.strip().casefold()
        for admin in admins:
            if wanted in {(admin[key] or "").casefold() for key in ("username", "email")}:
                return admin
        raise Refused(FAILURES["account_not_found"])
    if len(admins) == 1:
        return admins[0]
    listing = "\n".join(f"- {describe(admin)}" for admin in admins)
    raise Refused(f"Có nhiều quản trị viên, hãy chọn một bằng --account:\n{listing}")


def confirmed(admin: dict, args: argparse.Namespace) -> bool:
    print(f"Tài khoản sẽ thay đổi: {describe(admin)}")
    if args.email_only:
        print("- Giữ nguyên mật khẩu.")
    else:
        print("- Đặt mật khẩu tạm mới (mật khẩu cũ không dùng được nữa).")
        print("- Đăng xuất tài khoản này trên mọi thiết bị.")
    if args.email:
        print(f"- Email mới: {args.email}")
    if args.activate:
        print("- Mở lại tài khoản nếu đang bị khóa.")
    if args.yes:
        return True
    try:
        answer = input("Gõ 'yes' để tiếp tục: ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer.strip().lower() == "yes"


def run(args: argparse.Namespace) -> int:
    if args.status:
        show_status(password_reset.list_admins())
        return 0
    # Checked before any change: a password nobody can safely read must not be issued.
    if not args.email_only and not args.print_anyway and not sys.stdout.isatty():
        raise Refused(
            "Đầu ra không phải màn hình, mật khẩu tạm có thể bị lưu vào log. Chưa đổi gì.\n"
            "Hãy chạy trong terminal thật (không dùng -T), hoặc thêm --print-anyway."
        )
    admin = pick_admin(password_reset.list_admins(), args.account)
    if not confirmed(admin, args):
        raise Refused("Đã hủy, chưa đổi gì.")
    result = password_reset.server_reset(
        admin["id"],
        new_email=args.email,
        activate=args.activate,
        change_password=not args.email_only,
    )
    print(f"Xong. Tài khoản: {result['username']} (email: {result['email'] or 'chưa có'})")
    if result["temporary_password"]:
        print("Mật khẩu tạm (chỉ hiện một lần):")
        print(f"    {result['temporary_password']}")
        print("Đăng nhập bằng mật khẩu này, hệ thống sẽ bắt buộc đổi ngay ở lần đầu.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.email_only and not args.email:
        parser.error("--email-only cần đi kèm --email ADDRESS")
    # A console without Vietnamese support must not crash after the password was changed.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        return run(args)
    except Refused as reason:
        print(reason, file=sys.stderr)
    except AuthFailure as failure:
        print(
            FAILURES.get(failure.code, f"Không thực hiện được (mã lỗi: {failure.code})."),
            file=sys.stderr,
        )
    except (PortalFailure, SQLAlchemyError) as failure:
        # PortalFailure is what the shared engine raises when the database is not configured.
        print(
            f"Không làm việc được với cơ sở dữ liệu ({type(failure).__name__}).\n"
            "Kiểm tra phần db đang chạy, dùng --status để xem lại rồi thử lần nữa.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
