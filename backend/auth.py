"""User accounts, login sessions and the audit log.

- Passwords: PBKDF2-HMAC-SHA256, 16-byte random salt, 310,000 iterations (OWASP guidance), stored as
  "pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>". The plain password is never stored or logged.
- Sessions: 256-bit random token in an HttpOnly, SameSite=Strict cookie. Only its SHA-256 is stored,
  so a copy of the database does not contain usable sessions. A session ends after 12 h (one shift)
  or 2 h without any request, at logout, and when the password or account changes.
- Lockout: 5 wrong passwords for one username lock it for 5 minutes.
- Roles: "admin" manages nurse accounts and reads the audit log; "nurse" uses the dashboard.
- Passwords: nobody changes their own on the website. Admins reset nurse passwords on the admin page;
  admin accounts (create, password, disable) are managed only on the host computer (manage_users.py).
"""
import hashlib
import hmac
import os
import re
import secrets
import time

ITERATIONS = int(os.environ.get("WRISTBAND_PBKDF2_ITERS", "310000"))   # tests use fewer
COOKIE = "wb_session"
SESSION_MAX_S = 12 * 3600
SESSION_IDLE_S = 2 * 3600
LOCK_AFTER = 5
LOCK_S = 5 * 60
ROLES = ("admin", "nurse")
HOST_ONLY = ("Admin accounts can only be created or changed on the host computer: "
             "python tools/manage_users.py")
USERNAME_RE = re.compile(r"[A-Za-z0-9._-]{3,32}")
PW_MIN, PW_MAX = 8, 128

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
  display_name TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('admin','nurse')),
  pw_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created REAL, last_login REAL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created REAL, last_seen REAL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, username TEXT, action TEXT, detail TEXT);
"""


class AuthError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


def hash_password(password: str, iterations: int = None) -> str:
    it = iterations or ITERATIONS
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, it)
    return f"pbkdf2_sha256${it}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


_DUMMY = hash_password("not-a-real-password", 1000)   # equal work for unknown usernames


def check_username(name) -> str:
    if not isinstance(name, str) or not USERNAME_RE.fullmatch(name):
        raise AuthError(400, "Username: 3-32 letters, digits, dot, dash or underscore")
    return name


def check_password(pw) -> str:
    if not isinstance(pw, str) or not PW_MIN <= len(pw) <= PW_MAX:
        raise AuthError(400, f"Password must be {PW_MIN}-{PW_MAX} characters")
    if pw.isdigit() or pw.isalpha() or pw.lower() in ("password", "password1", "12345678", "wristband"):
        raise AuthError(400, "Password is too weak: use letters and numbers")
    return pw


def check_display(name) -> str:
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 60 or re.search(r"[\x00-\x1f\x7f]", name):
        raise AuthError(400, "Name must be 2-60 characters")
    name = re.sub(r"\s+", " ", name.strip())
    # a person's name: letters (any alphabet), digits for staff numbers, single spaces, dots, apostrophes, hyphens
    if not re.fullmatch(r"[^\W_]+(?:(?:[.'\-]| |\. )[^\W_]+)*\.?", name) or len(re.findall(r"[^\W\d_]", name)) < 2:
        raise AuthError(400, "Name may contain only letters, digits, spaces, dots, apostrophes and hyphens")
    return name


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(self, db, lock):
        self.db, self.lock = db, lock
        self.failures = {}            # username(lower) -> [count, locked_until]
        with lock:
            db.executescript(SCHEMA)
            db.commit()

    # ---------- audit ----------
    def audit(self, username, action, detail=""):
        self.db.execute("INSERT INTO audit (ts, username, action, detail) VALUES (?,?,?,?)",
                        (time.time(), username, action, detail[:200]))
        self.db.commit()

    def recent_audit(self, limit=100):
        with self.lock:
            rows = self.db.execute("SELECT ts, username, action, detail FROM audit ORDER BY id DESC LIMIT ?",
                                   (max(1, min(limit, 500)),)).fetchall()
        return [dict(zip(("ts", "username", "action", "detail"), r)) for r in rows]

    # ---------- users ----------
    def needs_setup(self) -> bool:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0

    def _user(self, where, arg):
        r = self.db.execute(f"SELECT id, username, display_name, role, pw_hash, active, created, last_login "
                            f"FROM users WHERE {where}", (arg,)).fetchone()
        return None if r is None else dict(zip(
            ("id", "username", "display_name", "role", "pw_hash", "active", "created", "last_login"), r))

    @staticmethod
    def public(u):
        return {k: u[k] for k in ("id", "username", "display_name", "role", "active", "created", "last_login")}

    def create_user(self, username, display_name, password, role, by="setup"):
        check_username(username)
        display_name = check_display(display_name)
        check_password(password)
        if role not in ROLES:
            raise AuthError(400, "Role must be admin or nurse")
        pw_hash = hash_password(password)                 # slow part outside the lock
        with self.lock:
            if self._user("username = ?", username):
                raise AuthError(409, "Username already exists")
            cur = self.db.execute("INSERT INTO users (username, display_name, role, pw_hash, active, created) "
                                  "VALUES (?,?,?,?,1,?)", (username, display_name, role, pw_hash, time.time()))
            self.audit(by, "user created", f"{username} ({role})")
            return self.public(self._user("id = ?", cur.lastrowid))

    def list_users(self):
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT id FROM users ORDER BY username COLLATE NOCASE")]
            return [self.public(self._user("id = ?", i)) for i in ids]

    def _active_admins(self):
        return self.db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]

    def update_user(self, user_id, changes: dict, by: dict, host: bool = False):
        """Change an account. From the website (host=False) only NURSE accounts can be changed, and no
        account can be made an admin: admin accounts are managed only on the host computer
        (tools/manage_users.py), so an admin password can never be set through the web."""
        allowed = {"display_name", "role", "active", "password"}
        if not changes or set(changes) - allowed:
            raise AuthError(400, "Nothing valid to change")
        if not host and changes.get("role") == "admin":
            raise AuthError(403, HOST_ONLY)
        if "display_name" in changes:
            changes["display_name"] = check_display(changes["display_name"])
        if "role" in changes and changes["role"] not in ROLES:
            raise AuthError(400, "Role must be admin or nurse")
        if "active" in changes and not isinstance(changes["active"], bool):
            raise AuthError(400, "active must be true or false")
        new_hash = hash_password(check_password(changes["password"])) if "password" in changes else None
        with self.lock:
            u = self._user("id = ?", user_id)
            if u is None:
                raise AuthError(404, "No such user")
            if not host and u["role"] == "admin":
                raise AuthError(403, HOST_ONLY)
            if u["id"] == by["id"] and (changes.get("active") is False or changes.get("role") == "nurse"):
                raise AuthError(400, "You cannot disable or demote your own account")
            losing_admin = u["role"] == "admin" and u["active"] and (
                changes.get("active") is False or changes.get("role") == "nurse")
            if losing_admin and self._active_admins() <= 1:
                raise AuthError(400, "At least one active admin must remain")
            for k in ("display_name", "role"):
                if k in changes:
                    self.db.execute(f"UPDATE users SET {k} = ? WHERE id = ?", (changes[k], user_id))
            if "active" in changes:
                self.db.execute("UPDATE users SET active = ? WHERE id = ?", (int(changes["active"]), user_id))
            if new_hash:
                self.db.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (new_hash, user_id))
            if new_hash or changes.get("active") is False or "role" in changes:
                self.db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))   # log them out
            what = ", ".join("password reset" if k == "password" else f"{k}={changes[k]}" for k in changes)
            self.audit(by["username"], "user changed", f"{u['username']}: {what}")
            return self.public(self._user("id = ?", user_id))

    # ---------- login ----------
    def login(self, username, password):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > PW_MAX \
                or len(username) > 64:
            raise AuthError(400, "Enter a username and password")
        key = username.lower()
        now = time.time()
        count, until = self.failures.get(key, (0, 0))
        if until > now:
            raise AuthError(429, f"Too many wrong passwords. Try again in {int(until - now) // 60 + 1} min.")
        with self.lock:
            u = self._user("username = ?", username)
        ok = verify_password(password, u["pw_hash"] if u else _DUMMY) and u is not None
        if not ok or not u["active"]:
            count += 1
            self.failures[key] = (0, now + LOCK_S) if count >= LOCK_AFTER else (count, 0)
            with self.lock:
                self.audit(username[:32], "login failed",
                           "account locked for 5 min" if count >= LOCK_AFTER else
                           ("account disabled" if u and not u["active"] and ok else ""))
            raise AuthError(401, "Wrong username or password")
        self.failures.pop(key, None)
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.db.execute("INSERT INTO sessions (token_hash, user_id, created, last_seen) VALUES (?,?,?,?)",
                            (_sha(token), u["id"], now, now))
            self.db.execute("UPDATE users SET last_login = ? WHERE id = ?", (now, u["id"]))
            self.db.execute("DELETE FROM sessions WHERE created < ?", (now - SESSION_MAX_S,))
            self.audit(u["username"], "login")
        return token, self.public(u)

    def session_user(self, token):
        """The logged-in user for a cookie value, or None. Refreshes the idle timer."""
        if not token or len(token) > 100:
            return None
        now = time.time()
        with self.lock:
            r = self.db.execute("SELECT s.user_id, s.created, s.last_seen FROM sessions s WHERE s.token_hash = ?",
                                (_sha(token),)).fetchone()
            if r is None:
                return None
            uid, created, last_seen = r
            if now - created > SESSION_MAX_S or now - last_seen > SESSION_IDLE_S:
                self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (_sha(token),))
                self.db.commit()
                return None
            u = self._user("id = ?", uid)
            if u is None or not u["active"]:
                return None
            if now - last_seen > 60:                       # write at most once a minute
                self.db.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, _sha(token)))
                self.db.commit()
            return self.public(u)

    def logout(self, token, username):
        with self.lock:
            self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (_sha(token or ""),))
            self.audit(username, "logout")
