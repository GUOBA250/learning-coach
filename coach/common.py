"""Local file locks and teaching limits shared by both installations."""

import fcntl
from contextlib import contextmanager
from dataclasses import asdict, dataclass


@contextmanager
def lock(home):
    if home.is_symlink() or (home / "lock").is_symlink():
        raise ValueError("unexpected lock path")
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (home / "lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


@dataclass(frozen=True)
class Limits:
    reserve_minutes: int = 2
    stalled_rounds: int = 2
    hint_rounds: int = 2

    def __post_init__(self):
        for value, upper in (
            (self.reserve_minutes, 30),
            (self.stalled_rounds, 6),
            (self.hint_rounds, 6),
        ):
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError("invalid lesson support threshold")


def limits(data=None):
    if data is not None and not isinstance(data, dict):
        raise ValueError("invalid support config")
    return asdict(Limits(**(data or {})))
