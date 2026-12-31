#!/usr/bin/env python3
# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""murphy_sim: run a program on your computer and see its waves as text.

It needs only Python, no Verilog tools. It uses the same model that the tests compare
with the Verilog in every clock. All wires have pull-up resistors, and nobody else is on
the bus, so it is best for programs that send.

    python sw/murphy_sim.py programs/uart_tx.asm -D PERIOD=8 --send 0x55
    python sw/murphy_sim.py programs/uart_tx.asm -D PERIOD=8 --send 0x55 --fault flip DATA 3
    python sw/murphy_sim.py programs/spi_controller.asm -D PERIOD=8 --send 0x1A5 --fault drop CLK 2
"""

import argparse
import sys

import murphy_host as mh
from murphy_asm import AsmError, assemble_file, evaluate
from murphy_model import Chip

ACTIONS = {"flip": mh.FLIP, "drop": mh.DROP, "stretch": mh.STRETCH, "glitch": mh.GLITCH}
MODES = {"once": mh.ONCE, "every": mh.EVERY, "random": mh.RANDOM, "from": mh.FROM}
LOW, HIGH, EDGE = "\u2581", "\u2594", "\u2502"


def simulate(prog, words, clocks, faults=(), seed=1):
    """Run a program in lane 0. Returns ({pin name: levels, one per clock}, marks, answers)."""
    chip = Chip()
    lane = chip.lanes[0]
    lane.mem[:len(prog.words)] = prog.words
    for number, value in prog.registers.items():
        lane._write(number, value)
    lane._write(mh.SEED, seed)
    for slot, (action, site, when, mode, length) in enumerate(faults):
        base = mh.F0_CTL + 3 * slot
        lane._write(base + 1, when)
        lane._write(base + 2, length)
        lane._write(base, mh.fault_ctl(action, site, mode))
    words, answers = list(words), []
    waves = {name: [] for name in prog.pins}
    marks = []
    chip.run = 1
    for _ in range(clocks):
        while words and len(lane.to_program) < 8:
            lane.to_program.append(words.pop(0))
        answers += lane.to_host
        lane.to_host = []
        wires = chip.uio_oe & chip.uio_out | ~chip.uio_oe & 0xFF
        for name, pin in prog.pins.items():
            if pin.place < 8:
                level = wires >> pin.place & 1
            else:
                level = chip.uo_top >> pin.place - 11 & 1
            waves[name].append(level)
        marks.append(chip.uo_out() >> 1 & 1)
        chip.clock(0b11111001, wires)
    return waves, marks, answers


def draw(levels, step):
    """One character for every "step" clocks."""
    out = []
    for i in range(0, len(levels), step):
        part = levels[i:i + step]
        out.append(EDGE if min(part) != max(part) else HIGH if part[0] else LOW)
    return "".join(out)


def main():
    p = argparse.ArgumentParser(description="Run a Murphy program and show its waves",
                                epilog="example: %(prog)s programs/uart_tx.asm -D PERIOD=8 "
                                       "--send 0x55 --fault flip DATA 3")
    p.add_argument("source")
    p.add_argument("-D", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--send", nargs="*", default=[], metavar="WORD", help="words for the queue")
    p.add_argument("--fault", nargs="+", action="append", default=[],
                   metavar=("ACTION", "SITE"),
                   help="ACTION SITE WHEN [MODE] [LENGTH], for example: flip DATA 3, or: "
                        "stretch CLK 0 once 50. Can be used twice.")
    p.add_argument("--seed", type=int, default=1, help="for the mode random")
    p.add_argument("--clocks", type=int, help="how long to run (the picture ends when nothing moves)")
    p.add_argument("--step", type=int, help="clocks for each character")
    args = p.parse_args()
    try:
        constants = {k: evaluate(v, {}) for k, v in (d.split("=", 1) for d in args.D)}
        prog = assemble_file(args.source, **constants)
        faults = []
        for f in args.fault[:2]:
            if len(f) < 3 or f[0] not in ACTIONS or f[1] not in prog.sites:
                raise AsmError("write a fault like this: --fault flip %s 3" % next(iter(prog.sites), "DATA"))
            mode = MODES[f[3]] if len(f) > 3 else mh.ONCE
            when = mh.chance(float(f[2])) if mode == mh.RANDOM else int(f[2])
            faults.append((ACTIONS[f[0]], prog.sites[f[1]], when, mode, int(f[4]) if len(f) > 4 else 1))
    except (AsmError, KeyError, ValueError) as e:
        sys.exit("murphy_sim: %s" % e)
    words = [evaluate(w, {}) for w in args.send]
    period = max(2, prog.registers[mh.PERIOD])
    step = args.step or max(1, period // 4)
    clocks = args.clocks or step * 400
    width = max(len(n) for n in list(prog.pins) + ["MARK"]) + 2

    def busy(waves):
        """The clock after which nothing changes any more, plus a small rest."""
        last = max([i for w in waves.values() for i in range(1, len(w)) if w[i] != w[i - 1]] or [0])
        return min(clocks, last + 6 * step)

    good, _, answers = simulate(prog, words, clocks)
    bad, marks, wrong = simulate(prog, words, clocks, faults, args.seed) if faults else ({}, [], [])
    end = max(busy(good), busy(bad) if bad else 0)
    print("%s, %d clocks for each character" % (prog.name, step))
    for name, levels in good.items():
        print(name.ljust(width) + draw(levels[:end], step))
    print("to the host: " + (" ".join("0x%X" % a for a in answers) or "nothing"))
    if faults:
        print("\nwith %s" % " and ".join(" ".join(f) for f in args.fault[:2]))
        for name, levels in bad.items():
            print(name.ljust(width) + draw(levels[:end], step))
        print("MARK".ljust(width) + "".join("^" if any(marks[i:i + step]) else " "
                                            for i in range(0, end, step)).rstrip())
        print("to the host: " + (" ".join("0x%X" % a for a in wrong) or "nothing"))


if __name__ == "__main__":
    main()
