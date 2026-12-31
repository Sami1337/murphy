# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""murphy_host: how a host talks to the chip.

The first half builds frames. A frame is the list of 16-bit words of one SPI
transfer (CS low, words, CS high). These functions know all register numbers, but
nothing about wires, so the simulation and a real board use the same code.

The second half is the class Murphy. Give it a function that sends one frame and
returns the words that came back.

This file uses only simple Python, so it also runs under MicroPython.
"""

WRITE = 0x8000
GLOBAL = 0x200
PROGRAM = 0x40

ID, RUN, LOOP = 0, 1, 2                          # global registers

# Registers of a lane.
QUEUE, STATUS, PERIOD, PINS_A, PINS_B, WIDTH, TRAP0, TRAP1, WDOG, POLY = range(10)
F0_CTL, F0_WHEN, F0_LEN, F1_CTL, F1_WHEN, F1_LEN, HITS, LOG, PC, SEED = range(10, 20)
X, Y, OSR, ISR, CRC = range(20, 25)

# STATUS bits
RUNNING, LATE, ILLEGAL, LOST, OVER, HANG, FROZEN = 0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000, 0x8000
WARNINGS = LATE | ILLEGAL | LOST | OVER | HANG
FLUSH_RX, FLUSH_TX = 0x01, 0x10

# Faults: what to do, and at which events.
FLIP, DROP, STRETCH, GLITCH = 0, 1, 2, 3
ONCE, EVERY, RANDOM, FROM = 0, 1, 2, 3


def lane_reg(lane, number):
    return lane << 7 | number


def fault_ctl(action, site, mode=ONCE):
    """The CTL word of a fault order. Bit 15 arms it."""
    return 0x8000 | action << 12 | mode << 10 | site << 8


def fault_len(clocks):
    """Pack a length for STRETCH. Returns the code whose length is closest, never shorter.

    0 means: freeze until the host writes a CTL register.
    """
    for scale in range(4):
        unit = 16 ** scale
        count = -(-clocks // unit)               # division that rounds up
        if count < 0x4000:
            return scale << 14 | count
    raise ValueError("the longest freeze is 67104768 clocks")


def len_to_clocks(code):
    return (code & 0x3FFF) * 16 ** (code >> 14)


def glitch_len(width, delay=0):
    """LEN for GLITCH: a false pulse of "width" clocks, "delay" clocks after the bit begins."""
    if not (1 <= width <= 255 and 0 <= delay <= 255):
        raise ValueError("a glitch has 1 to 255 clocks and a delay of 0 to 255 clocks")
    return delay << 8 | width


def chance(p):
    """WHEN for mode RANDOM. p = 0.01 means: about one event in a hundred goes wrong."""
    return max(0, min(65535, round(p * 65536)))


def next_random(value):
    """The random generator of the chip. The same seed always gives the same numbers."""
    value ^= value << 7 & 0xFFFF
    value ^= value >> 9
    value ^= value << 8 & 0xFFFF
    return value


def random_hits(seed, when, events):
    """The event numbers that a random order in slot 0 will hit. Use it to know in advance
    what goes wrong. (It holds when slot 0 is the only random slot of the lane.)"""
    value, hits = seed or 1, []
    for event in range(events):
        if value < when:
            hits.append(event)
        value = next_random(value)
    return hits


# ---- frames ----
def write_frame(address, words):
    return [WRITE | address] + list(words)


def read_frame(address, count=1):
    return [address] + [0] * count


def program_frames(lane, words, registers):
    """Frames that put a program and its settings into a lane. Stop the lane first."""
    frames = [write_frame(lane_reg(lane, PROGRAM), words)]
    for number in sorted(registers):
        frames.append(write_frame(lane_reg(lane, number), [registers[number]]))
    # Clear old warnings and empty both queues.
    frames.append(write_frame(lane_reg(lane, STATUS), [WARNINGS | FLUSH_RX | FLUSH_TX]))
    return frames


def fault_frames(lane, slot, action, site, when=0, mode=ONCE, length=0):
    """Frames for one fault order. CTL goes last, because writing it arms the slot."""
    base = F0_CTL if slot == 0 else F1_CTL
    return [write_frame(lane_reg(lane, base + 1), [when, length]),
            write_frame(lane_reg(lane, base), [fault_ctl(action, site, mode)])]


def disarm_frames(lane, slot):
    return [write_frame(lane_reg(lane, F0_CTL if slot == 0 else F1_CTL), [0])]


class Murphy:
    """The same things as simple calls. transfer(words) sends one frame."""

    def __init__(self, transfer):
        self.transfer = transfer

    def write(self, address, *words):
        self.transfer(write_frame(address, words))

    def read(self, address, count=1):
        return self.transfer(read_frame(address, count))[1:]

    def load(self, lane, words, registers):
        for frame in program_frames(lane, words, registers):
            self.transfer(frame)

    def run(self, mask):
        """One bit for each lane: 1 = run, 0 = stop. All lanes start in the same clock."""
        self.write(GLOBAL | RUN, mask)

    def send(self, lane, words):
        self.write(lane_reg(lane, QUEUE), *words)

    def receive(self, lane):
        """All words that wait in the receive queue."""
        level = self.read(lane_reg(lane, STATUS))[0] & 15
        return self.read(lane_reg(lane, QUEUE), level) if level else []

    def fault(self, lane, slot, action, site, when=0, mode=ONCE, length=0):
        for frame in fault_frames(lane, slot, action, site, when, mode, length):
            self.transfer(frame)

    def seed(self, lane, value):
        self.write(lane_reg(lane, SEED), value)

    def loop(self, mask):
        """One bit for each uio pin: 1 = the wire stays inside the chip."""
        self.write(GLOBAL | LOOP, mask)

    def disarm(self, lane, slot):
        for frame in disarm_frames(lane, slot):
            self.transfer(frame)
