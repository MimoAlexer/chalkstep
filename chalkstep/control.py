"""Bounded, data-only debugger requests over a pair of byte streams."""
from __future__ import annotations

from dataclasses import asdict
import json
from typing import BinaryIO

from .format import strict_json
from .model import DEFAULT_LIMIT, MAX_INT, ChalkError, Program, SourceMap
from .tracecheck import error_record, trace_record
from .verify import stack_effect
from .vm import Machine

PROTOCOL = "chalkstep-control/1"
MAX_REQUESTS = 4096
MAX_LINE = 8192
MAX_RESPONSE = 512 * 1024
MAX_TRAFFIC = 16 * 1024 * 1024
MAX_STOPS = 128
MAX_PAGE = 16
MAX_OUTPUT_PAGE = 1024
MAX_INSPECTION = 1 << 20
MAX_SOURCE_PAGE = 4096
MAX_CODE_PAGE = 64
MAX_ORIGINS = 128

# Each command has an exact set of permitted field combinations. Never dispatch
# a client-provided attribute name or interpret a textual debugger command.
_FORWARD = ("step", "continue", "next", "over", "finish", "until-print", "until-branch")
_BACKWARD = ("back", "prev", "rewind")
_NO_ARGS = ("state", "preview", "quit", "back", "prev", *_FORWARD)
_FORMS = {op: (set(),) for op in _NO_ARGS}
_FORMS.update({
    "continue": (set(), {"quantum"}),
    "break": ({"pc"}, {"line"}, {"line", "condition"}),
    "delete": ({"pc"}, {"line"}),
    "watch": ({"name"},),
    "unwatch": ({"name"},),
    "inspect": ({"expression"},),
    "history": (set(), {"count"}),
    "output": (set(), {"start"}, {"count"}, {"start", "count"}),
    "rewind": ({"step"},),
    "seek": ({"step"},),
    "reverse": (set(),),
    "decisions": (set(), {"count"}),
    "why": tuple({target} | extra
                 for target in ("name", "slot", "stack", "output", "branch")
                 for extra in (set(), {"max_nodes"})),
    "source": (set(), {"start"}, {"count"}, {"start", "count"}),
    "code": (set(), {"start"}, {"count"}, {"start", "count"}),
})


def _parse(line: bytes) -> dict:
    try:
        request = strict_json(line.decode("utf-8"), "request")
    except UnicodeDecodeError:
        raise ValueError("request must be UTF-8") from None
    except ChalkError as exc:
        raise ValueError(exc.message) from None
    if type(request) is not dict or type(request.get("op")) is not str:
        raise ValueError("expected an object with a string op")
    op = request["op"]
    if op not in _FORMS:
        raise ValueError("unknown debugger operation")
    if request.keys() - {"op"} not in _FORMS[op]:
        raise ValueError(f"invalid fields for {op}")
    for key, value in request.items():
        if key in ("op", "name", "condition", "expression"):
            if type(value) is not str or any(0xd800 <= ord(ch) <= 0xdfff for ch in value):
                raise ValueError(f"{key} must be Unicode text")
        else:
            lower = 0 if key in ("start", "pc", "stack", "slot") else 1
            if type(value) is not int or not lower <= value <= (1 << 63) - 1:
                raise ValueError(f"{key} must be an integer from {lower} to 2**63 - 1")
    return request


class _Controller:
    def __init__(self, machine: Machine):
        self.vm = machine
        self.fault: dict | None = None
        self.inspection_left = MAX_INSPECTION

    def _diagnostic(self, error: ChalkError, expression: str = "") -> dict:
        if error.phase == "condition":
            return error_record(error, SourceMap(expression), "<condition>")["error"]
        return error_record(error, self.vm.source_map, self.vm.program.name, calls=True)["error"]

    def _state(self, full: bool) -> dict:
        vm = self.vm
        ins = vm.instruction
        line, column = vm.source_map.location(ins.span.start)
        state = {
            "pc": vm.pc, "op": ins.op, "arg": ins.arg, "line": line, "column": column,
            "start": ins.span.start, "end": ins.span.end, "halted": vm.halted,
            "steps": vm.steps, "spent": vm.spent, "limit": vm.limit,
            "history_size": vm.history_size, "output_count": vm.output_count,
            "last_output": vm.last_output, "faulted": self.fault is not None,
            "inspection_left": self.inspection_left,
        }
        if full:
            state.update(
                program={"name": vm.program.name, "instructions": len(vm.program.code),
                         "characters": len(vm.program.source)},
                stack=list(vm.stack), slots=list(vm.slots), slot_names=list(vm.program.slots),
                variables=vm.variables, inputs=vm.inputs, output_limit=vm.output_limit,
                history_capacity=vm.history_capacity, fault=self.fault,
                frames=[{"site": f.site, "end": f.end,
                         "name": vm.program.source[f.call.start:f.call.end],
                         "call": asdict(f.call)} for f in vm.frames],
                breakpoints=sorted(vm.breakpoints), pc_breakpoints=sorted(vm.pc_breakpoints),
                conditions=[{"line": k, "condition": v} for k, v in sorted(vm.conditions.items())],
                watchpoints=sorted(vm.watchpoints),
            )
        return state

    def reply(self, seq: int, reason: str, *, error: dict | None = None, **fields) -> dict:
        response = {"protocol": PROTOCOL, "seq": seq, "ok": error is None, "reason": reason,
                    "state": self._state(reason == "state"), **fields}
        if error is not None:
            response["error"] = error
        return response

    def _stop(self, request: dict) -> None:
        vm = self.vm
        adding = request["op"] in ("break", "watch")
        if "pc" in request:
            current, key = vm.pc_breakpoints, request["pc"]
            change = vm.add_pc_breakpoint if adding else vm.remove_pc_breakpoint
        elif "line" in request:
            current, key = vm.breakpoints, request["line"]
            change = vm.add_breakpoint if adding else vm.remove_breakpoint
        else:
            current, key = vm.watchpoints, request["name"]
            change = vm.watch if adding else vm.unwatch
        if (adding and key not in current and
                len(vm.breakpoints) + len(vm.pc_breakpoints) + len(vm.watchpoints) >= MAX_STOPS):
            raise ValueError(f"at most {MAX_STOPS} debugger stops")
        if adding and "line" in request:
            vm.add_breakpoint(key, condition=request.get("condition"))
        else:
            change(key)

    def _advance(self, request: dict) -> tuple[str, dict]:
        vm = self.vm
        op = request["op"]
        if self.fault is not None:
            raise ValueError("execution faulted, rewind before continuing")
        if op == "step":
            event = vm.step()
            return ("halt" if vm.halted else "step",
                    {"event": trace_record(event) if event is not None else None})
        if op == "continue":
            reason = vm.run_for(request["quantum"]) if "quantum" in request else vm.resume()
        else:
            reason = {"next": vm.next_statement, "over": vm.step_over, "finish": vm.finish,
                      "until-print": vm.run_to_output, "until-branch": vm.run_to_branch}[op]()
        return self._stopped(reason)

    def _stopped(self, reason: str) -> tuple[str, dict]:
        vm = self.vm
        if reason == "watchpoint":
            return reason, {"change": asdict(vm.last_watch)}
        if reason == "condition-error":
            line = vm.source_map.location(vm.instruction.span.start)[0]
            diagnostic = self._diagnostic(vm.last_condition_error, vm.conditions[line])
            return reason, {"condition_error": diagnostic}
        return reason, {}

    def _page(self, request: dict) -> dict:
        vm = self.vm
        source = request["op"] == "source"
        maximum = MAX_SOURCE_PAGE if source else MAX_CODE_PAGE
        total = len(vm.program.source) if source else len(vm.program.code)
        start = request.get("start", 0 if source else vm.pc)
        count = request.get("count", maximum if source else 10)
        if start > total or count > maximum:
            raise ValueError(f"start must be at most {total} and count at most {maximum}")
        end = min(total, start + count)
        result = {"start": start, "end": end, "total": total}
        if source:
            return result | {"text": vm.program.source[start:end]}
        instructions = []
        for pc in range(start, end):
            ins = vm.program.code[pc]
            line, column = vm.source_map.location(ins.span.start)
            height = vm.verification.heights[pc]
            pop, push = stack_effect(ins.op)
            mask = vm.verification.initialized[pc]
            instructions.append({
                "pc": pc, "op": ins.op, "arg": ins.arg, "start": ins.span.start, "end": ins.span.end,
                "line": line, "column": column, "height": height, "after": height - pop + push,
                "successors": list(vm.verification.successors[pc]),
                "initialized": [slot for slot in range(mask.bit_length()) if mask & (1 << slot)],
            })
        return result | {"instructions": instructions}

    def _inspect_history(self, request: dict) -> tuple[str, dict]:
        op, vm = request["op"], self.vm
        if request.get("count", 0) > MAX_CODE_PAGE:
            raise ValueError(f"at most {MAX_CODE_PAGE} decisions per request")
        if request.get("max_nodes", 0) > MAX_ORIGINS:
            raise ValueError(f"at most {MAX_ORIGINS} origins per request")
        # Reserve one whole pass even if a recent match ends it early. Repeated
        # unsuccessful reverse searches must not bypass the guest's work cap.
        if vm.history_size > self.inspection_left:
            raise ValueError("history inspection budget exhausted")
        self.inspection_left -= vm.history_size
        if op == "decisions":
            return op, {"decisions": [d.report() for d in vm.decisions(request.get("count", 10))]}
        if op == "why":
            selector = {k: v for k, v in request.items() if k != "op"}
            return op, {"explanation": vm.why(**selector).report()}
        reason = vm.reverse_continue()
        self.fault = None
        return self._stopped(reason)

    def _dispatch(self, request: dict) -> tuple[str, dict]:
        op = request["op"]
        vm = self.vm
        if op in ("source", "code"):
            return op, self._page(request)
        if op in ("decisions", "why", "reverse"):
            return self._inspect_history(request)
        if op in ("state", "quit"):
            return op, {}
        if op == "preview":
            event = vm.preview()
            return op, {"event": trace_record(event) if event is not None else None}
        if op == "seek":
            target = request["step"]
            if self.fault is not None and target > vm.steps:
                raise ValueError("execution faulted, rewind before continuing")
            reason = vm.seek(target)
            self.fault = None
            return reason, {}
        if op in _FORWARD:
            return self._advance(request)
        if op in _BACKWARD:
            if op == "back":
                vm.back()
            elif op == "prev":
                vm.previous_statement()
            else:
                vm.rewind(request["step"])
            self.fault = None
            return op, {}
        if op in ("break", "delete", "watch", "unwatch"):
            self._stop(request)
            return op, {}
        if op == "inspect":
            return op, {"value": vm.inspect(request["expression"])}
        if op == "history":
            count = request.get("count", 10)
            if count > MAX_PAGE:
                raise ValueError(f"at most {MAX_PAGE} events per history request")
            return op, {"events": [trace_record(event) for event in vm.recent(count)]}
        if op == "output":
            start, count = request.get("start", 0), request.get("count", 64)
            if count > MAX_OUTPUT_PAGE:
                raise ValueError(f"at most {MAX_OUTPUT_PAGE} values per output request")
            return op, {"start": start, "values": list(vm.output_slice(start, count))}
        raise AssertionError("unhandled control request")

    def handle(self, seq: int, line: bytes) -> dict:
        try:
            request = _parse(line)
            reason, fields = self._dispatch(request)
        except ValueError as exc:
            return self.reply(seq, "request-error", error={"phase": "request", "message": str(exc)})
        except ChalkError as exc:
            diagnostic = self._diagnostic(exc, request.get("condition", request.get("expression", "")))
            if request["op"] == "seek" or request["op"] in _FORWARD:
                self.fault = diagnostic
                reason = "fault"
            else:
                reason = "inspection-error"
            return self.reply(seq, reason, error=diagnostic)
        return self.reply(seq, reason, **fields)


def write_reply(replies: BinaryIO, result: dict) -> int:
    """Use the protocol encoding even if the host configured a different stdout codec."""
    encoded = (json.dumps(result, separators=(",", ":")) + "\n").encode("ascii")
    if len(encoded) > MAX_RESPONSE:
        raise AssertionError("control reply exceeded its structural bound")
    pending = memoryview(encoded)
    while pending:
        sent = replies.write(pending)
        if not sent:
            raise OSError("debugger reply stream did not accept bytes")
        pending = pending[sent:]
    replies.flush()
    return len(encoded)


def startup_error(error: dict) -> dict:
    return {"protocol": PROTOCOL, "seq": 0, "ok": False,
            "reason": "startup-error", "state": None, "error": error}


def control_session(program: Program, requests: BinaryIO, replies: BinaryIO, *,
            inputs: dict[str, int] | None = None, limit: int = DEFAULT_LIMIT,
            output_limit: int | None = None, history: int = 4096,
            max_requests: int = MAX_REQUESTS) -> int:
    """Serve one verified debugger session. Own no files and never close the caller's streams.

    Startup failures raise before reading any requests. Return 1 after any unsuccessful
    reply, even when later requests recover. A hard stream limit also ends the session.
    """
    if type(max_requests) is not int or not 1 <= max_requests <= MAX_REQUESTS:
        raise ValueError(f"max_requests must be an integer from 1 to {MAX_REQUESTS}")
    for key, value in (("limit", limit), ("output_limit", output_limit)):
        if type(value) is int and value > MAX_INT:
            raise ValueError(f"{key} exceeds the signed 64-bit protocol range")
    session = _Controller(Machine(program, inputs=inputs, limit=limit, history=history,
                                  output_limit=output_limit))
    failed = False
    written = 0
    for seq in range(1, max_requests + 2):
        line = requests.readline(MAX_LINE + 1)
        if not line:
            break
        if type(line) is not bytes:
            raise TypeError("control requires binary streams")
        stop = None
        if seq > max_requests:
            stop = f"request limit {max_requests} reached"
        elif len(line) > MAX_LINE:
            stop = f"request exceeds {MAX_LINE} bytes"
        elif written + MAX_RESPONSE + 2048 > MAX_TRAFFIC:
            # Reserve a worst-case reply before allowing any effect.
            stop = "insufficient remaining reply budget"
        if stop:
            result = session.reply(seq, "limit", error={"phase": "limit", "message": stop})
        else:
            result = session.handle(seq, line)
        written += write_reply(replies, result)
        failed |= not result["ok"]
        if stop or result["reason"] == "quit":
            break
    return int(failed)
