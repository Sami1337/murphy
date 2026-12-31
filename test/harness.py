# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Tools that all tests share: the clock, the host port, and a wave recorder."""

import os
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Lock, Timer, ValueChange
from cocotb.utils import get_sim_time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "sw"))

import murphy_host as mh                                   # noqa: E402
import murphy_protocols as mp                              # noqa: E402, F401
from murphy_asm import assemble, assemble_file             # noqa: E402, F401

CLK_NS = 20                                                # 50 MHz
LANES = int(os.environ.get("LANES") or 4)                  # the Makefile reads it from project.v
GATES = os.environ.get("GATES", "no") == "yes"             # simulation of the real gates

# One number decides about all random inputs of a run.
SEED = os.environ.get("TEST_SEED", "1")
if SEED == "random":
    SEED = str(random.SystemRandom().randrange(1 << 32))


def scaled(n):
    """Fewer random rounds for the slow gate simulation. TEST_SCALE makes runs longer."""
    factor = float(os.environ.get("TEST_SCALE", "1"))
    if GATES:
        factor /= 5
    return max(1, round(n * factor))


def rng(name):
    """Random numbers for one test. The seed is printed, so a failure can be repeated."""
    cocotb.log.info("%s uses TEST_SEED=%s", name, SEED)
    return random.Random("%s/%s" % (name, SEED))


def program(name, **constants):
    return assemble_file(os.path.join(ROOT, "programs", name + ".asm"), **constants)


_origin = 0


def now():
    """Time in ns since the test began. It is counted in whole picoseconds and divided
    once, so the time between two clock edges is always exact."""
    return (get_sim_time("step") - _origin) / 1000


class Chip:
    """The chip on the test bench, seen from the host."""

    def __init__(self, dut, rnd):
        self.dut = dut
        self.rnd = rnd
        self.half = 5 * CLK_NS                             # half an SCK period: clk / 10
        # Our own copy of the outside drivers. Two tasks may change different bits in
        # the same moment, and this copy makes sure that no change gets lost.
        self.port = Lock()                                 # only one transfer at a time
        self.ui = 0x1F
        self.drv = 0x00
        self.val = 0xFF

    async def start(self):
        global _origin
        _origin = get_sim_time("step")
        d = self.dut
        d.ena.value = 1
        d.host_cs_n.value = 1
        d.host_sck.value = 0
        d.host_mosi.value = 0
        d.ext_ui.value = 0x1F
        d.ext_drv.value = 0
        d.ext_val.value = 0xFF
        d.ext_soft.value = 0
        d.rst_n.value = 0
        cocotb.start_soon(Clock(d.clk, CLK_NS, unit="ns").start())
        await ClockCycles(d.clk, 5)
        # The outside world is not in step with our clock: start at a random moment.
        await Timer(self.rnd.randrange(1, CLK_NS), unit="ns")
        d.rst_n.value = 1
        await ClockCycles(d.clk, 5)
        await Timer(self.rnd.randrange(1, CLK_NS), unit="ns")
        return self

    async def reset(self):
        """The reset button: at a random moment, and only for a short time."""
        await Timer(self.rnd.randrange(1, CLK_NS), unit="ns")
        self.dut.rst_n.value = 0
        await Timer(self.rnd.randrange(CLK_NS, 3 * CLK_NS), unit="ns")
        self.dut.rst_n.value = 1
        await ClockCycles(self.dut.clk, 5)
        await Timer(self.rnd.randrange(1, CLK_NS), unit="ns")

    # ---- the host port, bit by bit ----
    async def transfer(self, words, bits=None):
        """One SPI transfer in mode 0. "bits" stops it early, in the middle of a word."""
        async with self.port:
            return await self._transfer(words, bits)

    async def _transfer(self, words, bits):
        d, half = self.dut, self.half
        left = 16 * len(words) if bits is None else bits
        back = []
        d.host_cs_n.value = 0
        await Timer(half, unit="ns")
        for word in words:
            got = 0
            for i in range(15, -1, -1):
                if left == 0:
                    break
                left -= 1
                d.host_mosi.value = word >> i & 1
                await Timer(half, unit="ns")
                got = got << 1 | int(d.host_miso.value)
                d.host_sck.value = 1
                await Timer(half, unit="ns")
                d.host_sck.value = 0
            back.append(got)
        await Timer(half, unit="ns")
        d.host_cs_n.value = 1
        await Timer(2 * half, unit="ns")
        return back

    async def frames(self, frames):
        for frame in frames:
            await self.transfer(frame)

    async def write(self, address, *words):
        await self.transfer(mh.write_frame(address, words))

    async def read(self, address, count=1):
        return (await self.transfer(mh.read_frame(address, count)))[1:]

    async def reg(self, lane, number):
        return (await self.read(mh.lane_reg(lane, number)))[0]

    async def load(self, lane, prog):
        await self.frames(mh.program_frames(lane, prog.words, prog.registers))

    async def run(self, mask):
        await self.write(mh.GLOBAL | mh.RUN, mask)

    async def send(self, lane, words):
        await self.write(mh.lane_reg(lane, mh.QUEUE), *words)

    async def receive(self, lane):
        level = await self.reg(lane, mh.STATUS) & 15
        return await self.read(mh.lane_reg(lane, mh.QUEUE), level) if level else []

    async def receive_n(self, lane, count, timeout_ns=10_000_000):
        """Wait until "count" words have come."""
        words, end = [], now() + timeout_ns
        while len(words) < count:
            words += await self.receive(lane)
            assert now() < end, "only %d of %d words came" % (len(words), count)
        return words

    def reader(self, lane):
        """A host that reads the queue all the time, in the background."""
        return Reader(self, lane)

    async def warnings(self, lane):
        return await self.reg(lane, mh.STATUS) & mh.WARNINGS

    async def fault(self, lane, slot, action, site, when=0, mode=mh.ONCE, length=0):
        await self.frames(mh.fault_frames(lane, slot, action, site, when, mode, length))

    # ---- outside drivers ----
    def drive_ui(self, bit, value):
        """Put a value on ui[bit], bit is 3 to 7."""
        mask = 1 << (bit - 3)
        self.ui = (self.ui | mask) if value else (self.ui & ~mask)
        self.dut.ext_ui.value = self.ui

    def drive_uio(self, bit, value):
        """Put 0 or 1 on uio[bit]. None lets the wire go."""
        mask = 1 << bit
        if value is None:
            # Only switch off. If the value changed too, there could be a false pulse.
            self.drv &= ~mask
        else:
            self.val = (self.val | mask) if value else (self.val & ~mask)
            self.drv |= mask
            self.dut.ext_val.value = self.val
        self.dut.ext_drv.value = self.drv

    def uio(self, bit):
        """The level of the wire uio[bit] now."""
        text = str(self.dut.pad.value)[7 - bit]
        assert text in "01", "uio[%d] is %s: two drivers fight" % (bit, text)
        return int(text)


class Reader:
    """Collects the words of one lane while the test does other things."""

    def __init__(self, chip, lane):
        self.chip, self.lane, self.words = chip, lane, []
        self.task = cocotb.start_soon(self._loop())

    async def _loop(self):
        while True:
            self.words += await self.chip.receive(self.lane)

    async def finish(self, settle_ns=30_000):
        """Give the last words time to arrive, then stop."""
        await Timer(settle_ns, unit="ns")
        async with self.chip.port:             # do not stop in the middle of a transfer
            self.task.cancel()
        self.words += await self.chip.receive(self.lane)
        return self.words


class Recorder:
    """Writes down every change of a signal: a list of (time in ns, value)."""

    def __init__(self, signal):
        self.signal = signal
        self.changes = [(now(), self._value())]
        self.task = cocotb.start_soon(self._watch())

    def _value(self):
        text = str(self.signal.value)
        assert set(text) <= {"0", "1"}, "a wire has no clear value (two drivers?): %s" % text
        return int(text, 2)

    async def _watch(self):
        while True:
            await ValueChange(self.signal)
            self.changes.append((now(), self._value()))

    def stop(self):
        self.task.cancel()

    def pin(self, bit):
        """The changes of one bit only."""
        out = []
        for time, value in self.changes:
            v = value >> bit & 1
            if not out or out[-1][1] != v:
                out.append((time, v))
        return out


def level_at(changes, time):
    """The value of a recorded pin at a moment."""
    value = changes[0][1]
    for t, v in changes:
        if t > time:
            break
        value = v
    return value
