"""Simple 75-ball bingo game for the media bot."""

import random
import threading
import time

COLUMNS = ("B", "I", "N", "G", "O")
RANGES = ((1, 15), (16, 30), (31, 45), (46, 60), (61, 75))


def make_card():
    cols = []
    for lo, hi in RANGES:
        nums = sorted(random.sample(range(lo, hi + 1), 5))
        cols.append(nums)
    # center cell is free
    cols[2][2] = 0
    return cols


def card_lines(card):
    """Return rows, columns and diagonals as lists of (r, c)."""
    lines = []
    for r in range(5):
        lines.append([(r, c) for c in range(5)])
    for c in range(5):
        lines.append([(r, c) for r in range(5)])
    lines.append([(i, i) for i in range(5)])
    lines.append([(i, 4 - i) for i in range(5)])
    return lines


def card_text(name, card):
    lines = [f"🎱 {name}'s Bingo card:", "  " + "   ".join(COLUMNS)]
    for r in range(5):
        cells = []
        for c in range(5):
            n = card[c][r]
            cells.append("FREE" if n == 0 else f"{n:>2}")
        lines.append("  " + "   ".join(cells))
    return "\n".join(lines)


def has_bingo(card, called):
    for line in card_lines(card):
        ok = True
        for r, c in line:
            n = card[c][r]
            if n != 0 and n not in called:
                ok = False
                break
        if ok:
            return True
    return False


class BingoGame:
    def __init__(self, runtime, starter_id, starter_name):
        self.runtime = runtime
        self.starter_id = int(starter_id or 0)
        self.starter_name = starter_name or "Player"
        self.players = {}          # uid -> {"name", "card"}
        self.called = []
        self.active = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    # ------------------------------------------------------------------ setup
    def _gather_players(self):
        client = self.runtime.client
        raw_users = []
        try:
            raw_users = list(client.server_users() or []) if client else []
        except Exception:
            raw_users = []
        my_channel = int(getattr(client, "my_channel_id", 0) or 0)
        seen = set()
        out = []
        for u in raw_users:
            try:
                uid = int(u.nUserID)
                if uid == int(getattr(client, "my_user_id", 0) or 0):
                    continue
                chan = int(u.nChannelID)
                if my_channel and chan != my_channel:
                    continue
                name = str(getattr(u, "szNickname", "") or getattr(u, "szUsername", "") or "").strip() or f"User {uid}"
            except Exception:
                continue
            if uid in seen:
                continue
            seen.add(uid)
            out.append((uid, name))
        if self.starter_id and self.starter_id not in seen:
            out.insert(0, (self.starter_id, self.starter_name))
        return out

    def start(self):
        players = self._gather_players()
        if not players:
            self.runtime._reply_now("❌ No players are in the channel to start a bingo game.")
            return False
        self._lock.acquire()
        try:
            for uid, name in players:
                self.players[uid] = {"name": name, "card": make_card()}
            self.active = True
        finally:
            self._lock.release()
        # Send cards by private message.
        for uid, info in self.players.items():
            self.runtime._send_dm(uid, card_text(info["name"], info["card"]))
        names = ", ".join(info["name"] for info in self.players.values())
        self.runtime._reply_now(
            f"🎱 Bingo started! Players: {names}\n"
            "Numbers are called every 8 seconds. Type 'bingo' when you have 5 in a row. "
            "Type 'bingo stop' to cancel.")
        self._thread = threading.Thread(target=self._run, daemon=True, name="MediaBotBingo")
        self._thread.start()
        return True

    # ------------------------------------------------------------------ game
    def _run(self):
        try:
            pool = list(range(1, 76))
            random.shuffle(pool)
            if self._stop.wait(5.0):
                return
            while not self._stop.is_set():
                if not pool:
                    self.runtime._reply_now("🎱 All numbers were called. No winner this round.")
                    break
                num = pool.pop()
                with self._lock:
                    if not self.active:
                        return
                    self.called.append(num)
                letter = COLUMNS[(num - 1) // 15]
                self.runtime._reply_now(f"🎱 {letter} - {num}")
                # Check for automatic wins is not needed; players call bingo.
                if self._stop.wait(8.0):
                    return
        finally:
            self._finish_locked(silent=True)

    def claim(self, uid, name):
        uid = int(uid or 0)
        with self._lock:
            if not self.active:
                self.runtime._reply_now("No bingo game is running.")
                return
            info = self.players.get(uid)
            if info is None:
                self.runtime._reply_now(f"⚠️ {name}, you are not part of this bingo game.")
                return
            card = info["card"]
            called = set(self.called)
        if has_bingo(card, called):
            winner = info["name"]
            self.runtime._reply_now(f"🎉 BINGO! {winner} has won the game! Congratulations!")
            self.stop(silent=True)
        else:
            self.runtime._reply_now(f"❌ Not yet, {info['name']}! Keep listening.")

    def stop(self, silent=False, reason=None):
        was_active = self.active
        self.active = False
        self._stop.set()
        if not silent and was_active:
            self.runtime._reply_now("🎱 The bingo game was stopped.")
        elif reason and was_active:
            self.runtime._reply_now(reason)
        self._finish_locked(silent=True)

    def _finish_locked(self, silent=True):
        self.active = False
        self._stop.set()
        rt = self.runtime
        if getattr(rt, "bingo", None) is self:
            rt.bingo = None
