"""Key tester: which keys were pressed, and which chatter (SPEC 4.1.1).

Pure Python, fed from the service's live ``key-event`` signal with the time
each event arrived. A key chatters when two presses come closer together than
``CHATTER_MS``: faster than a finger taps the same key twice, so the switch
bounced past the firmware's debounce.
"""

from __future__ import annotations

from enum import Enum

CHATTER_MS = 50.0


class KeyState(str, Enum):
    UNTESTED = "untested"
    OK = "ok"
    CHATTER = "chatter"


class KeyTester:
    def __init__(self, indices: list[int] | tuple[int, ...] | set[int] = (),
                 chatter_ms: float = CHATTER_MS) -> None:
        self.chatter_ms = chatter_ms
        self.keys: frozenset[int] = frozenset(indices)
        self.presses: dict[int, int] = {}
        # Shortest gap between two presses of a key that chattered, in ms.
        self.chatter: dict[int, float] = {}
        self._last_press: dict[int, float] = {}

    def reset(self, indices: list[int] | tuple[int, ...] | set[int] | None = None) -> None:
        if indices is not None:
            self.keys = frozenset(indices)
        self.presses.clear()
        self.chatter.clear()
        self._last_press.clear()

    def key_event(self, index: int, pressed: bool, now_ms: float) -> bool:
        """Record an event; True when it changed a key's state or count."""
        if index not in self.keys or not pressed:
            return False
        last = self._last_press.get(index)
        self._last_press[index] = now_ms
        self.presses[index] = self.presses.get(index, 0) + 1
        if last is not None and 0 <= now_ms - last < self.chatter_ms:
            gap = now_ms - last
            self.chatter[index] = min(gap, self.chatter.get(index, gap))
        return True

    def state(self, index: int) -> KeyState:
        if index in self.chatter:
            return KeyState.CHATTER
        return KeyState.OK if index in self.presses else KeyState.UNTESTED

    def states(self) -> dict[int, KeyState]:
        return {i: self.state(i) for i in self.keys}

    @property
    def tested(self) -> int:
        return len(self.presses)

    @property
    def untested(self) -> frozenset[int]:
        return self.keys - self.presses.keys()


__all__ = ["CHATTER_MS", "KeyState", "KeyTester"]
