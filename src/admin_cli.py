"""Manage IntentIQ Console accounts from the terminal. Passwords are typed (hidden), never passed as arguments.

  python src/admin_cli.py create-user <username> [--role admin|analyst]
  python src/admin_cli.py reset-password <username>
  python src/admin_cli.py disable <username>      (also signs them out)
  python src/admin_cli.py enable <username>
  python src/admin_cli.py list
"""
import argparse
import getpass
import sqlite3
import sys
from datetime import datetime

import security


def ask_password():
    pw = getpass.getpass("Password (12+ characters, mix of upper, lower, digits or symbols): ")
    err = security.validate_password(pw)
    if err:
        sys.exit(err)
    if getpass.getpass("Repeat password: ") != pw:
        sys.exit("Passwords don't match.")
    return pw


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["create-user", "reset-password", "disable", "enable", "list"])
    ap.add_argument("username", nargs="?")
    ap.add_argument("--role", default="admin", choices=sorted(security.ROLES))
    a = ap.parse_args()
    if a.command != "list" and not a.username:
        sys.exit("Give a username.")
    if a.command == "create-user":
        try:
            security.create_user(a.username, ask_password(), a.role)
        except sqlite3.IntegrityError:
            sys.exit("That username already exists. Use reset-password to change its password.")
        except ValueError as e:
            sys.exit(str(e))
        print(f"Created {a.role} '{a.username.lower()}'. Sign in at http://localhost:8000/admin")
    elif a.command == "reset-password":
        if not security.set_password(a.username, ask_password()):
            sys.exit("No such user.")
        security.audit(None, "user.password_reset", a.username.lower(), "ok", detail="via CLI")
        print("Password changed. Existing sessions for this user were signed out.")
    elif a.command in ("disable", "enable"):
        if not security.set_active(a.username, a.command == "enable"):
            sys.exit("No such user.")
        security.audit(None, f"user.{a.command}", a.username.lower(), "ok", detail="via CLI")
        print(f"{a.command.title()}d '{a.username.lower()}'.")
    else:
        users = security.list_users()
        if not users:
            print("No users yet. Create one: python src/admin_cli.py create-user <name>")
        for u in users:
            last = datetime.fromtimestamp(u["last_login"]).strftime("%Y-%m-%d %H:%M") if u["last_login"] else "never"
            print(f"{u['username']:<20} {u['role']:<8} {'active' if u['active'] else 'disabled':<9} last sign-in: {last}")


if __name__ == "__main__":
    main()
