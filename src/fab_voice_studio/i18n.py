"""Every visible string passes through tr(), so a Bangla interface can follow as one dictionary."""

TABLE: dict[str, str] = {}


def tr(text: str) -> str:
    return TABLE.get(text, text)


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def count(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"
