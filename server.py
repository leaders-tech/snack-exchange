"""Snack Exchange: trade snacks in a room shared by link. Standard library only."""

import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).parent
DB_PATH = os.environ.get("DB_PATH", str(Path(__file__).parent / "data" / "snacks3.db"))

# The first two people get these sets; later ones get three unused catalog snacks.
STARTING_SNACKS = [["apple", "banana", "cookie"], ["popcorn", "pretzel", "chocolate"]]
MAX_PEOPLE = 8
ONLINE_SECONDS = 75  # background tabs may poll only once a minute

# Ready-made choices; the page holds their labels. Players can also type their own.
CATALOG = [
    "apple", "banana", "cookie", "popcorn", "pretzel", "chocolate", "orange", "grapes",
    "strawberry", "watermelon", "peach", "mango", "kiwi", "carrot", "cheese", "sandwich",
    "croissant", "pizza", "chips", "peanuts", "donut", "cupcake", "candy", "lollipop",
    "ice cream",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS members (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id   TEXT NOT NULL REFERENCES rooms(id),
    token     TEXT NOT NULL,
    name      TEXT NOT NULL,
    last_seen REAL NOT NULL,
    traded    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (room_id, token)
);
-- One row per snack per room, with one owner: a snack cannot be duplicated or lost.
CREATE TABLE IF NOT EXISTS snacks (
    room_id TEXT NOT NULL REFERENCES rooms(id),
    name    TEXT NOT NULL,
    owner   INTEGER NOT NULL REFERENCES members(id),
    PRIMARY KEY (room_id, name)
);
CREATE TABLE IF NOT EXISTS offers (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id TEXT NOT NULL REFERENCES rooms(id),
    sender  INTEGER NOT NULL REFERENCES members(id),
    receiver INTEGER NOT NULL REFERENCES members(id),
    give    TEXT NOT NULL,
    want    TEXT NOT NULL,
    status  TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'accepted', 'declined', 'cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_per_sender
    ON offers(sender) WHERE status = 'pending';
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


@contextmanager
def transaction():
    """Run a block as one write transaction; roll back on any error."""
    db = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    finally:
        db.close()  # closing without COMMIT discards the changes


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    db.close()


def member_of(db, room_id, token):
    """The id of this browser in the room, or None if it has not entered yet."""
    if db.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
        raise ApiError(404, "Room not found")
    row = db.execute(
        "SELECT id FROM members WHERE room_id = ? AND token = ?", (room_id, token)
    ).fetchone()
    return row[0] if row else None


def require_member(db, room_id, token):
    you = member_of(db, room_id, token)
    if you is None:
        raise ApiError(403, "Enter the room first")
    return you


OFFER_FIELDS = ("id", "sender", "receiver", "give", "want", "status")


def room_state(db, room_id, token):
    you = member_of(db, room_id, token)
    now = time.time()
    if you:
        db.execute("UPDATE members SET last_seen = ? WHERE id = ?", (now, you))
    members = {}
    locked = False
    for member_id, name, last_seen, traded in db.execute(
        "SELECT id, name, last_seen, traded FROM members WHERE room_id = ? ORDER BY id", (room_id,)
    ):
        members[member_id] = {
            "id": member_id, "name": name,
            "online": now - last_seen < ONLINE_SECONDS, "snacks": [],
        }
        if member_id == you:
            locked = bool(traded)
    for name, owner in db.execute(
        "SELECT name, owner FROM snacks WHERE room_id = ? ORDER BY rowid", (room_id,)
    ):
        members[owner]["snacks"].append(name)
    select = "SELECT id, sender, receiver, give, want, status FROM offers "
    mine = "WHERE (sender = ? OR receiver = ?) "
    offers = [
        dict(zip(OFFER_FIELDS, row))
        for row in db.execute(select + mine + "AND status = 'pending' ORDER BY id", (you, you))
    ]
    last = db.execute(
        select + mine + "AND status != 'pending' ORDER BY id DESC LIMIT 1", (you, you)
    ).fetchone()
    return {
        "you": you,
        "locked": locked,
        "members": list(members.values()),
        "offers": offers,
        "last": dict(zip(OFFER_FIELDS, last)) if last else None,
    }


def clean_name(value, what="A snack name", limit=30):
    if not isinstance(value, str):
        raise ApiError(400, f"{what} must be text")
    name = " ".join(value.split())
    # U+200D joins emoji such as multi-part ones; other invisible characters are refused.
    if not 1 <= len(name) <= limit or not name.replace("\u200d", "").isprintable():
        raise ApiError(400, f"{what} needs 1 to {limit} visible characters")
    return name


def used_snacks(db, room_id):
    return [name for (name,) in db.execute("SELECT name FROM snacks WHERE room_id = ?", (room_id,))]


def join(db, room_id, token, body):
    """Enter the room with a name, or change your name."""
    name = clean_name(body.get("name"), "Your name", 20)
    you = member_of(db, room_id, token)
    people = db.execute(
        "SELECT id, name FROM members WHERE room_id = ?", (room_id,)
    ).fetchall()
    if any(other.casefold() == name.casefold() and member_id != you for member_id, other in people):
        raise ApiError(409, "Someone here already uses that name")
    if you:
        db.execute("UPDATE members SET name = ? WHERE id = ?", (name, you))
        return
    if len(people) >= MAX_PEOPLE:
        raise ApiError(409, "This room is full")
    you = db.execute(
        "INSERT INTO members (room_id, token, name, last_seen) VALUES (?, ?, ?, ?)",
        (room_id, token, name, time.time()),
    ).lastrowid
    used = {snack.casefold() for snack in used_snacks(db, room_id)}
    wanted = STARTING_SNACKS[len(people)] if len(people) < len(STARTING_SNACKS) else []
    # Fill up from the catalog if the starting set was already typed in by someone.
    free = [snack for snack in wanted + CATALOG if snack not in used]
    db.executemany(
        "INSERT INTO snacks (room_id, name, owner) VALUES (?, ?, ?)",
        [(room_id, snack, you) for snack in list(dict.fromkeys(free))[:3]],
    )


def owns(db, room_id, name, member_id):
    return db.execute(
        "SELECT 1 FROM snacks WHERE room_id = ? AND name = ? AND owner = ?",
        (room_id, name, member_id),
    ).fetchone() is not None


def cancel_offers_with(db, room_id, *names):
    """Offers that mention a moved or replaced snack no longer make sense."""
    for name in names:
        db.execute(
            "UPDATE offers SET status = 'cancelled' "
            "WHERE room_id = ? AND status = 'pending' AND (give = ? OR want = ?)",
            (room_id, name, name),
        )


def replace(db, room_id, token, body):
    """Swap one of your own snacks for a different one before your first trade."""
    you = require_member(db, room_id, token)
    if db.execute("SELECT traded FROM members WHERE id = ?", (you,)).fetchone()[0]:
        raise ApiError(409, "Your snacks are locked after your first swap")
    old, new = body.get("old"), clean_name(body.get("new"))
    if not isinstance(old, str) or not owns(db, room_id, old, you):
        raise ApiError(409, "That snack is not yours")
    if new.casefold() in CATALOG:
        new = new.casefold()
    if any(name.casefold() == new.casefold() for name in used_snacks(db, room_id)):
        raise ApiError(409, "That snack is already in this room")
    cancel_offers_with(db, room_id, old)
    db.execute("UPDATE snacks SET name = ? WHERE room_id = ? AND name = ?", (new, room_id, old))


def propose(db, room_id, token, body):
    """Offer one of your snacks to someone for one of theirs."""
    you = require_member(db, room_id, token)
    give, want = body.get("give"), body.get("want")
    if not isinstance(give, str) or not isinstance(want, str):
        raise ApiError(400, "Choose your snack and someone else's")
    row = db.execute(
        "SELECT owner FROM snacks WHERE room_id = ? AND name = ?", (room_id, want)
    ).fetchone()
    if not owns(db, room_id, give, you) or row is None or row[0] == you:
        raise ApiError(409, "Those snacks are no longer where you picked them")
    try:
        db.execute(
            "INSERT INTO offers (room_id, sender, receiver, give, want) VALUES (?, ?, ?, ?, ?)",
            (room_id, you, row[0], give, want),
        )
    except sqlite3.IntegrityError:
        raise ApiError(409, "Cancel your current offer first") from None


def answer(db, room_id, token, body):
    """The receiver accepts or declines; the sender may only cancel."""
    you = require_member(db, room_id, token)
    accept = body.get("accept")
    offer_id = body.get("id")
    if not isinstance(accept, bool) or type(offer_id) is not int:
        raise ApiError(400, "Send the offer id and accept: true or false")
    row = db.execute(
        "SELECT sender, receiver, give, want FROM offers "
        "WHERE id = ? AND room_id = ? AND status = 'pending'",
        (offer_id, room_id),
    ).fetchone()
    if row is None:
        raise ApiError(409, "That offer is no longer open")
    sender, receiver, give, want = row
    if you == sender and not accept:
        status = "cancelled"
    elif you != receiver:
        raise ApiError(403, "This offer is not yours to answer")
    else:
        status = "accepted" if accept else "declined"
    db.execute("UPDATE offers SET status = ? WHERE id = ?", (status, offer_id))
    if status == "accepted":
        move = "UPDATE snacks SET owner = ? WHERE room_id = ? AND name = ?"
        db.execute(move, (receiver, room_id, give))
        db.execute(move, (sender, room_id, want))
        db.execute("UPDATE members SET traded = 1 WHERE id IN (?, ?)", (sender, receiver))
        cancel_offers_with(db, room_id, give, want)


def create_room():
    room_id = secrets.token_urlsafe(8)
    with transaction() as db:
        db.execute("INSERT INTO rooms (id) VALUES (?)", (room_id,))
    return {"id": room_id}


ACTIONS = {"join": join, "replace": replace, "propose": propose, "answer": answer}
ROOM_API = re.compile(r"^/api/rooms/([A-Za-z0-9_-]{1,32})(?:/(join|replace|propose|answer))?$")
ROOM_PAGE = re.compile(r"^/r/[A-Za-z0-9_-]{1,32}$")
FILES = {
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def send(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data):
        self.send(status, json.dumps(data).encode(), "application/json")

    def token(self):
        value = self.headers.get("X-Player-Token", "")
        return value if re.fullmatch(r"[a-f0-9]{32}", value) else None

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= 1000:
                raise ValueError
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise ApiError(400, "Bad request") from None
        return data

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/" or ROOM_PAGE.match(path):
                self.send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif path in FILES:
                name, content_type = FILES[path]
                self.send(200, (STATIC / name).read_bytes(), content_type)
            elif path == "/health":
                self.send_json(200, {"ok": True})
            elif (match := ROOM_API.match(path)) and not match[2]:
                with transaction() as db:
                    state = room_state(db, match[1], self.token())
                self.send_json(200, state)
            else:
                raise ApiError(404, "Not found")
        except ApiError as error:
            self.send_json(error.status, {"error": error.message})

    def do_POST(self):
        try:
            if self.path == "/api/rooms":
                self.send_json(201, create_room())
                return
            match = ROOM_API.match(self.path)
            if not match or not match[2]:
                raise ApiError(404, "Not found")
            token = self.token()
            if token is None:
                raise ApiError(400, "Missing browser id")
            body = self.body()
            with transaction() as db:
                ACTIONS[match[2]](db, match[1], token, body)
                state = room_state(db, match[1], token)
            self.send_json(200, state)
        except ApiError as error:
            self.send_json(error.status, {"error": error.message})


def main():
    init_db()
    port = int(os.environ.get("PORT", 8000))
    print(f"Snack Exchange on http://localhost:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
