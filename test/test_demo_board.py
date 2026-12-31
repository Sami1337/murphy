# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""The self-test for the demo board, run on the simulated chip.

sw/demo_board.py is written for the real board, where a function call simply waits. Here
the same file talks to the simulation: bridge() and resume() connect the two worlds.
"""

import cocotb
from cocotb.task import bridge, resume

from harness import Chip, mh, program, rng                 # this line also finds the folder sw

import demo_board


@cocotb.test()
async def demo_board_selftest(dut):
    chip = await Chip(dut, rng("demo_board_selftest")).start()

    # Are the programs inside demo_board.py still the ones from programs/?
    for name, words, registers in (
            ("i2c_controller", demo_board.CONTROLLER_WORDS, demo_board.CONTROLLER_REGS),
            ("i2c_target", demo_board.TARGET_WORDS, demo_board.TARGET_REGS)):
        prog = program(name)
        assert (list(prog.words), dict(prog.registers)) == (words, registers), name

    lines = []
    murphy = mh.Murphy(resume(chip.transfer))
    problems = await bridge(demo_board.selftest)(murphy, lines.append)
    for line in lines:
        dut._log.info(line)
    assert problems == 0
    lanes = (await chip.read(mh.GLOBAL | mh.ID))[0] >> 4 & 15
    assert len(lines) == 10 + lanes, "not every step ran"
