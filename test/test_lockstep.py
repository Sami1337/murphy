# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Lockstep test: random programs run on the Verilog and on the Python model at the same
time. After every clock all registers of all lanes must be the same.

The programs are nonsense, and this is the point: they do things that no person would
think of testing.

The SPI port would be too slow to keep four lanes busy. So this test puts its writes on
the bus behind the port, up to one in every clock. The port has its own tests."""

import cocotb
from cocotb.triggers import FallingEdge

from harness import GATES, Chip, mh, rng, scaled

import murphy_model

# The fields of peek_state in tb.v, from bit 0 up: (name, bits).
FIELDS = [("pc", 6), ("x", 16), ("y", 16), ("osr", 16), ("isr", 16), ("crc", 16),
          ("val", 4), ("drv", 4), ("glitch", 4), ("bit", 1), ("tick", 1), ("trap", 1),
          ("mark", 1), ("late", 1), ("illegal", 1), ("lost", 1), ("over", 1), ("hang", 1),
          ("to_program", 4), ("to_host", 4), ("time", 16), ("period", 16), ("hits", 16),
          ("log", 16), ("random", 16), ("drives", 16), ("low", 16)]


def pack(lane, run):
    """The model's state in the same order as peek_state."""
    drives, low = lane.drives()
    w = lane.warnings
    values = [lane.pc if run else 0, lane.x, lane.y, lane.osr, lane.isr, lane.crc,
              sum(v << i for i, v in enumerate(lane.val)),
              sum(v << i for i, v in enumerate(lane.drv)),
              lane.glitch_mask(), int(lane.bit), int(lane.tick_waits), int(lane.jump_to is not None),
              int(lane.mark), int(bool(w & mh.LATE)), int(bool(w & mh.ILLEGAL)),
              int(bool(w & mh.LOST)), int(bool(w & mh.OVER)), int(bool(w & mh.HANG)),
              len(lane.to_program), len(lane.to_host), lane.time_left(), lane.period,
              lane.hits, lane.log, lane.random, drives, low]
    out, at = 0, 0
    for (_, bits), v in zip(FIELDS, values):
        out |= v << at
        at += bits
    return out


def explain(real, model):
    lines, at = [], 0
    for name, bits in FIELDS:
        a, b = real >> at & (1 << bits) - 1, model >> at & (1 << bits) - 1
        at += bits
        if a != b:
            lines.append("%s: chip %X, model %X" % (name, a, b))
    return ", ".join(lines)


# ---- random programs ----
def random_word(rnd):
    """One random instruction. Useful ones come more often than strange ones."""
    kind = rnd.choices(["sys", "pin", "out", "in", "wait", "jmp", "jb", "set", "mov",
                        "pull", "push", "any"],
                       [90, 140, 140, 120, 70, 130, 50, 80, 140, 15, 50, 4])[0]
    if kind == "any":
        return rnd.randrange(65536)
    t = (rnd.random() < 0.2) << 11
    site = rnd.choice([0, 1, 1, 2, 2, 3]) << 9
    bits = rnd.randrange(512)
    if kind == "sys":
        return t | site | rnd.choice([0, 0, 1, 1, 2, 2, 3, 3, 4])
    if kind in ("pin", "out", "in", "wait"):
        return {"pin": 1, "out": 2, "in": 3, "wait": 4}[kind] << 12 | t | site | bits
    if kind == "jmp":
        return 5 << 12 | t | rnd.randrange(2048)
    if kind == "jb":
        return 6 << 12 | t | rnd.randrange(2048)
    if kind == "set":
        value = rnd.choice([rnd.randrange(256), rnd.randrange(4)])
        return 7 << 12 | t | rnd.randrange(2) << 8 | value
    if kind == "mov":
        target = rnd.choice([0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 5, 6, 7])
        source = rnd.choice([0, 1, 2, 3, 4, 4, 5, 6, 7])
        return 8 << 12 | t | rnd.randrange(8) << 6 | target << 3 | source
    if kind == "pull":
        return 9 << 12 | t
    return 10 << 12 | t | (rnd.random() < 0.8)


def random_setting(rnd, number):
    """A random value for one lane register: fast ticks, many traps, many faults."""
    def pin():
        # Mostly uio pins, so that lanes meet on the same wires.
        place = rnd.choice([rnd.randrange(8), rnd.randrange(8), rnd.randrange(16)])
        return place | rnd.randrange(4) << 4

    if number == mh.PERIOD:
        return rnd.choice([0, 1, 1, 2, 2, 3, 3, 4, 5, 7, 10, 16, 31])
    if number in (mh.PINS_A, mh.PINS_B):
        return pin() | pin() << 8
    if number in (mh.TRAP0, mh.TRAP1):
        return (rnd.random() < 0.6) << 15 | rnd.randrange(1 << 15)
    if number == mh.WDOG:
        return rnd.randrange(64) << 10 | rnd.choice([0, 1, 1, 1, 2])
    if number in (mh.F0_CTL, mh.F1_CTL):
        return (rnd.random() < 0.95) << 15 | rnd.randrange(16) << 10 | rnd.choice([1, 1, 2, 2, 3, 0]) << 8
    if number in (mh.F0_WHEN, mh.F1_WHEN):
        return rnd.choice([0, 0, 1, 2, rnd.randrange(12), rnd.randrange(20000, 65536)])
    if number in (mh.F0_LEN, mh.F1_LEN):
        return rnd.choices([rnd.randrange(1, 10), rnd.randrange(6) << 8 | rnd.randrange(1, 12),
                            1 << 14 | rnd.randrange(1, 4), 0, rnd.randrange(256)], [50, 30, 10, 5, 5])[0]
    if number == mh.STATUS:
        return rnd.choice([mh.WARNINGS, mh.WARNINGS, rnd.randrange(65536)])
    return rnd.randrange(65536)


SETTINGS = [mh.PERIOD, mh.PINS_A, mh.PINS_B, mh.WIDTH, mh.TRAP0, mh.TRAP1, mh.WDOG, mh.POLY,
            mh.F0_WHEN, mh.F0_LEN, mh.F0_CTL, mh.F1_WHEN, mh.F1_LEN, mh.F1_CTL, mh.HITS, mh.SEED]


def everything():
    """All the things that the random programs must reach."""
    want = ["op %d" % i for i in range(11)] + ["sys %d" % i for i in range(5)]
    want += ["condition %d %s" % (i, t) for i in range(16) for t in (True, False) if i or t]
    want += ["mov: %s %d" % (k, i) for k in ("calculation", "target", "source") for i in range(8)]
    want += ["fault: action %d on op %d" % (a, o) for a in range(4) for o in range(5)]
    want += ["fault: slot %d mode %d" % (s, m) for s in range(2) for m in range(4)]
    want += ["two faults: %d and %d" % (a, b) for a in range(4) for b in range(4)]
    want += ["trap 0", "trap 1", "trap while frozen", "watchdog", "late", "illegal word"]
    return want


async def shake_pins(chip, rnd):
    """The outside world pulls on random pins at random moments. It pulls through
    resistors, because random programs drive random pins and would make short circuits."""
    chip.dut.ext_soft.value = 1
    while True:
        for _ in range(rnd.choice([1, 1, 2, 5, 20])):
            await FallingEdge(chip.dut.clk)
        for _ in range(rnd.choice([1, 1, 2])):
            bit = rnd.randrange(13)
            if bit < 8:
                chip.drive_uio(bit, rnd.choice([None, 0, 1]))
            else:
                chip.drive_ui(bit - 8 + 3, rnd.randrange(2))


class Lockstep:
    """Runs a model of every lane next to the chip and compares them in every clock."""

    def __init__(self, dut, rnd, lanes):
        self.dut, self.rnd, self.lanes = dut, rnd, lanes
        self.port = dut.user_project.host
        self.models = [murphy_model.Lane() for _ in range(lanes)]
        self.clocks = 0
        self.run_mask = 0
        self.jobs = [[] for _ in range(lanes)]       # bus writes that wait for each lane
        self.last_move = [0] * lanes                 # when the lane last did an instruction
        self.started = [0] * lanes

    def new_program(self, lane):
        """Everything that is needed to stop a lane, fill it again and start it."""
        rnd = self.rnd
        jobs = [("stop", 0)]
        jobs += [(64 + i, random_word(rnd)) for i in range(64)]
        settings = {number: random_setting(rnd, number) for number in SETTINGS}
        if rnd.random() < 0.4:
            # Both slots listen to the same label and hit often: two faults at one event.
            site = rnd.randint(1, 3) << 8
            for ctl, when in ((mh.F0_CTL, mh.F0_WHEN), (mh.F1_CTL, mh.F1_WHEN)):
                settings[ctl] = 1 << 15 | rnd.randrange(4) << 12 | rnd.randint(1, 3) << 10 | site
                settings[when] = rnd.choice([0, 0, 1, 40000])
        jobs += list(settings.items())
        jobs += [(mh.STATUS, mh.WARNINGS | rnd.choice([0, mh.FLUSH_RX, mh.FLUSH_RX | mh.FLUSH_TX]))]
        jobs += [(mh.QUEUE, rnd.randrange(65536)) for _ in range(rnd.randrange(10))]
        self.jobs[lane] = jobs + [("start", 0)]

    def bus(self):
        """What happens on the bus in this clock: (lane, number, value), ("take", lane),
        ("run", mask) or None."""
        rnd = self.rnd
        busy = [i for i in range(self.lanes) if self.jobs[i]]
        if busy and rnd.random() < 0.9:
            lane = rnd.choice(busy)
            what, value = self.jobs[lane].pop(0)
            if what == "stop":
                return ("run", self.run_mask & ~(1 << lane))
            if what == "start":
                self.started[lane] = self.last_move[lane] = self.clocks
                return ("run", self.run_mask | 1 << lane)
            return (lane, what, value)
        lane, what = rnd.randrange(self.lanes), rnd.random()
        if self.jobs[lane]:
            return None
        if what < 0.06:
            return (lane, mh.QUEUE, rnd.randrange(65536))
        if what < 0.12:
            return ("take", lane)
        if what < 0.16:
            number = rnd.choice(SETTINGS + [mh.STATUS, mh.F0_CTL, mh.F1_CTL])
            return (lane, number, random_setting(rnd, number))
        if what < 0.165:
            return (lane, 64 + rnd.randrange(64), random_word(rnd))
        return None

    async def step(self):
        """One clock: compare, choose what the host does, and let the models follow."""
        await FallingEdge(self.dut.clk)
        seen, state = int(self.dut.peek_in.value), int(self.dut.peek_state.value)
        action = self.bus()
        writes = [[] for _ in range(self.lanes)]
        taken = -1
        if action is not None:
            # These registers of the port keep a value for one clock only.
            if action[0] == "run":
                self.run_mask = action[1]
                address, value = mh.GLOBAL | mh.RUN, action[1]
            elif action[0] == "take":
                address, value, taken = mh.lane_reg(action[1], mh.QUEUE), 0, action[1]
            else:
                lane, number, value = action
                address = mh.lane_reg(lane, number)
                writes[lane] = [(number, value)]
            self.port.addr.value = address
            self.port.wdata.value = value
            if taken >= 0:
                self.port.taken.value = 1
            else:
                self.port.we.value = 1
        for i, lane in enumerate(self.models):
            word = seen >> 32 * i & 0xFFFFFFFF
            run = word >> 31
            real, expected = state >> 256 * i & (1 << 256) - 1, pack(lane, run)
            if real != expected:
                raise AssertionError("lane %d, clock %d, pc %d, word %04X: %s" % (
                    i, self.clocks, lane.pc, lane.mem[lane.pc], explain(real, expected)))
            lane.clock(run, word & 0xFFFF, writes[i], taken == i)
            if lane.new or not run:
                self.last_move[i] = self.clocks
            # A lane that is stuck or old gets a new program.
            if not self.jobs[i] and (not run or self.clocks - self.last_move[i] > 120
                                     or self.clocks - self.started[i] > 600):
                if self.clocks - self.started[i] > 5:
                    self.new_program(i)
        self.clocks += 1

    def coverage(self):
        seen = {}
        for model in self.models:
            for what, count in model.seen.items():
                seen[what] = seen.get(what, 0) + count
        return seen


@cocotb.test(skip=GATES)
async def lockstep_random_programs(dut):
    """All lanes run random programs with random faults, while the host disturbs them."""
    rnd = rng("lockstep_random_programs")
    chip = await Chip(dut, rnd).start()
    lanes = (await chip.read(mh.GLOBAL | mh.ID))[0] >> 4 & 15
    await chip.write(mh.GLOBAL | mh.LOOP, rnd.choice([0x00, 0x0F]))
    both = Lockstep(dut, rnd, lanes)
    shaker = cocotb.start_soon(shake_pins(chip, rnd))
    clocks = scaled(60) * 1000
    for i in range(lanes):
        both.new_program(i)
    for _ in range(clocks):
        await both.step()
    shaker.cancel()
    seen, want = both.coverage(), everything()
    missing = [w for w in want if w not in seen]
    done = sum(seen.get("op %d" % i, 0) for i in range(11))
    dut._log.info("compared %d clocks on %d lanes: %d instructions, %d faults", both.clocks, lanes,
                  done, sum(n for w, n in seen.items() if w.startswith("fault: slot")))
    dut._log.info("reached %d of %d cases, missing: %s", len(want) - len(missing), len(want),
                  missing or "none")
    rare = sorted((seen.get(w, 0), w) for w in want)[:5]
    dut._log.info("rarest: %s", ", ".join("%s (%d)" % (w, n) for n, w in rare))
    assert done > clocks / 2
    # A short run may miss a rare case. A long run (TEST_SCALE=5 or more) must reach all.
    assert len(missing) <= (0 if clocks >= 300_000 else 6), "not reached: %s" % missing


# ======== The same idea, but only through the pins. This also works on the real gates. ========
class PinModel(murphy_model.Chip):
    """The model of the chip together with the wires of the test bench: the chip drives
    strongly, the outside pulls through resistors, and a free wire is high."""

    def clock(self, ui, drv, val):
        outside = drv & val | ~drv & 255
        super().clock(ui, self.uio_oe & self.uio_out | ~self.uio_oe & outside & 255)

    def outputs(self):
        return self.uo_out() << 16 | self.uio_oe << 8 | self.uio_out


class PinHost:
    """A host that lives in step with the clock: it changes its SPI pins once per clock
    and never needs to wait. It plays a list of transfers, one after the other. It is often
    faster than the rules allow. That is fine here: the model must do the same as the chip,
    also when the host is too fast to read a good answer."""

    def __init__(self, rnd):
        self.rnd = rnd
        self.steps = []                              # (cs, sck, mosi) for the next clocks

    def add(self, words, bits=None):
        half, steps = self.rnd.choice([1, 1, 2, 5]), self.steps
        steps += [(0, 0, 0)] * half
        for i in range(16 * len(words) if bits is None else bits):
            bit = words[i // 16] >> 15 - i % 16 & 1
            steps += [(0, 0, bit)] * half + [(0, 1, bit)] * half
        steps += [(0, 0, 0)] * half + [(1, 0, 0)] * 2 * half

    def pins(self):
        return self.steps.pop(0) if self.steps else (1, 0, 0)


@cocotb.test()
async def lockstep_through_the_pins(dut):
    """Random programs, loaded through the host port, on the chip and on a model of the
    whole chip. In every clock all 24 output signals must be the same."""
    rnd = rng("lockstep_through_the_pins")
    chip = await Chip(dut, rnd).start()
    ident = (await chip.read(mh.GLOBAL | mh.ID))[0]
    lanes = ident >> 4 & 15
    model = PinModel(lanes, ident & 15)
    host = PinHost(rnd)

    # Start again from a reset that ends in step with the clock.
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    dut.ext_soft.value = 1
    for _ in range(4):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    for _ in range(2):                               # the reset itself takes two clocks
        await FallingEdge(dut.clk)

    waiting = [[] for _ in range(lanes)]             # what still has to be loaded
    loads = [0] * lanes
    ui_high, drv, val, run_mask = 31, 0, 255, 0
    clocks = max(40, scaled(40)) * 1000
    changes = 0
    before = None
    for clock in range(clocks):
        if not host.steps:                           # the host has nothing to do: a new job
            lane = rnd.randrange(lanes)
            if loads[lane] == 0 or rnd.random() < 0.15:
                loads[lane] += 1
                run_mask &= ~(1 << lane)
                host.add(mh.write_frame(mh.GLOBAL | mh.RUN, [run_mask]))
                size = rnd.choice([8, 16, 24])       # a short program that jumps in a circle
                words = [random_word(rnd) for _ in range(size)]
                words = [w & ~63 | rnd.randrange(size) if w >> 12 in (5, 6) else w for w in words]
                for i in rnd.sample(range(size), 3):  # and that moves its pins often
                    words[i] = 0x1003 | rnd.randrange(4) << 2 | rnd.randrange(4) << 9
                host.add(mh.write_frame(mh.lane_reg(lane, mh.PROGRAM), words + [0x5000]))
                values = [random_setting(rnd, n) for n in range(2, 8)]
                values = [v & ~63 | rnd.randrange(size) if n >= mh.TRAP0 else v
                          for n, v in zip(range(2, 8), values)]
                host.add(mh.write_frame(mh.lane_reg(lane, mh.PERIOD), values))
                for ctl in (mh.F0_CTL, mh.F1_CTL):
                    host.add(mh.write_frame(mh.lane_reg(lane, ctl + 1),
                                            [random_setting(rnd, ctl + 1), random_setting(rnd, ctl + 2)]))
                    host.add(mh.write_frame(mh.lane_reg(lane, ctl), [random_setting(rnd, ctl)]))
                host.add(mh.write_frame(mh.lane_reg(lane, mh.QUEUE), [rnd.randrange(65536)] * 3))
                run_mask |= 1 << lane
                host.add(mh.write_frame(mh.GLOBAL | mh.RUN, [run_mask]))
            elif rnd.random() < 0.05:                # stop a lane, so its memory can be read
                run_mask &= ~(1 << lane)
                host.add(mh.write_frame(mh.GLOBAL | mh.RUN, [run_mask]))
            elif rnd.random() < 0.4:
                place = rnd.choice([mh.QUEUE, mh.QUEUE, mh.STATUS, mh.PROGRAM | rnd.randrange(64),
                                    rnd.randrange(128)])
                host.add(mh.read_frame(mh.lane_reg(lane, place), rnd.randint(1, 4)))
            elif rnd.random() < 0.5:
                number = rnd.choice([mh.QUEUE, mh.STATUS, mh.F0_CTL, mh.F1_CTL])
                host.add(mh.write_frame(mh.lane_reg(lane, number), [random_setting(rnd, number)]))
            elif rnd.random() < 0.2:
                host.add(mh.write_frame(mh.GLOBAL | mh.LOOP, [rnd.randrange(256)]))
            else:                                    # a transfer that is cut off
                host.add([rnd.randrange(65536), rnd.randrange(65536)], bits=rnd.randint(1, 31))
        if rnd.random() < 0.15:                      # the outside world pulls on a pin
            bit, what = rnd.randrange(13), rnd.randrange(3)
            if bit >= 8:
                ui_high = ui_high ^ 1 << bit - 8
            else:
                drv = drv & ~(1 << bit) if what == 2 else drv | 1 << bit
                val = val & ~(1 << bit) if what == 0 else val | 1 << bit
        cs, sck, mosi = host.pins()
        dut.host_cs_n.value, dut.host_sck.value, dut.host_mosi.value = cs, sck, mosi
        dut.ext_ui.value, dut.ext_drv.value, dut.ext_val.value = ui_high, drv, val

        await FallingEdge(dut.clk)
        # Between two falling edges there was one rising edge with exactly these inputs.
        model.clock(ui_high << 3 | mosi << 2 | sck << 1 | cs, drv, val)
        real = int(dut.uo_out.value) << 16 | int(dut.uio_oe.value) << 8 | int(dut.uio_out.value)
        expected = model.outputs()
        changes += expected != before
        before = expected
        assert real == expected, "clock %d: uo, uio_oe, uio_out: chip %06X, model %06X" % (
            clock, real, expected)
    dut._log.info("compared %d clocks, the outputs changed %d times, %d programs, %d faults",
                  clocks, changes, sum(loads), sum(n for lane in model.lanes for w, n in lane.seen.items()
                                    if w.startswith("fault: slot")))
    assert changes > clocks / 200
