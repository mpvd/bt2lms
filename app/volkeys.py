"""Phone volume keys -> player volume (AVRCP absolute volume, as reported by bluealsa).

KeyFilter decides which volume values the phone reports are real key presses. Safety first: the player must never
get louder by accident, so anything that is not clearly a key press is dropped:
  - the first value after connecting (the phone sends its stored level then),
  - everything shortly after connecting or after bt2lms set the phone's volume itself (GUARD_S),
  - the value bt2lms set itself (echo, arrives twice) until the first real key press.
"""
GUARD_S = 1.5         # ignore everything this long after connecting / after our own set
FIRST_WINDOW_S = 5    # the first value counts as "stored level" only this long after connecting


def decode(raw: int):
    """bluealsa PCM Volume (uint16, left<<8 | right) -> (level 0..127, muted)."""
    hi = (raw >> 8) & 0xFF
    return hi & 0x7F, bool(hi & 0x80)


def to_player(level: int) -> int:
    return round(level / 127 * 100)


def to_phone(player: int) -> int:
    return max(0, min(127, round(player * 127 / 100)))


class KeyFilter:
    def __init__(self, now: float):
        self.connected = self.since = now
        self.first_seen = False
        self.own = None                   # level bt2lms set itself, until a real key press

    def set_own(self, level: int, now: float):
        self.since, self.own = now, level

    def accept(self, raw: int, now: float):
        """-> (player volume 0..100, muted) for a real key press, else None."""
        level, muted = decode(raw)
        first = not self.first_seen
        self.first_seen = True
        if first and now - self.connected < FIRST_WINDOW_S:
            return None
        if now - self.since < GUARD_S:
            return None
        if self.own is not None and level == self.own:
            return None
        self.own = None
        return to_player(level), muted
