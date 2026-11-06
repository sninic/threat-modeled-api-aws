#!/usr/bin/env python3
"""Collect the first admin's credentials for scripts/rebuild.sh.

Prompts for a username and a password (hidden, entered twice), hashes the
password locally with app.auth.hashing.hash_password, and prints two psql
`\\set` lines (username and bcrypt hash) on stdout for rebuild.sh to feed into
the bootstrap psql session. The plaintext password never leaves this process.
Prompts go to the terminal / stderr, so stdout carries only the two lines.

Run from the repo root with the venv active:
    PYTHONPATH=. python3 scripts/admin_seed_input.py
"""
import getpass
import re
import sys

from app.auth.hashing import hash_password, PasswordHashError

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
BCRYPT_RE = re.compile(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}")
MAX_TRIES = 3


def main() -> int:
    sys.stderr.write("First admin username: ")
    sys.stderr.flush()
    username = sys.stdin.readline().strip()
    if not USERNAME_RE.fullmatch(username):
        print("username must be 1-64 characters from A-Z a-z 0-9 _ . -", file=sys.stderr)
        return 1

    for _ in range(MAX_TRIES):
        password = getpass.getpass("First admin password (hidden): ")
        if not password:
            print("empty password, try again", file=sys.stderr)
            continue
        if password != getpass.getpass("Re-enter password: "):
            print("passwords did not match, try again", file=sys.stderr)
            continue
        try:
            h = hash_password(password)
        except PasswordHashError:
            print("password too long (bcrypt 72-byte limit), try again", file=sys.stderr)
            continue
        break
    else:
        print(f"no valid password after {MAX_TRIES} tries", file=sys.stderr)
        return 1
    del password

    if isinstance(h, bytes):
        h = h.decode("ascii")
    # Both values are interpolated into psql \set lines inside single quotes;
    # the regexes guarantee neither can contain a quote or backslash.
    if not BCRYPT_RE.fullmatch(h):
        print("unexpected hash format from hash_password", file=sys.stderr)
        return 1

    print(f"\\set admin_user '{username}'")
    print(f"\\set admin_hash '{h}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())