"""Index verified CSB records by file offset and instruction address."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .binary import _decode
from .model import SourceMap, display
from .verify import stack_effect


@dataclass(frozen=True, slots=True)
class BinaryRecord:
    """Half-open file offsets. Repeated records also carry a table index."""
    kind: str
    index: int | None
    start: int
    end: int


class BinaryMap:
    """Decode and verify once. Byte queries are logarithmic and PC queries constant time."""

    def __init__(self, data: bytes):
        records = []

        def mark(kind: str, index: int | None, end: int) -> None:
            start = records[-1].end if records else 0
            records.append(BinaryRecord(kind, index, start, end))

        self.program, self.proof = _decode(data, mark)
        self.records = tuple(records)
        self._data = data
        self._ends = tuple(record.end for record in records)
        self._code = tuple(record for record in records if record.kind == "instruction")
        self._source = SourceMap(self.program.source)
        self._sizes: dict[str, int] = {}
        for record in records:
            self._sizes[record.kind] = self._sizes.get(record.kind, 0) + record.end - record.start

    def at(self, offset: int) -> BinaryRecord:
        if type(offset) is not int or not 0 <= offset < len(self._data):
            raise ValueError(f"byte offset must be between 0 and {len(self._data) - 1}")
        return self.records[bisect_right(self._ends, offset)]

    def instruction(self, pc: int) -> BinaryRecord:
        if type(pc) is not int or not 0 <= pc < len(self._code):
            raise ValueError(f"pc must be between 0 and {len(self._code) - 1}")
        return self._code[pc]

    def _parts(self, record: BinaryRecord, fields: list[tuple[str, int]]) -> list[dict]:
        # The shared decoder has already proved each field is canonical. Split at
        # its terminating byte and show the original octets beside the semantic value.
        start = record.start
        parts = []
        for label, value in fields:
            end = start + 1
            while self._data[end - 1] & 128:
                end += 1
            parts.append({"field": label, "start": start, "end": end, "value": value,
                          "hex": self._data[start:end].hex(" ")})
            start = end
        if start != record.end:
            raise AssertionError("field widths do not cover record")
        return parts

    def _describe(self, rec: BinaryRecord, details: bool) -> dict:
        data = self._data[rec.start:rec.end]
        row = {"kind": rec.kind, "index": rec.index, "start": rec.start, "end": rec.end,
               "hex": data[:24].hex(" "), "omitted": max(0, len(data) - 24)}
        if rec.kind == "magic":
            row["version"] = data[-1]
        elif rec.kind in ("name", "source", "slot"):
            text = (self.program.slots[rec.index] if rec.kind == "slot" else
                    self.program.source if rec.kind == "source" else self.program.name)
            payload = len(text.encode("utf-8"))
            row.update(characters=len(text), utf8_bytes=payload, payload_start=rec.end - payload,
                       preview=text[:64])
        elif rec.kind == "instruction":
            pc = rec.index
            ins = self.program.code[pc]
            height = self.proof.heights[pc]
            pops, pushes = stack_effect(ins.op)
            start, end = ins.span.start, ins.span.end
            line, column = self._source.location(start)
            row.update(pc=pc, op=ins.op, arg=ins.arg, height=height, after=height - pops + pushes,
                       successors=list(self.proof.successors[pc]), line=line, column=column,
                       span={"start": start, "end": end})
            if ins.op in ("JUMP", "JZ"):
                row["target_offset"] = self.instruction(ins.arg).start
            if ins.op in ("INPUT", "STORE", "CLEAR", "LOAD"):
                row["slot_name"] = self.program.slots[ins.arg]
            if details:
                fields = [("opcode", data[0])]
                if ins.arg is not None:
                    field = ("literal" if ins.op == "PUSH" else
                             "target" if "target_offset" in row else "slot")
                    fields.append((field, ins.arg))
                fields.extend([("span_start", start), ("span_length", end - start)])
                row["fields"] = self._parts(rec, fields)
        elif rec.kind == "frame":
            frame = self.program.frames[rec.index]
            start, end = frame.call.start, frame.call.end
            row.update(site=frame.site, end_pc=frame.end, name=self.program.source[start:end],
                       span={"start": start, "end": end})
            if details:
                row["fields"] = self._parts(rec, [
                    ("site", frame.site), ("end_pc", frame.end),
                    ("span_start", start), ("span_length", end - start),
                ])
        else:
            row["count"] = {"slot_count": len(self.program.slots),
                            "instruction_count": len(self._code),
                            "frame_count": len(self.program.frames)}[rec.kind]
        return row

    def report(self, *, offset: int | None = None, pc: int | None = None,
               include_all: bool = False) -> dict:
        """Return detached data. A single selected instruction or frame includes every field."""
        if type(include_all) is not bool or sum((offset is not None, pc is not None, include_all)) > 1:
            raise ValueError("choose one byte offset, one PC or all records")
        if pc is not None:
            selected = (self.instruction(pc),)
        elif offset is not None:
            selected = (self.at(offset),)
        else:
            selected = self.records if include_all else ()
        return {"size": len(self._data), "instructions": len(self._code),
                "frames": len(self.program.frames), "slots": len(self.program.slots),
                "sizes": self._sizes.copy(), "records": [
                    self._describe(rec, details=not include_all) for rec in selected
                ]}


def render_bytes(report: dict) -> str:
    lines = [f"{report['size']} bytes  {report['instructions']} instructions  "
             f"{report['slots']} slots  {report['frames']} frames"]
    if not report["records"]:
        lines.extend(f"  {name:<20} {size:>7} bytes" for name, size in report["sizes"].items())
    for row in report["records"]:
        label = row["kind"]
        if label == "instruction":
            arg = "" if row["arg"] is None else f" {row['arg']}"
            label = (f"pc={row['pc']}  {row['op']}{arg}  stack={row['height']}->{row['after']}"
                     f"  @{row['line']}:{row['column']}")
            if "target_offset" in row:
                label += f"  target byte={row['target_offset']}"
            if "slot_name" in row:
                label += f"  slot={row['slot_name']}"
        elif label == "frame":
            label += f" {row['index']}  {row['name']}  pc=[{row['site']},{row['end_pc']})"
        elif "characters" in row:
            label += f"  {row['utf8_bytes']} UTF-8 bytes  {row['characters']} characters"
            if row["preview"]:
                label += "  " + display(row["preview"])
        elif "count" in row:
            label += f"  {row['count']}"
        elif "version" in row:
            label += f"  CSB v{row['version']}"
        trailer = f" ... (+{row['omitted']})" if row["omitted"] else ""
        lines.append(f"[{row['start']},{row['end']})  {row['hex']}{trailer}  {label}")
        for field in row.get("fields", ()):
            lines.append(f"  [{field['start']},{field['end']})  {field['hex']}"
                         f"  {field['field']}={field['value']}")
    return "\n".join(lines)
