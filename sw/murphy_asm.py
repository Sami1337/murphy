#!/usr/bin/env python3
# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""murphy_asm: the assembler for Murphy.

It turns a program that people can read into the 16-bit words that the chip runs.
It also collects the lane settings (pins, traps, speed) that belong to the program.

Use it from the command line:
    python sw/murphy_asm.py programs/uart_tx.asm
    python sw/murphy_asm.py programs/uart_tx.asm -D PERIOD=434 --json uart_tx.json

Or from Python:
    from murphy_asm import assemble_file
    prog = assemble_file("programs/uart_tx.asm", PERIOD=434)
    prog.words        # the program
    prog.registers    # {register number: value}
"""

import argparse
import ast
import json
import operator
import re
import sys

MAX_WORDS = 64

# ---- operation numbers, bits [15:12] ----
SYS, PIN, OUT, IN, WAIT, JMP, JB, SET, MOV, PULL, PUSH = range(11)

SYS_NAMES = {"nop": 0, "sync": 1, "sync half": 2, "crc on": 3, "crc off": 4}
ACTIONS = {"0": 0, "1": 1, "z": 2, "~": 3}          # low, high, let go, toggle
MOV_OPS = {"mov": 0, "not": 1, "add": 2, "sub": 3, "and": 4, "or": 5, "xor": 6, "swap": 7}
MOV_DST = {"x": 0, "y": 1, "osr": 2, "isr": 3, "pc": 4, "pins": 5, "period": 6, "crc": 7}
MOV_SRC = {"x": 0, "y": 1, "osr": 2, "isr": 3, "zero": 4, "pins": 5, "time": 6, "crc": 7}
CONDITIONS = {"bit": 1, "x==0": 4, "y==0": 5, "isr==y": 6, "x==y": 7,
              "txempty": 8, "rxfull": 9, "tick": 10, "crc==0": 11}
RESERVED = set(MOV_DST) | set(MOV_SRC) | {"none", "bit", "tick", "txempty", "rxfull"}

# ---- lane register numbers ----
REG = {"QUEUE": 0, "STATUS": 1, "PERIOD": 2, "PINS_A": 3, "PINS_B": 4, "WIDTH": 5,
       "TRAP0": 6, "TRAP1": 7, "WDOG": 8, "POLY": 9,
       "F0_CTL": 10, "F0_WHEN": 11, "F0_LEN": 12, "F1_CTL": 13, "F1_WHEN": 14, "F1_LEN": 15,
       "HITS": 16, "LOG": 17, "PC": 18, "SEED": 19}


class AsmError(Exception):
    """A mistake in the program text. The message says which line."""


class Pin:
    """One of the four pins of a program."""

    def __init__(self, index, place, open_drain=False, invert=False):
        self.index = index
        self.place = place
        self.open_drain = open_drain
        self.invert = invert

    def setting(self):
        return self.place | (self.open_drain << 4) | (self.invert << 5)


class Program:
    """The result: words for the program memory and values for the registers."""

    def __init__(self, name):
        self.name = name
        self.words = []
        self.listing = []        # (address, word, source text)
        self.labels = {}
        self.pins = {}
        self.sites = {}
        self.registers = {}
        self.constants = {}

    def as_dict(self):
        return {"name": self.name, "words": self.words, "labels": self.labels,
                "sites": self.sites, "registers": {str(k): v for k, v in self.registers.items()},
                "pins": {n: {"index": p.index, "place": p.place, "open_drain": p.open_drain,
                             "invert": p.invert} for n, p in self.pins.items()}}

    def text(self):
        """A listing: address, word and source side by side."""
        rows = ["; %s: %d of %d words" % (self.name, len(self.words), MAX_WORDS)]
        by_address = {}
        for label, address in self.labels.items():
            by_address.setdefault(address, []).append(label)
        for address, word, source in self.listing:
            for label in by_address.get(address, []):
                rows.append("%s:" % label)
            rows.append("  %02d  %04X  %s" % (address, word, source))
        names = {v: k for k, v in REG.items()}
        rows.append("; registers")
        for number in sorted(self.registers):
            rows.append("  %-8s %04X" % (names[number], self.registers[number]))
        return "\n".join(rows)


# ---- small calculator for constants: numbers, names and + - * // % << >> & | ^ ~ ( ) ----
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.FloorDiv: operator.floordiv, ast.Div: operator.floordiv, ast.Mod: operator.mod,
           ast.LShift: operator.lshift, ast.RShift: operator.rshift,
           ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Invert: operator.invert}


def evaluate(text, names):
    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise AsmError("unknown name '%s'" % node.id)
            return names[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise AsmError("division by zero in '%s'" % text)
            return _BINARY[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](walk(node.operand))
        raise AsmError("cannot calculate '%s'" % text)

    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError:
        raise AsmError("cannot read '%s'" % text)
    return walk(tree.body)


def _in_range(value, low, high, what):
    if not low <= value <= high:
        raise AsmError("%s is %d, it must be %d to %d" % (what, value, low, high))
    return value


def _place(text):
    """uio0 to uio7 are places 0 to 7. ui0 to ui7 and uo0 to uo7 are places 8 to 15."""
    m = re.fullmatch(r"(uio|ui|uo)([0-7])", text)
    if not m:
        raise AsmError("'%s' is not a chip pin, use uio0..uio7, ui3..ui7 or uo3..uo7" % text)
    bank, number = m.group(1), int(m.group(2))
    if bank != "uio" and number < 3:
        raise AsmError("%s belongs to the host port" % text)
    return number if bank == "uio" else 8 + number


class _Assembler:
    def __init__(self, overrides):
        self.overrides = dict(overrides)
        self.used_overrides = set()
        self.prog = Program("program")
        self.names = self.prog.constants
        self.traps = []           # texts, resolved when all labels are known
        self.watchdog = None      # the same for .watchdog
        self.code = []            # (line number, source, t flag, site, operation, arguments)
        self.branches = []        # one entry for each open .if: True = use these lines

    # ---- pass 1: read the lines, collect labels and settings ----
    def read(self, text):
        for number, raw in enumerate(text.splitlines(), 1):
            line = raw.split(";", 1)[0].strip()
            try:
                self._line(number, line)
            except AsmError as e:
                raise AsmError("line %d: %s   (%s)" % (number, e, raw.strip())) from None
        if self.branches:
            raise AsmError("an .if has no .endif")

    def _line(self, number, line):
        word = line.split(None, 1)[0] if line else ""
        if word in (".if", ".else", ".endif"):
            self._branch(word, line[len(word):])
            return
        if not all(self.branches):
            return
        m = re.match(r"([A-Za-z_]\w*)\s*:\s*", line)
        if m:
            label = m.group(1)
            if label in self.prog.labels:
                raise AsmError("label '%s' is used twice" % label)
            self.prog.labels[label] = len(self.code)
            line = line[m.end():]
        if not line:
            return
        if line.startswith("."):
            self._directive(line)
            return
        site = 0
        m = re.search(r"@\s*(\w+)\s*$", line)
        source = line
        if m:
            if m.group(1) not in self.prog.sites:
                raise AsmError("unknown fault label '@%s', add a .site line" % m.group(1))
            site = self.prog.sites[m.group(1)]
            line = line[:m.start()].strip()
        t_flag = 0
        m = re.match(r"t\s+", line)
        if m:
            t_flag = 1
            line = line[m.end():]
        parts = line.split(None, 1)
        self.code.append((number, source, t_flag, site, parts[0].lower(),
                          parts[1].strip() if len(parts) > 1 else ""))

    def _branch(self, word, rest):
        """.if EXPR uses the lines up to .else or .endif only if EXPR is not 0."""
        if word == ".if":
            # Inside a part that is not used, the value does not matter.
            self.branches.append(bool(evaluate(rest, self.names)) if all(self.branches) else False)
        elif not self.branches:
            raise AsmError("%s without .if" % word)
        elif word == ".else":
            self.branches[-1] = not self.branches[-1]
        else:
            self.branches.pop()

    def _directive(self, line):
        parts = line.split(None, 1)
        name = parts[0]
        rest = parts[1].strip() if len(parts) > 1 else ""
        reg = self.prog.registers
        if name == ".program":
            self.prog.name = rest
        elif name == ".def":
            key, _, value = rest.partition(" ")
            if key in self.overrides:
                self.names[key] = self.overrides[key]
                self.used_overrides.add(key)
            else:
                self.names[key] = evaluate(value, self.names)
        elif name == ".site":
            key, _, value = rest.partition(" ")
            self.prog.sites[key] = _in_range(evaluate(value, self.names), 1, 3, "site number")
        elif name == ".pin":
            self._pin(rest)
        elif name == ".period":
            reg[REG["PERIOD"]] = _in_range(evaluate(rest, self.names), 0, 65535, "period")
        elif name == ".width":
            reg[REG["WIDTH"]] = _in_range(evaluate(rest, self.names), 1, 16, "width") & 15
        elif name == ".poly":
            reg[REG["POLY"]] = _in_range(evaluate(rest, self.names), 0, 65535, "poly")
        elif name == ".watchdog":
            self.watchdog = rest
        elif name == ".trap":
            if len(self.traps) == 2:
                raise AsmError("a lane has only two traps")
            self.traps.append(rest)
        else:
            raise AsmError("unknown directive '%s'" % name)

    def _pin(self, rest):
        # .pin NAME p0 uio7 [od] [inv=EXPR or inv]
        words = rest.split()
        if len(words) < 3 or not re.fullmatch(r"p[0-3]", words[1]):
            raise AsmError("write it like this: .pin sda p0 uio7 od")
        name, index = words[0], int(words[1][1])
        if name in RESERVED or name in self.prog.pins:
            raise AsmError("the pin name '%s' is taken" % name)
        if any(p.index == index for p in self.prog.pins.values()):
            raise AsmError("p%d has a name already" % index)
        pin = Pin(index, _place(words[2]))
        for option in words[3:]:
            if option == "od":
                pin.open_drain = True
            elif option == "inv":
                pin.invert = True
            elif option.startswith("inv="):
                pin.invert = bool(evaluate(option[4:], self.names))
            else:
                raise AsmError("unknown pin option '%s'" % option)
        if pin.open_drain and pin.invert:
            raise AsmError("an open drain pin cannot be inverted")
        self.prog.pins[name] = pin

    # ---- pass 2: make the words ----
    def finish(self):
        unknown = set(self.overrides) - self.used_overrides
        if unknown:
            raise AsmError("the program has no .def for: %s" % ", ".join(sorted(unknown)))
        if len(self.code) > MAX_WORDS:
            raise AsmError("%d words, but a lane has only %d" % (len(self.code), MAX_WORDS))
        for number, source, t_flag, site, op, args in self.code:
            try:
                word = self._encode(op, args)
                if site:
                    if word >> 12 > WAIT:
                        raise AsmError("'%s' cannot have a fault label" % op)
                    word |= site << 9
                word |= t_flag << 11
            except AsmError as e:
                raise AsmError("line %d: %s   (%s)" % (number, e, source)) from None
            self.prog.listing.append((len(self.prog.words), word, source))
            self.prog.words.append(word)
        reg = self.prog.registers
        for i, text in enumerate(self.traps):
            reg[REG["TRAP0"] + i] = self._trap(text)
        # Always write every setting, so nothing of an old program stays in the lane.
        for name in ("PERIOD", "TRAP0", "TRAP1", "WDOG", "POLY"):
            reg.setdefault(REG[name], 0)
        reg.setdefault(REG["WIDTH"], 8)
        if self.watchdog:
            reg[REG["WDOG"]] = self._watchdog(self.watchdog)
        settings = [0, 0, 0, 0]
        for pin in self.prog.pins.values():
            settings[pin.index] = pin.setting()
        reg[REG["PINS_A"]] = settings[0] | settings[1] << 8
        reg[REG["PINS_B"]] = settings[2] | settings[3] << 8
        return self.prog

    def _label(self, text):
        if text.isdigit():                                 # a plain address works too
            return _in_range(int(text), 0, MAX_WORDS - 1, "address")
        if text not in self.prog.labels:
            raise AsmError("unknown label '%s'" % text)
        return self.prog.labels[text]

    def _pin_index(self, text):
        if text not in self.prog.pins:
            raise AsmError("unknown pin '%s'" % text)
        return self.prog.pins[text].index

    def _action(self, text):
        # NAME=0, NAME=1, NAME=z (let go), NAME=~ (toggle). A constant may stand for 0 or 1.
        name, eq, value = text.partition("=")
        if not eq:
            raise AsmError("'%s' needs an action like %s=0" % (text, text))
        value = value.strip()
        if value not in ACTIONS:
            value = str(_in_range(evaluate(value, self.names), 0, 1, "pin value"))
        return self._pin_index(name.strip()), ACTIONS[value]

    def _side(self, text, main):
        pin, action = self._action(text)
        if pin == main:
            raise AsmError("the same pin is used twice")
        return 1 << 8 | pin << 6 | action << 4

    def _encode(self, op, args):
        items = [a.strip() for a in args.split(",")] if args else []

        def need(low, high=None):
            if not low <= len(items) <= (high or low):
                raise AsmError("'%s' has the wrong number of arguments" % op)

        full = (op + " " + args).strip()
        if full in SYS_NAMES:
            return SYS << 12 | SYS_NAMES[full]

        if op == "pin":
            need(1, 2)
            pin, action = self._action(items[0])
            side = self._side(items[1], pin) if len(items) == 2 else 0
            return PIN << 12 | side | pin << 2 | action

        if op in ("out", "in"):
            need(2, 3)
            if items[1] not in ("lsb", "msb"):
                raise AsmError("say lsb or msb: which bit goes first")
            msb = items[1] == "msb"
            if op == "out" and items[0] == "none":        # shift, but touch no pin
                if len(items) == 3:
                    raise AsmError("'out none' has no side action")
                return OUT << 12 | msb << 1 | 1
            pin = self._pin_index(items[0])
            side = self._side(items[2], pin) if len(items) == 3 else 0
            return (OUT if op == "out" else IN) << 12 | side | pin << 2 | msb << 1

        if op == "wait":
            need(1)
            pin, action = self._action(items[0])
            if action > 1:
                raise AsmError("a pin can only be 0 or 1")
            return WAIT << 12 | pin << 2 | action

        if op == "jmp":
            need(1, 2)
            if len(items) == 1:
                return JMP << 12 | self._label(items[0])
            return JMP << 12 | self._condition(items[0]) << 6 | self._label(items[1])

        if op in ("djnz", "djz"):                          # subtract 1, jump if not 0 / if 0
            need(2)
            if items[0] not in ("x", "y"):
                raise AsmError("%s counts with x or y" % op)
            return JMP << 12 | (2 if items[0] == "x" else 3) << 7 | (op == "djz") << 6 \
                | self._label(items[1])

        if op == "jb":                                     # jb 8, label   or   jb !8, label
            need(2)
            value = 0 if items[0].startswith("!") else 1
            bit = _in_range(evaluate(items[0].lstrip("!"), self.names), 0, 15, "bit number")
            return JB << 12 | bit << 7 | value << 6 | self._label(items[1])

        if op == "set":
            need(2)
            if items[0] not in ("x", "y"):
                raise AsmError("set works on x and y")
            # A label is a number too: set x, LABEL and mov pc, x jump back to LABEL.
            value = _in_range(evaluate(items[1], {**self.prog.labels, **self.names}), 0, 255, "value")
            return SET << 12 | (items[0] == "y") << 8 | value

        if op in MOV_OPS:
            need(2)
            if items[0] not in MOV_DST or items[1] not in MOV_SRC:
                raise AsmError("%s does not know '%s'" % (op, args))
            return MOV << 12 | MOV_OPS[op] << 6 | MOV_DST[items[0]] << 3 | MOV_SRC[items[1]]

        if full == "pull":
            return PULL << 12
        if full in ("push", "push drop"):
            return PUSH << 12 | (full == "push drop")

        raise AsmError("unknown instruction '%s'" % full)

    def _condition(self, text):
        """Returns 5 bits: the condition number and, in bit 0, 1 for 'not'."""
        invert = text.startswith("!")
        name = text.lstrip("!").replace(" ", "")
        if name in CONDITIONS:
            return CONDITIONS[name] << 1 | invert
        if name.endswith("!=0") or name.endswith("!=y"):
            return self._condition(name.replace("!=", "==")) ^ 1 ^ invert
        pin, eq, value = name.partition("=")
        if pin in self.prog.pins:
            low = eq and value == "0"
            if eq and value not in ("0", "1"):
                raise AsmError("a pin can only be 0 or 1")
            return (12 + self._pin_index(pin)) << 1 | (invert ^ bool(low))
        raise AsmError("unknown condition '%s'" % text)

    def _trap(self, text):
        # fall sda if scl=1 goto start
        m = re.fullmatch(r"(rise|fall)\s+(\w+)(?:\s+if\s+(\w+)=([01]))?\s+goto\s+(\w+)", text)
        if not m:
            raise AsmError("cannot read trap '%s', example: fall sda if scl=1 goto start" % text)
        edge, pin, second, level, label = m.groups()
        value = 1 << 15 | (edge == "rise") << 14 | self._pin_index(pin) << 12 | self._label(label)
        if second:
            value |= 1 << 11 | int(level) << 10 | self._pin_index(second) << 8
        return value


    def _watchdog(self, text):
        # 100 goto dead
        limit, word, label = text.partition(" goto ")
        if not word:
            raise AsmError("cannot read watchdog '%s', example: 100 goto dead" % text)
        value = _in_range(evaluate(limit, self.names), 0, 1023, "watchdog limit")
        return self._label(label.strip()) << 10 | value


# ---- the way back: from a word to text ----
def disassemble(word):
    """The text of one instruction word. Pins are called p0 to p3, addresses are numbers,
    a fault label is @1 to @3. Bits without a meaning are ignored."""
    op, arg = word >> 12, word & 0x7FF
    t = "t " if word >> 11 & 1 else ""
    site = " @%d" % (arg >> 9) if arg >> 9 and op <= WAIT else ""
    action = "01z~"
    main = "p%d" % (arg >> 2 & 3)
    side = ", p%d=%s" % (arg >> 6 & 3, action[arg >> 4 & 3]) if arg >> 8 & 1 else ""
    order = "msb" if arg >> 1 & 1 else "lsb"

    def name(table, number):
        return next(k for k, v in table.items() if v == number)

    if op == SYS and arg & 7 <= 4:
        return t + name(SYS_NAMES, arg & 7) + site
    if op == PIN:
        return "%spin %s=%s%s%s" % (t, main, action[arg & 3], side, site)
    if op == OUT:
        return "%sout %s, %s%s%s" % (t, "none" if arg & 1 else main, order, side, site)
    if op == IN:
        return "%sin %s, %s%s%s" % (t, main, order, side, site)
    if op == WAIT:
        return "%swait %s=%d%s" % (t, main, arg & 1, site)
    if op == JMP:
        number, no, address = arg >> 7 & 15, "!" if arg >> 6 & 1 else "", arg & 63
        if number == 0:
            return "%sjmp %s%d" % (t, no, address)
        if number in (2, 3):
            return "%s%s %s, %d" % (t, "djz" if no else "djnz", "xy"[number - 2], address)
        what = "p%d" % (number - 12) if number >= 12 else name(CONDITIONS, number)
        return "%sjmp %s%s, %d" % (t, no, what, address)
    if op == JB:
        return "%sjb %s%d, %d" % (t, "" if arg >> 6 & 1 else "!", arg >> 7 & 15, arg & 63)
    if op == SET:
        return "%sset %s, %d" % (t, "xy"[arg >> 8 & 1], arg & 255)
    if op == MOV:
        return "%s%s %s, %s" % (t, name(MOV_OPS, arg >> 6 & 7), name(MOV_DST, arg >> 3 & 7),
                                name(MOV_SRC, arg & 7))
    if op == PULL:
        return t + "pull"
    if op == PUSH:
        return t + ("push drop" if arg & 1 else "push")
    return "?? %04X" % word


def assemble(text, **constants):
    """Assemble program text. Keyword arguments replace the .def values."""
    a = _Assembler(constants)
    a.read(text)
    return a.finish()


def assemble_file(path, **constants):
    with open(path, encoding="utf-8") as f:
        return assemble(f.read(), **constants)


def main():
    p = argparse.ArgumentParser(description="Assembler for the Murphy protocol engine")
    p.add_argument("source", help="the program, for example programs/uart_tx.asm")
    p.add_argument("-D", action="append", default=[], metavar="NAME=VALUE",
                   help="replace a .def value")
    p.add_argument("--json", metavar="FILE", help="write words and registers to a JSON file")
    args = p.parse_args()
    try:
        constants = {}
        for item in args.D:
            name, _, value = item.partition("=")
            constants[name] = evaluate(value, {})
        prog = assemble_file(args.source, **constants)
    except AsmError as e:
        sys.exit("%s: %s" % (args.source, e))
    print(prog.text())
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(prog.as_dict(), f, indent=1)


if __name__ == "__main__":
    main()
