"""Passwords from a browser's or a password manager's CSV export: Chrome, Edge, Brave, Firefox, Safari, Bitwarden,
KeePassXC, 1Password and the like. The columns are found by their names in the first line."""
import csv
import io

COLUMNS = {
    "url": ("url", "login_uri", "website", "web site", "origin", "uri", "address", "login url"),
    "user": ("username", "login_username", "user", "login", "user name", "email", "e-mail", "login name"),
    "password": ("password", "login_password", "pass"),
    "title": ("name", "title", "site", "account"),
    "notes": ("notes", "note", "extra", "comments"),
    "otp": ("totp", "login_totp", "otpauth", "otp", "one-time password"),
    "group": ("group", "folder", "grouping", "vault"),
}
ROWS_MAX = 20000


class CsvError(Exception):
    pass


def read(data):
    """[{site, url, user, password, notes, otp, group}] from the bytes of a CSV file; CsvError when it has no
    password column."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    rows = csv.reader(io.StringIO(text, newline=""))
    try:
        head = [h.strip().lower() for h in next(rows)]
    except StopIteration:
        raise CsvError("The file is empty.")
    where = {}
    for key, names in COLUMNS.items():
        for n in names:
            if n in head:
                where[key] = head.index(n)
                break
    if "password" not in where:
        raise CsvError("The file has no column named password.")
    out = []
    for row in rows:
        if len(out) >= ROWS_MAX:
            break
        get = lambda k: row[where[k]].strip() if k in where and where[k] < len(row) else ""  # noqa: E731
        if not get("password"):
            continue
        out.append({"site": get("title") or get("url"), "url": get("url"), "user": get("user"),
                    "password": row[where["password"]], "notes": get("notes"), "otp": get("otp"),
                    "group": get("group")})
    return out


def write(entries):
    """A plain CSV (the columns Chrome and Firefox read: name, url, username, password, note)."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["name", "url", "username", "password", "note"])
    for e in entries:
        w.writerow([e.get("site", ""), e.get("origin", ""), e.get("user", ""), e.get("password", ""),
                    e.get("notes", "")])
    return bytearray(buf.getvalue().encode("utf-8"))
