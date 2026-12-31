# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Tests for the assembler and the host functions. Run them with: python -m pytest sw"""

import glob
import os

import pytest

import murphy_host as mh
import murphy_protocols as mp
from murphy_asm import AsmError, assemble, assemble_file, disassemble

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = sorted(glob.glob(os.path.join(HERE, "..", "programs", "*.asm")))

# Pins and labels with the names that the disassembler uses.
HEADER = "".join(".pin p%d p%d uio%d\n" % (i, i, i) for i in range(4)) + \
    "".join(".site %d %d\n" % (i, i) for i in (1, 2, 3))


def test_known_words():
    """Words that were worked out by hand from the tables in docs/ISA.md."""
    known = {
        "nop": 0x0000, "t nop": 0x0800, "sync": 0x0001, "sync half": 0x0002,
        "crc on": 0x0003, "crc off": 0x0004, "nop @2": 0x0400,
        "pin p0=1": 0x1001, "pin p1=z, p3=~": 0x11F6, "t pin p2=0 @3": 0x1E08,
        "out p1, msb": 0x2006, "out none, lsb": 0x2001, "t out p0, lsb, p1=1 @1": 0x2B50,
        "in p3, lsb": 0x300C, "wait p2=1": 0x4009,
        "jmp 5": 0x5005, "djnz x, 3": 0x5103, "djnz y, 3": 0x5183, "djz x, 3": 0x5143, "jmp !bit, 1": 0x50C1,
        "jmp isr==y, 2": 0x5302, "jmp p3, 0": 0x5780, "jmp p3=0, 0": 0x57C0,
        "jb 15, 63": 0x67FF, "jb !0, 0": 0x6000,
        "set x, 255": 0x70FF, "set y, 1": 0x7101,
        "mov x, y": 0x8001, "not osr, crc": 0x8057, "add pc, x": 0x80A0, "mov pins, zero": 0x802C,
        "sub period, time": 0x80F6, "swap y, y": 0x81C9,
        "pull": 0x9000, "push": 0xA000, "push drop": 0xA001}
    for text, word in known.items():
        assert assemble(HEADER + text).words == [word], text


def test_every_word_there_and_back():
    """Take every word from 0 to 65535, turn it into text and back. The new word must mean
    the same, and it may differ only in bits that have no meaning."""
    count = 0
    texts = {}
    for word in range(65536):
        text = disassemble(word)
        if text.startswith("??"):
            assert word >> 12 > 10 or (word >> 12 == 0 and word & 7 > 4)
            continue
        op, main, side = word >> 12, word >> 2 & 3, word >> 6 & 3
        if op in (1, 2, 3) and word >> 8 & 1 and (main == side or op == 2 and word & 1):
            continue                                  # the assembler refuses these on purpose
        if op == 5 and word >> 6 & 31 == 1:
            continue                                  # "never jump" has no name
        if text not in texts:
            texts[text] = assemble(HEADER + text).words[0]
        back = texts[text]
        assert disassemble(back) == text
        assert back & ~word == 0, "%04X became %04X (%s)" % (word, back, text)
        count += 1
    assert count > 40000


@pytest.mark.parametrize("path", PROGRAMS, ids=[os.path.basename(p) for p in PROGRAMS])
def test_example_programs(path):
    prog = assemble_file(path)
    assert 0 < len(prog.words) <= 64
    assert prog.sites, "an example without fault labels is a missed chance"
    # The listing must show the same words as the program.
    listed = [line.split()[1] for line in prog.text().splitlines() if line.startswith("  ") and
              line.split()[0].isdigit()]
    assert [int(w, 16) for w in listed] == prog.words


@pytest.mark.parametrize("text, message", [
    ("jmp nowhere", "unknown label 'nowhere'"),
    ("a: nop\na: nop", "used twice"),
    ("flip x", "unknown instruction"),
    ("set x, 256", "must be 0 to 255"),
    ("pin sda=0", "unknown pin 'sda'"),
    ("pin p0=0, p0=1", "used twice"),
    ("pin p0=2", "must be 0 to 1"),
    ("nop @WHAT", "unknown fault label"),
    ("pull @1", "cannot have a fault label"),
    ("jmp never, 0", "unknown condition"),
    ("in p0", "wrong number of arguments"),
    ("in p0, left", "lsb or msb"),
    (".pin x p0 uio1", "is taken"),
    (".pin a p0 ui1", "belongs to the host port"),
    (".if 1\nnop", "no .endif"),
    (".else", "without .if"),
    (".trap fall p0 if p1=1 goto x\nnop", "unknown label"),
    (".def A 1/0", "division by zero"),
    (".width 17", "must be 1 to 16"),
    ("nop\n" * 65, "65 words"),
])
def test_mistakes_get_a_clear_message(text, message):
    header = "" if text.startswith(".pin") else HEADER
    with pytest.raises(AsmError) as e:
        assemble(header + text)
    assert message in str(e.value)


def test_message_shows_the_line():
    with pytest.raises(AsmError) as e:
        assemble("nop\nnop\n  set x, 999   ; too big")
    assert "line 3" in str(e.value) and "set x, 999" in str(e.value)


def test_constants():
    text = ".def A 3\n.def B A*2+1\nset x, B"
    assert assemble(text).words == [0x7007]
    assert assemble(text, A=10).words == [0x7015]
    with pytest.raises(AsmError, match="no .def for: C"):
        assemble(text, C=1)


def test_conditional_lines():
    text = ".def BIG 0\n.if BIG\nset x, 1\n.else\nset x, 2\n.endif"
    assert assemble(text).words == [0x7002]
    assert assemble(text, BIG=1).words == [0x7001]


def test_fault_length():
    for clocks in (1, 100, 16383, 16384, 262144, 5_000_000, 67_104_768):
        code = mh.fault_len(clocks)
        real = mh.len_to_clocks(code)
        assert clocks <= real <= clocks * 1.001 + 1
    with pytest.raises(ValueError):
        mh.fault_len(67_104_769)


def test_random_generator_visits_everything():
    value, seen = 1, set()
    while value not in seen:
        seen.add(value)
        value = mh.next_random(value)
    assert len(seen) == 65535 and 0 not in seen


def test_can_words():
    """11-bit identifier 0x123, one byte 0x55, checked by hand."""
    # start 0, id 00100100011, RTR 0, IDE 0, r0 0 | length 0001, data 01010101
    assert mp.can_words(0x123, [0x55]) == [0b0001001000110001, 0b0001010101011000, 0]


class FakeChip:
    """Collects the frames that the class Murphy sends."""

    def __init__(self, answers=()):
        self.frames, self.answers = [], list(answers)

    def transfer(self, words):
        self.frames.append(list(words))
        return self.answers.pop(0) if self.answers else [0] * len(words)


def test_host_class():
    fake = FakeChip([[0, 0x0102], [0, 7, 8]])
    chip = mh.Murphy(fake.transfer)
    assert chip.receive(2) == [7, 8]                  # STATUS says: 2 words are waiting
    chip.run(0b0101)
    chip.fault(1, 0, mh.DROP, site=2, when=3)
    assert fake.frames == [[0x0101, 0], [0x0100, 0, 0], [0x8201, 5], [0x808B, 3, 0], [0x808A, 0x9200]]
