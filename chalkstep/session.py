"""Portable debugger bookmarks. Restore by verified, host-bounded replay."""
from __future__ import annotations

import json
from typing import NoReturn

from .format import dumps, loads, strict_json
from .model import (
    DEFAULT_LIMIT, MAX_CODE, MAX_SLOTS, STOP_OPS, ChalkError, OutputLimit, Span,
    require_limit, require_output_limit,
)
from .probe import MAX_PROBES
from .vm import MAX_HISTORY, Change, Machine

MAX_SESSION = 8 * 1024 * 1024
_SESSION = "chalkstep-session/1"
_CONDITIONAL = "chalkstep-session/2"
_ADDRESSES = "chalkstep-session/3"
_OUTPUT_CAP = "chalkstep-session/4"
_FIELDS = frozenset({
    "format", "program", "inputs", "limit", "steps", "spent", "history", "retained",
    "breakpoints", "watchpoints", "paused", "watched",
})


def _bad(message: str) -> NoReturn:
    raise ChalkError("restore", message, Span(0, 0))


def save_session(machine: Machine) -> str:
    """Save the information needed to replay the current timeline, never raw VM state."""
    if type(machine) is not Machine:
        raise TypeError("expected a Machine")
    if machine.limit >= 10**18 or (machine.output_limit is not None and machine.output_limit >= 10**18):
        raise ValueError("session budgets are limited to 18 decimal digits")
    data = {
        "format": _SESSION, "program": dumps(machine.program), "inputs": machine.inputs,
        "limit": machine.limit, "steps": machine.steps, "spent": machine.spent,
        "history": machine.history_capacity, "retained": machine.history_size,
        "breakpoints": sorted(machine.breakpoints), "watchpoints": sorted(machine.watchpoints),
        "paused": machine._paused_at == machine.pc, "watched": machine.last_watch is not None,
    }
    if machine.output_limit is not None:
        data["format"] = _OUTPUT_CAP
        data["output_limit"] = machine.output_limit
    elif machine.pc_breakpoints:
        data["format"] = _ADDRESSES
    elif machine.conditions:
        data["format"] = _CONDITIONAL
    if data["format"] != _SESSION:
        data["conditions"] = sorted(machine.conditions.items())
    if data["format"] in (_ADDRESSES, _OUTPUT_CAP):
        data["pc_breakpoints"] = sorted(machine.pc_breakpoints)
    return json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=True) + "\n"


def restore_session(text: str, *, max_limit: int = DEFAULT_LIMIT,
                    max_output: int | None = None) -> Machine:
    """Validate and reconstruct a fresh VM. max_limit belongs to the calling host."""
    require_limit(max_limit)
    require_output_limit(max_output)
    if type(text) is not str:
        raise TypeError("session must be a string")
    if len(text) > MAX_SESSION or len(text.encode("utf-8", "surrogatepass")) > MAX_SESSION:
        _bad("session exceeds 8 MiB")
    data = strict_json(text, "session")
    if type(data) is not dict:
        _bad("expected a session record")
    conditions, addresses = [], []
    version = data.get("format")
    expected = _FIELDS
    output_limit = max_output
    if version == _OUTPUT_CAP:
        expected = expected | {"pc_breakpoints", "conditions", "output_limit"}
        stored = data.get("output_limit")
        if type(stored) is not int or not 0 <= stored < 10**18:
            _bad("invalid output limit")
        output_limit = stored if max_output is None else min(stored, max_output)
    elif version == _ADDRESSES:
        expected = expected | {"pc_breakpoints", "conditions"}
    elif version == _CONDITIONAL:
        expected = expected | {"conditions"}
    elif version != _SESSION:
        _bad("unsupported or malformed session record")
    if set(data) != expected:
        _bad("unsupported or malformed session record")
    if version != _SESSION:
        conditions = data["conditions"]
        minimum = 1 if version == _CONDITIONAL else 0
        if type(conditions) is not list or not minimum <= len(conditions) <= MAX_PROBES:
            _bad("invalid conditional breakpoint list")
    if version in (_ADDRESSES, _OUTPUT_CAP):
        addresses = data["pc_breakpoints"]
        minimum = 1 if version == _ADDRESSES else 0
        if (type(addresses) is not list or not minimum <= len(addresses) <= MAX_CODE
                or any(type(pc) is not int for pc in addresses)
                or len(addresses) != len(set(addresses))):
            _bad("invalid instruction breakpoint list")
    if type(data["program"]) is not str or type(data["inputs"]) is not dict:
        _bad("expected bytecode text and an input object")
    if any(type(data[key]) is not int for key in ("limit", "steps", "spent", "history", "retained")):
        _bad("non-integer session counter")
    steps, spent, limit = data["steps"], data["spent"], data["limit"]
    cap, retained = data["history"], data["retained"]
    if not 1 <= limit <= min(max_limit, 10**18 - 1):
        _bad("saved execution budget exceeds the host limit or is invalid")
    if not 0 <= steps <= spent <= limit:
        _bad("inconsistent execution counters")
    if not 0 <= cap <= MAX_HISTORY or not 0 <= retained <= min(cap, steps):
        _bad("inconsistent history counters")
    if steps - retained > max(0, spent - cap):
        _bad("impossible history eviction count")
    if any(type(data[k]) is not bool for k in ("paused", "watched")):
        _bad("pause flags must be booleans")
    if data["paused"] and data["watched"]:
        _bad("conflicting stop reasons")
    for field, kind, bound in (("breakpoints", int, MAX_CODE), ("watchpoints", str, MAX_SLOTS)):
        values = data[field]
        if (type(values) is not list or len(values) > bound or any(type(v) is not kind for v in values)
                or len(values) != len(set(values))):
            _bad(f"invalid {field}")

    program = loads(data["program"])
    machine = Machine(program, inputs=data["inputs"], history=cap, limit=limit,
                      output_limit=output_limit)
    try:
        for pc in addresses:
            machine.add_pc_breakpoint(pc)
        for line in data["breakpoints"]:
            machine.add_breakpoint(line)
        for name in data["watchpoints"]:
            machine.watch(name)
        seen = set()
        for pair in conditions:
            if (type(pair) is not list or len(pair) != 2 or type(pair[0]) is not int
                    or type(pair[1]) is not str or pair[0] not in machine.breakpoints
                    or pair[0] in seen):
                _bad("invalid condition entry")
            seen.add(pair[0])
            machine.add_breakpoint(pair[0], condition=pair[1])
    except ValueError as exc:
        _bad(str(exc))

    # Replay ignores debugger stops. No PRINT is sent to a host stream.
    event = None
    try:
        for index in range(steps):
            if machine.halted:
                _bad("saved timeline extends past HALT")
            if index == steps - 1 and data["watched"]:
                event = machine.step()
            else:
                machine._advance()
    except OutputLimit:
        _bad("saved output exceeds the effective output limit")
    except ChalkError as exc:
        if exc.phase == "restore":
            raise
        _bad(f"saved timeline crosses a fault at pc {machine.pc}")

    if data["watched"]:
        if not event or not event.write or event.write[1] == event.write[2]:
            _bad("watch stop does not follow a changed slot")
        slot, old, new = event.write
        machine._last_watch = Change(event.pc, slot, program.slots[slot], old, new)
    if data["paused"]:
        if machine.halted or (machine.instruction.op not in STOP_OPS
                              and machine.pc not in machine.pc_breakpoints):
            _bad("breakpoint pause requires a statement marker or instruction breakpoint")
        machine._paused_at = machine.pc
    while machine.history_size > retained:
        machine._history.popleft()
    machine._spent = spent
    return machine
