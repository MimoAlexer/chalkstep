"""An opt-in, bounded observation of the verifier's real FIFO worklist."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from itertools import islice

from .model import Instruction

MAX_VISITS = 256


def _slots(mask: int) -> list[int]:
    return [slot for slot in range(mask.bit_length()) if mask & (1 << slot)]


def _facts(height: int, mask: int) -> dict:
    return {"height": height, "slots": _slots(mask)}


def _label(facts: dict | None) -> str:
    if facts is None:
        return "rejected"
    return f"h={facts['height']} slots={facts['slots']}"


class VerificationLog:
    """Record a bounded page. Every verification still runs to completion."""

    def __init__(self, *, start: int = 1, count: int = 20):
        if type(start) is not int or start < 1:
            raise ValueError("start must be a positive one-based visit")
        if type(count) is not int or not 1 <= count <= MAX_VISITS:
            raise ValueError(f"count must be between 1 and {MAX_VISITS}")
        self._start, self._count = start, count
        self._reset()
        self._accepted = None

    def _reset(self) -> None:
        self._accepted = False
        self._visits = 0
        self._rows: list[dict] = []
        self._current: dict | None = None
        self._counts = dict.fromkeys(("new", "stable", "narrow", "conflict"), 0)

    def _visit(self, pc: int, ins: Instruction, height: int, mask: int, pending: deque) -> None:
        self._visits += 1
        self._current = None
        if not self._start <= self._visits < self._start + self._count:
            return
        self._current = {
            "visit": self._visits, "pc": pc, "op": ins.op, "arg": ins.arg,
            "start": ins.span.start, "end": ins.span.end,
            "before": _facts(height, mask), "after": None, "edges": [],
            "waiting": len(pending), "queue": list(islice(pending, 8)),
        }
        self._rows.append(self._current)

    def _transfer(self, height: int, mask: int) -> None:
        if self._current is not None:
            self._current["after"] = _facts(height, mask)

    def _edge(self, target: int, action: str, queued: bool, height: int,
              prior: int, common: int | None) -> None:
        self._counts[action] += 1
        if self._current is not None:
            self._current["edges"].append({
                "target": target, "action": action, "queued": queued,
                "previous": None if height == -1 else _facts(height, prior),
                "slots": None if common is None else _slots(common),
                "removed": [] if common is None else _slots(prior & ~common),
            })

    @property
    def started(self) -> bool:
        return self._accepted is not None

    def report(self) -> dict:
        """Return independent JSON-ready data, including facts before a failure."""
        end = self._start + self._count
        return {"accepted": self._accepted, "visits": self._visits,
                "edges": self._counts.copy(), "rows": deepcopy(self._rows),
                "start": self._start, "next_visit": end if end <= self._visits else None}

    def render(self) -> str:
        data = self.report()
        lines = [f"Verifier worklist  visits={data['visits']}  narrowed={data['edges']['narrow']}"]
        for row in data["rows"]:
            arg = "" if row["arg"] is None else f" {row['arg']}"
            queue = str(row["queue"]) + ("..." if row["waiting"] > 8 else "")
            lines.append(f"  #{row['visit']}  pc={row['pc']}  {row['op']}{arg}  "
                         f"{_label(row['before'])} -> {_label(row['after'])}  waiting={queue}")
            for edge in row["edges"]:
                note = f"    -> pc={edge['target']}  {edge['action']}"
                if edge["removed"]:
                    note += f"  removed={edge['removed']}"
                if edge["action"] == "conflict":
                    note += f"  existing {_label(edge['previous'])}"
                if edge["queued"]:
                    note += "  queued"
                lines.append(note)
        if data["next_visit"] is not None:
            lines.append(f"  continue with --start {data['next_visit']}")
        return "\n".join(lines)
