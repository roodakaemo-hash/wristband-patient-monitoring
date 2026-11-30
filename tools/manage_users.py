"""Manage dashboard accounts on the host computer (the laptop that runs the backend).

Closed system: the website has no sign-up and nobody changes their own password there.
  - Admin accounts are created and changed ONLY here, on the host computer.
  - Nurse accounts are added, disabled and given new passwords by an admin on the website's Admin page
    (they can also be changed here).

  python tools/manage_users.py list                     all accounts
  python tools/manage_users.py create-admin             new admin account (asks for name, username, password)
  python tools/manage_users.py reset-password USERNAME  new password for any account (admins: only here)
  python tools/manage_users.py disable USERNAME         block an account (signs it out at once)
  python tools/manage_users.py enable USERNAME          allow it again

Passwords are typed without echo and are never printed or saved in plain text.
"""
import getpass
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
import auth  # noqa: E402

DB = Path(os.environ.get("WRISTBAND_DB", ROOT / "backend" / "wristband.db"))
HOST = {"id": -1, "username": "host computer"}
COMMANDS = ("list", "create-admin", "reset-password", "disable", "enable")


def ask_password():
    while True:
        p1 = getpass.getpass("New password (8+ characters, letters and numbers): ")
        p2 = getpass.getpass("Repeat password: ")
        if p1 != p2:
            print("The passwords do not match. Try again.")
            continue
        try:
            return auth.check_password(p1)
        except auth.AuthError as e:
            print(e.detail)


def find(a, name):
    u = next((u for u in a.list_users() if u["username"].lower() == name.lower()), None)
    if u is None:
        raise auth.AuthError(404, f"No account called '{name}'")
    return u


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS or (sys.argv[1] in COMMANDS[2:] and len(sys.argv) < 3):
        print(__doc__)
        return 1
    db = sqlite3.connect(DB)
    a = auth.Auth(db, threading.Lock())
    cmd = sys.argv[1]
    try:
        if cmd == "list":
            for u in a.list_users():
                last = time.strftime("%Y-%m-%d %H:%M", time.localtime(u["last_login"])) if u["last_login"] else "never"
                print(f"{u['username']:<20} {u['display_name']:<25} {u['role']:<6} "
                      f"{'active' if u['active'] else 'DISABLED':<9} last sign-in {last}")
        elif cmd == "create-admin":
            name = input("Full name: ").strip()
            username = input("Username: ").strip()
            u = a.create_user(username, name, ask_password(), "admin", by=HOST["username"])
            print(f"Admin account '{u['username']}' created. Sign in at http://127.0.0.1:8000")
        elif cmd == "reset-password":
            u = find(a, sys.argv[2])
            a.update_user(u["id"], {"password": ask_password()}, HOST, host=True)
            print(f"Password changed for '{u['username']}'. Their open sessions were signed out.")
        elif cmd in ("disable", "enable"):
            u = find(a, sys.argv[2])
            a.update_user(u["id"], {"active": cmd == "enable"}, HOST, host=True)
            print(f"Account '{u['username']}' {cmd}d.")
    except auth.AuthError as e:
        print("Error:", e.detail)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
