# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""demo_board: the first test for a real Murphy chip. It needs no other part.

Lane 0 plays an I2C controller, lane 1 plays an I2C device with address 0x50, and the two
wires stay inside the chip. Then we make three mistakes on purpose.

On the Tiny Tapeout demo board (MicroPython on the RP2350), copy these files to the board:
    murphy_host.py   murphy_protocols.py   demo_board.py
and type:
    import demo_board
    demo_board.main()

The same selftest() also runs in the simulation (test/test_demo_board.py). The part in
main() that moves the real pins could not be tested yet, because the chip does not exist.
"""

import murphy_host as mh
import murphy_protocols as mp

ADDRESS = 0x50
DATA, ACK, CLK = 1, 2, 3                                   # the labels in i2c_target.asm

# Made by the assembler from programs/i2c_controller.asm and programs/i2c_target.asm.
# A test checks that they are still up to date.
CONTROLLER_WORDS = [
    0x9000, 0x800A, 0x0001, 0x648C, 0x1801, 0x1805, 0x4005, 0x0001, 0x0800, 0x1E00, 0x0800,
    0x1804, 0x7009, 0x2A02, 0x1C05, 0x4005, 0x0001, 0x3802, 0x1804, 0x510D, 0xA000, 0x6500,
    0x1800, 0x1805, 0x4005, 0x0001, 0x0800, 0x1801, 0x0800, 0x5800, 0x7102, 0x81C9, 0x8019,
    0xA000, 0x1151, 0x5000]
CONTROLLER_REGS = {2: 0x7D, 3: 0x1617, 4: 0x0, 5: 0x9, 6: 0x0, 7: 0x0, 8: 0x783F, 9: 0x0}

TARGET_WORDS = [
    0x1151, 0x5001, 0x1151, 0x801C, 0x7008, 0x4004, 0x4005, 0x3002, 0x5105, 0x4004, 0x71A0,
    0x530E, 0x71A1, 0x5341, 0xA001, 0x1004, 0x0001, 0x1C00, 0x1E05, 0x4005, 0x4004, 0x6060,
    0x0001, 0x1801, 0x7001, 0x8018, 0x7008, 0x4005, 0x3002, 0x4004, 0x511B, 0x500E, 0x1004,
    0x9000, 0x7008, 0x1004, 0x0001, 0x2A02, 0x1E05, 0x4005, 0x4004, 0x5123, 0x0001, 0x1801,
    0x4005, 0x3002, 0x4004, 0x50E0, 0x5001]
TARGET_REGS = {2: 0xF, 3: 0x1617, 4: 0x0, 5: 0x8, 6: 0x8D02, 7: 0xCD00, 8: 0x0, 9: 0x0}


def wait_for(chip, lane, count):
    """Wait until the lane has sent "count" words. Gives up after many tries."""
    words = []
    for _ in range(2000):
        words += chip.receive(lane)
        if len(words) >= count:
            break
    return words


def selftest(chip, say=print):
    """Test the chip. Returns the number of problems, so 0 is good."""
    problems = 0

    def check(what, got, want):
        nonlocal problems
        good = got == want
        problems += not good
        say(("ok       " if good else "PROBLEM  ") + what)
        if not good:
            say("         got %s, expected %s" % (got, want))

    ident = chip.read(mh.GLOBAL | mh.ID)[0]                # 0x4D41: letter M, 4 lanes, version 1
    lanes = ident >> 4 & 15
    check("the chip answers with its ID, it has %d lanes" % lanes, ident & 0xFF0F, 0x4D01)

    chip.run(0)
    for lane in range(lanes):
        words = [(40503 * i + 4099 * lane + 1) & 0xFFFF for i in range(64)]
        chip.write(mh.lane_reg(lane, mh.PROGRAM), *words)
        check("program memory of lane %d" % lane, chip.read(mh.lane_reg(lane, mh.PROGRAM), 64), words)

    chip.loop(0xC0)                                        # uio[6] and uio[7] stay inside
    chip.load(0, CONTROLLER_WORDS, CONTROLLER_REGS)
    chip.load(1, TARGET_WORDS, TARGET_REGS)
    chip.disarm(1, 0)
    chip.write(mh.lane_reg(1, mh.HITS), 0)
    chip.run(0b0011)

    def write(data):
        chip.send(0, mp.i2c_write(ADDRESS, data))
        answers = [mp.i2c_answer(w) for w in wait_for(chip, 0, len(data) + 1)]
        return [ack for _, ack in answers], [w & 0xFF for w in wait_for(chip, 1, len(data) + 1)[1:]]

    def read(data):
        chip.send(1, data)
        chip.send(0, mp.i2c_read(ADDRESS, len(data)))
        answers = [mp.i2c_answer(w) for w in wait_for(chip, 0, len(data) + 1)]
        wait_for(chip, 1, 1)                               # the address byte
        return [value for value, _ in answers[1:]]

    check("I2C write, no fault", write([0x11, 0x22, 0x33]), ([True] * 4, [0x11, 0x22, 0x33]))
    check("I2C read, no fault", read([0xA5, 0x3C]), [0xA5, 0x3C])

    # Event 0 is the ACK of the address byte, so event 2 is the ACK of the second data byte.
    chip.fault(1, 0, mh.DROP, ACK, when=2)
    check("the ACK of data byte 2 is missing", write([0x11, 0x22, 0x33]),
          ([True, True, False, True], [0x11, 0x22, 0x33]))

    # Bit 7 goes first, so event 0 is bit 7.
    chip.fault(1, 0, mh.FLIP, DATA, when=0)
    check("bit 7 of the first byte is wrong", read([0xA5, 0x3C]), [0x25, 0x3C])

    chip.fault(1, 0, mh.STRETCH, CLK, when=1, length=mh.fault_len(5000))
    check("a stretched clock does not matter", read([0xA5, 0x3C]), [0xA5, 0x3C])

    check("the chip counted 3 faults", chip.read(mh.lane_reg(1, mh.HITS)), [3])
    for lane in (0, 1):
        check("no warnings in lane %d" % lane,
              chip.read(mh.lane_reg(lane, mh.STATUS))[0] & mh.WARNINGS, 0)
    chip.run(0)
    chip.loop(0)
    say("%d problems" % problems)
    return problems


def main(clock_hz=10_000_000):
    """Runs on the demo board. Try 10 MHz first, then main(50_000_000)."""
    from ttboard.demoboard import DemoBoard
    from ttboard.mode import RPMode
    import ttboard.util.platform as platform

    tt = DemoBoard.get()
    tt.mode = RPMode.ASIC_RP_CONTROL                       # the RP2350 drives ui_in
    tt.shuttle.tt_um_sami1337_murphy.enable()
    put, get = platform.write_ui_in_byte, platform.read_uo_out_byte
    put(0xF9)                                              # CS high, SCK low, free inputs high
    tt.clock_project_PWM(clock_hz)
    tt.reset_project(True)
    tt.reset_project(False)

    def transfer(words):
        """One SPI transfer: ui[0] is CS, ui[1] is SCK, ui[2] is MOSI, uo[0] is MISO."""
        back = []
        put(0xF8)
        for word in words:
            got = 0
            for i in range(15, -1, -1):
                level = 0xF8 | (word >> i & 1) << 2
                put(level)
                got = got << 1 | (get() & 1)
                put(level | 2)
            back.append(got)
        put(0xF8)
        put(0xF9)
        return back

    chip = mh.Murphy(transfer)
    selftest(chip)
    return chip                                            # so you can go on by hand
