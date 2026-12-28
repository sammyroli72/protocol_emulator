#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assembler for the protocol emulator's instruction set.

    python3 tools/pasm.py programs/uart_tx.pasm

prints one 16-bit hex word per instruction. From Python, use assemble(text).
"""

import re
import sys
from dataclasses import dataclass, field

IN_SRC = {"pins": 0, "x": 1, "y": 2, "null": 3, "isr": 6, "osr": 7}
OUT_DST = {"pins": 0, "x": 1, "y": 2, "null": 3, "pindirs": 4, "pc": 5}
MOV_DST = {"pins": 0, "x": 1, "y": 2, "pc": 5, "isr": 6, "osr": 7}
MOV_SRC = IN_SRC
SET_DST = {"pins": 0, "x": 1, "y": 2, "pindirs": 4}
JMP_COND = {"": 0, "!x": 1, "x--": 2, "!y": 3, "y--": 4, "x!=y": 5, "pin": 6, "!osre": 7}


class AsmError(Exception):
    pass


@dataclass
class Program:
    name: str = ""
    code: list = field(default_factory=list)
    labels: dict = field(default_factory=dict)
    side_count: int = 0
    side_pindir: bool = False
    wrap_bottom: int = 0
    wrap_top: int = 0


def _number(text, low, high, what):
    try:
        value = int(text, 0)
    except ValueError:
        raise AsmError(f"{what}: expected a number, got '{text}'") from None
    if not low <= value <= high:
        raise AsmError(f"{what} must be {low}..{high}, got {value}")
    return value


def _lookup(table, key, what):
    if key not in table:
        raise AsmError(f"bad {what} '{key}', expected one of: {', '.join(k for k in table if k)}")
    return table[key]


def _encode(text, labels):
    """Return opcode and operands, without the side-set/delay field."""
    op, _, rest = text.partition(" ")
    args = [a.strip() for a in rest.split(",")] if rest.strip() else []

    def need(count):
        if len(args) != count:
            raise AsmError(f"'{op}' needs {count} operand(s), got {len(args)}")

    if op == "nop":
        need(0)
        return _encode("mov y, y", labels)
    if op == "jmp":
        if len(args) == 1:
            args.insert(0, "")
        need(2)
        cond = _lookup(JMP_COND, args[0].replace(" ", ""), "jmp condition")
        target = labels[args[1]] if args[1] in labels else _number(args[1], 0, 31, "jmp target")
        return 0 << 13 | cond << 5 | target
    if op == "wait":
        words = rest.split()
        if len(words) != 3 or words[1] not in ("pin", "gpio"):
            raise AsmError("expected: wait <0|1> <pin|gpio> <number>")
        level = _number(words[0], 0, 1, "wait level")
        index = _number(words[2], 0, 15, "wait pin")
        return 1 << 13 | level << 7 | (words[1] == "gpio") << 5 | index
    if op in ("in", "out"):
        need(2)
        loc = _lookup(IN_SRC if op == "in" else OUT_DST, args[0], f"{op} operand")
        count = _number(args[1], 1, 16, "bit count")
        return (2 if op == "in" else 3) << 13 | loc << 5 | (count & 15)
    if op in ("push", "pull"):
        words = rest.split()
        only_if = "iffull" if op == "push" else "ifempty"
        bad = set(words) - {only_if, "block", "noblock"}
        if bad or {"block", "noblock"} <= set(words):
            raise AsmError(f"expected: {op} [{only_if}] [block|noblock]")
        return (4 << 13 | (op == "pull") << 7 | (only_if in words) << 6
                | ("noblock" not in words) << 5)
    if op == "mov":
        need(2)
        dst = _lookup(MOV_DST, args[0], "mov destination")
        src, mode = args[1], 0
        if src[:1] in ("!", "~"):
            src, mode = src[1:].strip(), 1
        elif src.startswith("::"):
            src, mode = src[2:].strip(), 2
        return 5 << 13 | dst << 5 | mode << 3 | _lookup(MOV_SRC, src, "mov source")
    if op == "set":
        need(2)
        dst = _lookup(SET_DST, args[0], "set destination")
        return 7 << 13 | dst << 5 | _number(args[1], 0, 31, "set value")
    raise AsmError(f"unknown instruction '{op}'")


def assemble(source):
    prog = Program()
    pending = []  # (line number, instruction text)
    wrap_top = None

    # Pass 1: directives, labels and instruction addresses
    for lineno, raw in enumerate(source.splitlines(), 1):
        line = re.sub(r"\s+", " ", raw.split(";")[0]).strip().lower()
        try:
            label = re.match(r"([a-z_]\w*):\s*", line)
            if label:
                if label[1] in prog.labels:
                    raise AsmError(f"label '{label[1]}' defined twice")
                prog.labels[label[1]] = len(pending)
                line = line[label.end():]
            if not line:
                continue
            words = line.split()
            if words[0] == ".program" and len(words) == 2:
                prog.name = words[1]
            elif words[0] == ".side_set" and len(words) in (2, 3):
                prog.side_count = _number(words[1], 1, 2, "side_set count")
                if words[2:] not in ([], ["pindirs"]):
                    raise AsmError("expected: .side_set <count> [pindirs]")
                prog.side_pindir = bool(words[2:])
            elif line == ".wrap_target":
                prog.wrap_bottom = len(pending)
            elif line == ".wrap":
                if not pending:
                    raise AsmError(".wrap before any instruction")
                wrap_top = len(pending) - 1
            elif line.startswith("."):
                raise AsmError(f"bad directive '{line}'")
            else:
                pending.append((lineno, line))
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}") from None

    if not 1 <= len(pending) <= 32:
        raise AsmError(f"program has {len(pending)} instructions, must be 1..32")
    prog.wrap_top = len(pending) - 1 if wrap_top is None else wrap_top

    # Pass 2: encode
    delay_bits = 5 - prog.side_count
    for lineno, line in pending:
        try:
            delay = side = 0
            m = re.search(r"\[ ?(\w+) ?\]$", line)
            if m:
                delay = _number(m[1], 0, (1 << delay_bits) - 1, "delay")
                line = line[:m.start()].strip()
            m = re.search(r" side (\w+)$", line)
            if m:
                if not prog.side_count:
                    raise AsmError("'side' used without .side_set")
                side = _number(m[1], 0, (1 << prog.side_count) - 1, "side value")
                line = line[:m.start()].strip()
            elif prog.side_count:
                raise AsmError("every instruction needs 'side' when .side_set is used")
            prog.code.append(_encode(line, prog.labels) | (side << delay_bits | delay) << 8)
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}") from None
    return prog


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        with open(sys.argv[1]) as f:
            for word in assemble(f.read()).code:
                print(f"{word:04x}")
    except (AsmError, OSError) as e:
        sys.exit(f"error: {e}")
