"""Busy Season Bingo robot.

Runs on a schedule in GitHub Actions. Each run:
  1. Reads sign-ups and requests from the Google Form's response sheet.
  2. Deals each new player one unique card (one card per email).
  3. On the first draw day after a round is won, starts the next round.
     Everyone keeps their card unless they asked for a new one.
  4. Once a day, after draw_hour, draws a new number (no repeats).
  5. Checks every card for bingo and records winners.

Privacy: cards are locked (encrypted) so only their owner can open them,
using their email + the secret word they chose on the form. The robot's own
copy of the player list is locked with ROBOT_KEY. Emails and secret words are
never published.

Files:
  data/state.json  public: numbers called, winners, locked cards
  data/robot.dat   private to the robot (encrypted with ROBOT_KEY)
"""

import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "data" / "state.json"
ROBOT_PATH = ROOT / "data" / "robot.dat"

COLUMNS = "BINGO"
RANGES = [(1, 15), (16, 30), (31, 45), (46, 60), (61, 75)]
FREE = 0  # center square
PBKDF2_ROUNDS = 150_000  # must match index.html

rng = secrets.SystemRandom()  # unpredictable; nobody can guess future draws


# ---------- locking (encryption) ----------

def robot_key(secret):
    return hashlib.sha256(("bingo-robot|" + secret).encode()).digest()


def seal_robot(obj, secret):
    iv = os.urandom(12)
    ct = AESGCM(robot_key(secret)).encrypt(iv, json.dumps(obj, sort_keys=True).encode(), None)
    return base64.b64encode(iv + ct).decode()


def open_robot(text, secret):
    raw = base64.b64decode(text)
    return json.loads(AESGCM(robot_key(secret)).decrypt(raw[:12], raw[12:], None))


def lookup_id(email, word):
    """Public label for a locked card. Can't be reversed without the email AND word."""
    return hashlib.sha256(f"bingo-lookup|{email.lower()}|{word}".encode()).hexdigest()[:24]


def lock_for_player(payload, email, word):
    key = hashlib.pbkdf2_hmac("sha256", word.encode(), ("bingo|" + email.lower()).encode(), PBKDF2_ROUNDS)
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(payload).encode(), None)
    return {"iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}


# ---------- helpers ----------

def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text())
    return default


def email_fingerprint(email, secret):
    return hmac.new(secret.encode(), email.strip().lower().encode(), hashlib.sha256).hexdigest()[:16]


def label(n):
    return f"{COLUMNS[(n - 1) // 15]}-{n}"


def new_card():
    """5x5 card as a list of rows. Center is FREE (0)."""
    cols = [rng.sample(range(lo, hi + 1), 5) for lo, hi in RANGES]
    cols[2][2] = FREE
    return [[cols[c][r] for c in range(5)] for r in range(5)]


def card_key(card):
    return ",".join(str(n) for row in card for n in row)


def unique_card(used):
    card = new_card()
    while card_key(card) in used:  # guarantee no duplicate cards
        card = new_card()
    used.add(card_key(card))
    return card


def has_bingo(card, drawn):
    marked = set(drawn) | {FREE}
    lines = [row for row in card]
    lines += [[card[r][c] for r in range(5)] for c in range(5)]
    lines += [[card[i][i] for i in range(5)], [card[i][4 - i] for i in range(5)]]
    return any(all(n in marked for n in line) for line in lines)


def is_draw_day(d, cfg):
    start = date.fromisoformat(cfg["start_date"])
    end = date.fromisoformat(cfg["end_date"])
    if not (start <= d <= end):
        return False
    if cfg.get("weekdays_only") and d.weekday() >= 5:
        return False
    if d.isoformat() in cfg.get("skip_dates", []):  # holidays, e.g. MLK Day
        return False
    return True


# ---------- sign-ups ----------

def fetch_signups(url):
    """Return list of dicts (ts, email, name, word, wants_new) from the published sheet CSV."""
    if url.startswith("file://"):
        text = Path(url[7:]).read_text()
    else:
        with urllib.request.urlopen(url, timeout=30) as resp:
            text = resp.read().decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    header = [h.strip().lower() for h in rows[0]]

    def col(word):
        return next((i for i, h in enumerate(header) if word in h), None)

    e_col, n_col, w_col = col("email"), col("name"), col("secret")
    t_col, q_col = col("timestamp"), col("need")
    if None in (e_col, n_col, w_col):
        sys.exit("Sheet needs columns for email, name, and secret word. See README step 1.")
    cell = lambda r, i: r[i].strip() if i is not None and len(r) > i else ""
    out = []
    for i, r in enumerate(rows[1:]):
        email, word = cell(r, e_col), cell(r, w_col).lower()  # secret word isn't case-sensitive
        if email and word:
            out.append({
                "ts": cell(r, t_col) or f"row{i}",
                "email": email,
                "name": cell(r, n_col) or "Player",
                "word": word,
                "wants_new": "new card" in cell(r, q_col).lower(),
            })
    return out


def process_signups(robot, signups, secret, today_str, allowed_domain):
    by_id = {p["id"]: p for p in robot["players"]}
    used = {card_key(p["card"]) for p in robot["players"]}
    names = {p["name"].lower() for p in robot["players"]}
    added = []
    for s in signups:
        email = s["email"]
        if allowed_domain and not email.lower().endswith("@" + allowed_domain.lower()):
            continue
        pid = email_fingerprint(email, secret)
        p = by_id.get(pid)
        if p:
            if s["ts"] in p["handled"]:
                continue
            p["handled"].append(s["ts"])
            p["word"] = s["word"]  # latest submission wins (handles "I forgot my word")
            if s["wants_new"]:
                p["new_card_requested"] = True  # dealt when the next round starts
            continue
        display, i = s["name"], 2
        while display.lower() in names:  # keep names distinct
            display = f"{s['name']} ({i})"
            i += 1
        names.add(display.lower())
        p = {"id": pid, "email": email.lower(), "word": s["word"], "name": display,
             "card": unique_card(used), "card_since_round": robot["round"],
             "joined": today_str, "handled": [s["ts"]]}
        robot["players"].append(p)
        by_id[pid] = p
        added.append(display)
    return added


def remove_departed(robot, signups, secret):
    """Deactivate players whose rows were deleted from the sign-up sheet.

    Safety: if the sheet comes back empty, or would remove more than
    max(3, a quarter of players) at once, nothing is removed (likely a glitch).
    """
    in_sheet = {email_fingerprint(s["email"], secret) for s in signups}
    gone = [p for p in robot["players"] if p["id"] not in in_sheet]
    if not gone:
        return []
    limit = max(3, len(robot["players"]) // 4)
    if not signups or len(gone) > limit:
        print(f"WARNING: {len(gone)} players missing from the sheet. That's more than the "
              f"safety limit of {limit}, so nobody was removed. Check the sheet.")
        return []
    robot["players"] = [p for p in robot["players"] if p["id"] in in_sheet]
    gone_names = {p["name"] for p in gone}
    # A winner who left the firm doesn't count; the round carries on (or the next bingo wins).
    robot["winners"] = [w for w in robot["winners"] if w["name"] not in gone_names]
    return [p["name"] for p in gone]


def winner_title(robot):
    """Title of the GitHub issue the robot opens for a win. Closing it = approved."""
    return f"Round {robot['round']} BINGO: " + ", ".join(w["name"] for w in robot["winners"])


def is_approved(robot):
    closed = {line.strip() for line in os.environ.get("APPROVED_TITLES", "").splitlines()}
    return bool(robot["winners"]) and winner_title(robot) in closed


# ---------- rounds and draws ----------

def maybe_start_new_round(robot, cfg, now):
    today_str = now.date().isoformat()
    if not robot["winners"] or robot["winners"][0]["date"] >= today_str:
        return False
    if not is_approved(robot):
        return False  # waiting for Steph to verify the winner (close the GitHub issue)
    if not is_draw_day(now.date(), cfg) or now.hour < int(cfg.get("draw_hour", 6)):
        return False
    robot["past_rounds"].append({
        "round": robot["round"],
        "winners": [{"name": w["name"], "date": w["date"], "on_number": w["on_number"]} for w in robot["winners"]],
        "numbers_called": len(robot["draws"]),
    })
    robot["round"] += 1
    robot["draws"], robot["winners"] = [], []
    used = {card_key(p["card"]) for p in robot["players"]}
    for p in robot["players"]:  # everyone keeps their card unless they asked for a new one
        if p.pop("new_card_requested", False):
            used.discard(card_key(p["card"]))
            p["card"] = unique_card(used)
            p["card_since_round"] = robot["round"]
    return True


def maybe_draw(robot, cfg, now):
    today_str = now.date().isoformat()
    if robot["winners"] or not is_draw_day(now.date(), cfg):
        return None
    if now.hour < int(cfg.get("draw_hour", 6)):
        return None
    if any(d["date"] == today_str for d in robot["draws"]):
        return None  # already drew today
    remaining = sorted(set(range(1, 76)) - {d["number"] for d in robot["draws"]})
    if not remaining:
        return None
    n = rng.choice(remaining)
    robot["draws"].append({"date": today_str, "number": n, "label": label(n)})
    return n


def check_winners(robot, today_str):
    drawn = [d["number"] for d in robot["draws"]]
    if robot["winners"] or not drawn:
        return []
    robot["winners"] = [{"name": p["name"], "date": today_str, "on_number": drawn[-1]}
                        for p in robot["players"] if has_bingo(p["card"], drawn)]
    return robot["winners"]


# ---------- publish ----------

def publish(robot):
    """Build the public state.json. Only locked cards, no emails or secret words."""
    locked = {}
    for p in robot["players"]:
        payload = {"name": p["name"], "card": p["card"], "card_since_round": p["card_since_round"],
                   "new_card_requested": bool(p.get("new_card_requested"))}
        fp = hashlib.sha256(json.dumps([payload, p["word"], p["email"]]).encode()).hexdigest()
        if p.get("locked_fp") != fp:  # only re-lock when something changed
            p["locked"] = {"id": lookup_id(p["email"], p["word"]),
                           **lock_for_player(payload, p["email"], p["word"])}
            p["locked_fp"] = fp
        locked[p["locked"]["id"]] = {"iv": p["locked"]["iv"], "ct": p["locked"]["ct"]}
    return {
        "round": robot["round"],
        "player_count": len(robot["players"]),
        "draws": robot["draws"],
        "winners": robot["winners"],
        "past_rounds": robot["past_rounds"],
        "verified": is_approved(robot),
        "cards": dict(sorted(locked.items())),
    }


# ---------- main ----------

def main():
    cfg = load_json(CONFIG_PATH, {})
    secret = os.environ.get("ROBOT_KEY", "").strip()
    sheet_url = os.environ.get("SHEET_CSV_URL", "").strip()
    domain = os.environ.get("ALLOWED_EMAIL_DOMAIN", "").strip()
    if not sheet_url or not secret:
        sys.exit("Missing SHEET_CSV_URL or ROBOT_KEY secret. See README step 3.")

    tz = ZoneInfo(cfg.get("timezone", "America/New_York"))
    now = datetime.now(tz)
    if os.environ.get("FAKE_NOW"):  # for testing only
        now = datetime.fromisoformat(os.environ["FAKE_NOW"]).replace(tzinfo=tz)
    today_str = now.date().isoformat()

    robot = open_robot(ROBOT_PATH.read_text(), secret) if ROBOT_PATH.exists() else {}
    before = json.dumps(robot, sort_keys=True)
    for k, v in {"round": 1, "players": [], "draws": [], "winners": [], "past_rounds": []}.items():
        robot.setdefault(k, v)

    winners_at_start = [w["name"] for w in robot["winners"]]
    signups = fetch_signups(sheet_url)
    removed = remove_departed(robot, signups, secret)
    new_round = maybe_start_new_round(robot, cfg, now)
    added = process_signups(robot, signups, secret, today_str, domain)
    if removed:
        print(f"Removed (no longer in the sheet): {removed}")
    drawn = maybe_draw(robot, cfg, now)
    winners = check_winners(robot, today_str)
    public = publish(robot)

    STATE_PATH.parent.mkdir(exist_ok=True)
    STATE_PATH.write_text(json.dumps(public, indent=1, sort_keys=True))
    if json.dumps(robot, sort_keys=True) != before:  # avoid pointless hourly commits
        ROBOT_PATH.write_text(seal_robot(robot, secret))

    if new_round:
        print(f"Started round {robot['round']} (new cards only for players who asked)")
    print(f"New players: {added or 'none'}")
    print(f"Drew: {label(drawn) if drawn else 'nothing this run'}")
    print(f"Winners: {[w['name'] for w in winners] or 'none yet'}")

    gh_out = os.environ.get("GITHUB_OUTPUT")
    winners_changed = robot["winners"] and [w["name"] for w in robot["winners"]] != winners_at_start
    if gh_out and winners_changed:  # new win, or a winner was removed: ask Steph to verify (again)
        with open(gh_out, "a") as f:
            f.write(f"winner_title={winner_title(robot)}\n")
    if robot["winners"] and not is_approved(robot):
        print(f"Waiting for approval: close the GitHub issue titled '{winner_title(robot)}'")


if __name__ == "__main__":
    main()
