r"""Secure operator CLI for provisioning a new administrator account.

Safety rules:
- Operator CLI only; never exposed over HTTP.
- Passwords are collected interactively via hidden ``getpass`` prompt (or piped
  stdin in controlled automation), never via CLI arguments or environment
  defaults, and never printed or logged.
- Email is validated and normalized identically to AuthService.
- Refuses to overwrite or silently promote any existing user account.

Usage (from backend/ with venv active):
  .\.venv\Scripts\python.exe create_admin.py --email admin@example.com --name "Match Admin"
"""

import argparse
import re
import sys
from getpass import getpass
from typing import Callable

from app.db.session import SessionLocal
from app.services.auth_service import AuthUserResult, build_auth_service
from app.services.errors import DuplicateEmailError

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def run_create_admin(
    session,
    *,
    email: str,
    name: str,
    password_reader: Callable[[str], str] = getpass,
) -> AuthUserResult:
    """Validate inputs, prompt securely for password, and create one admin user."""
    normalized_email = email.strip().lower()
    if not _EMAIL_RE.match(normalized_email) or len(normalized_email) > 255:
        raise ValueError("invalid email format")

    trimmed_name = name.strip()
    if not trimmed_name or len(trimmed_name) > 50:
        raise ValueError("name must be 1 to 50 non-whitespace characters")

    pw1 = password_reader("Admin password (min 8 chars, hidden): ")
    pw2 = password_reader("Confirm admin password: ")
    if pw1 != pw2:
        raise ValueError("passwords do not match")

    service = build_auth_service(session)
    return service.provision_admin(
        email=normalized_email,
        password=pw1,
        name=trimmed_name,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Provision a new Krikbuzz Live administrator account safely."
    )
    parser.add_argument("--email", required=True, help="Unique admin email address.")
    parser.add_argument("--name", required=True, help="Admin display name (1..50 chars).")
    args = parser.parse_args(argv)

    def _read_password(prompt: str) -> str:
        if sys.stdin.isatty():
            return getpass(prompt)
        return sys.stdin.readline().rstrip("\r\n")

    session = SessionLocal()
    try:
        user = run_create_admin(
            session,
            email=args.email,
            name=args.name,
            password_reader=_read_password,
        )
        print(
            f"[create_admin] Created admin account id={user.id} "
            f"email={user.email} name={user.display_name!r} role={user.role}"
        )
        return 0
    except DuplicateEmailError:
        print(
            "[create_admin] REFUSED: an account with this email already exists. "
            "Existing fan accounts are never promoted silently; choose a distinct "
            "admin email or perform an explicit audited operator review.",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(f"[create_admin] ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
