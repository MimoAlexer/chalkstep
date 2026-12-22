"""Chalkstep, a small source-mapped integer language for teaching."""

from .addresses import Address, AddressMap, CallSite, Location, locate
from .assembly import assemble, to_assembly
from .batch import Batch
from .binary import decode_program, pack, unpack
from .binarymap import BinaryMap, BinaryRecord
from .case_debug import Assessment, assess, match_case
from .compare import compare_programs
from .compiler import compare_optimization, compile_source
from .console import Console, ConsoleFailure
from .control import control_session
from .course import dump_course, load_course
from .coursecheck import check_course
from .crosscheck import crosscheck
from .cover import cover_inputs
from .format import disassemble, dumps, loads
from .flow import Block, Edge, FlowGraph
from .inputs import InputMismatch
from .invariant import check_invariant
from .layout import format_source, scan
from .lessons import Case, load_cases, run_suite
from .lint import Diagnostic, lint
from .model import ChalkError, Frame, Instruction, Invocation, OutputLimit, Program, Result, SourceMap, Span
from .mutation import mutate
from .optimize import Comparison, Rewrite
from .practice import Practice, practice
from .prediction import Question, question
from .profile import Profile
from .progress import course_progress
from .provenance import Decision, Origin, Provenance
from .record import record_suite
from .reference import interpret
from .session import restore_session, save_session
from .strengthen import strengthen
from .suggestions import Suggestion, suggest
from .symbols import Occurrence, SourceIndex, Symbol, rename
from .syntax import Token
from .table import trace_table
from .tracecheck import TraceCheck, TraceIssue, check_trace, trace_record
from .tracediff import trace_diff
from .tree import SyntaxNode, SyntaxTree
from .verify import ProofPath, Verification, VerificationError, verify
from .vm import Change, Machine, Trace, run
from .walk import walk
from .statementwalk import statement_walk
from .worklist import VerificationLog
from .workbook import Lesson, lesson, workbook

__version__ = "1.58.0"
__all__ = [
    "Address", "AddressMap", "CallSite", "Location", "locate",
    "Batch", "BinaryMap", "BinaryRecord", "Block", "ChalkError", "Change", "Edge", "FlowGraph", "Instruction", "Invocation", "Machine", "Profile", "Program", "Result", "SourceMap",
    "Practice", "practice", "Question", "question", "Assessment", "OutputLimit", "assess", "match_case",
    "mutate", "strengthen", "compare_programs", "crosscheck", "cover_inputs", "record_suite", "Token", "format_source", "scan",
    "Suggestion", "suggest", "Occurrence", "SourceIndex", "Symbol", "SyntaxNode", "SyntaxTree", "rename",
    "Decision", "Frame", "Origin", "Provenance", "Span", "Trace", "ProofPath", "VerificationLog", "Verification", "VerificationError", "Comparison", "Rewrite", "assemble", "compare_optimization",
    "compile_source", "disassemble", "dumps", "decode_program", "pack", "unpack",
    "Lesson", "lesson", "workbook", "walk", "statement_walk", "trace_table", "dump_course", "load_course", "check_course", "course_progress",
    "check_invariant", "InputMismatch", "Diagnostic", "lint", "TraceCheck", "TraceIssue", "check_trace", "trace_record", "trace_diff",
    "Case", "Console", "ConsoleFailure", "control_session", "interpret", "load_cases", "loads", "restore_session", "run_suite", "run", "save_session", "to_assembly", "verify",
]
