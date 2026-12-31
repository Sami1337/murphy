# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Protocols that the chip was not designed for: JTAG, PS/2, 1-Wire, WS2812 and CAN.
All of them are only programs. Each test has a model of the other side, and at least one
fault that this other side must notice."""

import cocotb
from cocotb.triggers import Timer

from harness import CLK_NS, Chip, Recorder, mh, mp, program, rng, scaled
from more_models import (CanNode, JtagTap, OneWireDevice, crc8_maxim, decode_ps2, decode_ws2812,
                         disturb_can)


@cocotb.test()
async def jtag_idcode(dut):
    """Reset the test port, read its 32-bit IDCODE, then go through BYPASS."""
    rnd = rng("jtag_idcode")
    chip = await Chip(dut, rnd).start()
    prog = program("jtag", PERIOD=rnd.randint(10, 30))
    await chip.load(0, prog)
    tap = JtagTap(chip, rnd.randrange(1 << 32) | 1)
    cocotb.start_soon(tap.serve())
    await chip.run(1)

    async def shift(tms, tdi):
        words = mp.jtag_words(tms, tdi)
        back = []
        for w in words:
            await chip.send(0, [w])
            back += await chip.receive_n(0, 1)
        return mp.jtag_tdo(back, len(tms))

    # Five times TMS 1 resets every test port. Then: idle, select, capture, shift.
    go = [1, 1, 1, 1, 1, 0, 1, 0, 0]
    out = await shift(go + [0] * 31 + [1, 1, 0], [0] * 43)
    assert sum(b << i for i, b in enumerate(out[9:41])) == tap.idcode
    # Load instruction 15 (BYPASS), then send bits through the one-bit register.
    data = [rnd.randrange(2) for _ in range(16)]
    tms = [1, 1, 0, 0] + [0, 0, 0, 1] + [1, 1, 0, 0] + [0] * 16
    out = await shift(tms, [0] * 4 + [1] * 4 + [0] * 4 + data)
    assert tap.instruction == 15
    assert out[13:28] == data[:15], "BYPASS must delay the data by one pulse"
    # Fault: one wrong TMS bit in the reset sequence, and the IDCODE is not found.
    await chip.fault(0, 0, mh.FLIP, prog.sites["MODE"], when=7)
    out = await shift(go + [0] * 31 + [1, 1, 0], [0] * 43)
    assert sum(b << i for i, b in enumerate(out[9:41])) != tap.idcode
    assert await chip.warnings(0) == 0


@cocotb.test()
async def ps2_random(dut):
    """The chip plays a keyboard. Bytes, parity and clock speed must be right."""
    rnd = rng("ps2_random")
    chip = await Chip(dut, rnd).start()
    prog = program("ps2_device", PERIOD=100)                  # ten times faster than real
    await chip.load(0, prog)
    chip.drive_uio(5, 0)                                      # the computer says: wait
    await chip.run(1)
    data = [rnd.randrange(256) for _ in range(scaled(6))]
    rec = Recorder(dut.pad)
    await chip.send(0, data)
    await Timer(20, unit="us")
    assert len(rec.pin(4)) == 1, "the device did not wait"
    chip.drive_uio(5, None)
    await Timer(len(data) * 11 * 4 * 101 * CLK_NS, unit="ns")
    clock = rec.pin(5)[1:]                                    # from the moment we let go
    assert decode_ps2(rec.pin(4), clock) == [(d, True) for d in data]
    falls = [t for t, v in clock[1:] if v == 0]
    assert all(falls[i + 1] - falls[i] >= 400 * CLK_NS for i in range(len(falls) - 1))
    # Fault: event 9 of the second frame is its parity bit.
    await chip.fault(0, 0, mh.FLIP, prog.sites["BIT"], when=11 + 9)
    rec = Recorder(dut.pad)
    await chip.send(0, [0x1C, 0x1C, 0x1C])
    await Timer(3 * 11 * 4 * 101 * CLK_NS, unit="ns")
    assert decode_ps2(rec.pin(4), rec.pin(5)) == [(0x1C, True), (0x1C, False), (0x1C, True)]
    assert await chip.warnings(0) == 0


@cocotb.test()
async def ws2812_random(dut):
    """Colours for LEDs: every pulse inside the limits of the datasheet."""
    rnd = rng("ws2812_random")
    chip = await Chip(dut, rnd).start()
    prog = program("ws2812")
    await chip.load(0, prog)
    await chip.run(1)
    await Timer(1, unit="us")
    data = [rnd.randrange(256) for _ in range(scaled(24))]
    rec = Recorder(dut.uo_out)
    for i in range(0, len(data), 8):
        while (await chip.reg(0, mh.STATUS)) >> 4 & 15:       # wait until the queue is empty
            pass
        await chip.send(0, data[i:i + 8])
    await Timer(8 * 8 * 64 * CLK_NS + 5000, unit="ns")
    assert decode_ws2812(rec.pin(5)) == data
    assert await chip.warnings(0) == 0


@cocotb.test()
async def onewire_read_rom(dut):
    """Reset, find the device, read its 64-bit number and check the number's checksum."""
    rnd = rng("onewire_read_rom")
    chip = await Chip(dut, rnd).start()
    prog = program("onewire", PERIOD=25)                      # ten times faster than real
    await chip.load(0, prog)
    await chip.run(1)
    await chip.send(0, [mp.ONEWIRE_RESET])
    assert await chip.receive_n(0, 1) == [mp.ONEWIRE_NOBODY]  # no device on the wire
    rom = [0x28] + [rnd.randrange(256) for _ in range(6)]     # 0x28: family DS18B20
    rom.append(crc8_maxim(rom))
    device = OneWireDevice(chip, sum(b << 8 * i for i, b in enumerate(rom)), us_ns=100)
    cocotb.start_soon(device.serve())
    flipped = rnd.randrange(8)
    for wrong in (False, True):
        if wrong:
            await chip.fault(0, 0, mh.FLIP, prog.sites["DATA"], when=flipped)
        await chip.send(0, [mp.ONEWIRE_RESET, 0x33])
        got = await chip.receive_n(0, 2)
        for _ in range(8):
            await chip.send(0, [mp.ONEWIRE_READ])
            got += await chip.receive_n(0, 1)
        assert got[0] == 0, "the device was not found"
        if wrong:
            # The device heard another command, so it stays silent: all bits read as 1.
            assert device.heard[-1] != 0x33 and got[2:] == [0xFF] * 8
        else:
            assert device.heard == [0x33] and got[1:] == [0x33] + rom
    assert await chip.warnings(0) == 0


@cocotb.test()
async def can_random(dut):
    """Random messages with both kinds of identifiers. A node with its own checksum and
    its own stuff bit rules must understand every one of them."""
    rnd = rng("can_random")
    chip = await Chip(dut, rnd).start()
    prog = program("can_tx")
    bit = 4 * prog.registers[mh.PERIOD] * CLK_NS
    assert bit == 2000                                        # 500 kbit/s
    await chip.load(0, prog)
    node = CanNode(chip, bit)
    cocotb.start_soon(node.serve())
    await chip.run(1)
    sent = []
    for i in range(scaled(12)):
        extended = rnd.random() < 0.4
        identifier = rnd.choice([rnd.randrange(1 << (29 if extended else 11)), 0,
                                 (1 << (29 if extended else 11)) - 1])
        data = [rnd.choice([rnd.randrange(256), 0, 255, 0xE0, 0x07]) for _ in range(rnd.randint(0, 8))]
        sent.append((identifier, extended, data))
        words = mp.can_words(identifier, data, extended)
        await chip.send(0, words[:8])
        if words[8:]:
            await chip.send(0, words[8:])
        assert await chip.receive_n(0, 1) == [mp.CAN_OK]
    assert node.messages == sent and node.errors == []
    node.acknowledge = False
    await chip.send(0, mp.can_words(0x123, [1, 2]))
    assert await chip.receive_n(0, 1) == [mp.CAN_NO_ACK]
    assert await chip.warnings(0) == 0


@cocotb.test()
async def can_lost_the_bus(dut):
    """Another node with a more important identifier sends at the same time. The chip
    must notice it and be silent at once."""
    rnd = rng("can_lost_the_bus")
    chip = await Chip(dut, rnd).start()
    await chip.load(0, program("can_tx"))
    await chip.run(1)
    identifier = rnd.randrange(1 << 11) | 1 << rnd.randrange(4, 10)
    ones = [i for i in range(1, 12) if identifier >> (11 - i) & 1]
    # Bits before a possible stuff bit keep their number, so use the first 1.
    number = min(ones)
    while number > 5:
        identifier |= 1 << 8
        number = min(i for i in range(1, 12) if identifier >> (11 - i) & 1)
    cocotb.start_soon(disturb_can(chip, 2000, number))
    await chip.send(0, mp.can_words(identifier, [0x55] * 2))
    assert await chip.receive_n(0, 1) == [mp.CAN_LOST]
    assert not int(dut.uio_oe.value) & 16, "the chip still pulls the wire"


@cocotb.test()
async def can_faults_are_noticed(dut):
    """Flip one random bit, or leave out one stuff bit. The other node must never accept
    such a message as a good one."""
    rnd = rng("can_faults_are_noticed")
    chip = await Chip(dut, rnd).start()
    prog = program("can_tx", MONITOR=0)
    seen = set()
    for i in range(scaled(10)):
        await chip.load(0, prog)
        await chip.write(mh.lane_reg(0, mh.HITS), 0)
        node = CanNode(chip, 2000)
        task = cocotb.start_soon(node.serve())
        data = [rnd.randrange(256) for _ in range(3)]
        if i % 3 == 2:
            identifier, data = 0x7C0, [0, 0, 0]                # has stuff bits for sure
            await chip.fault(0, 0, mh.DROP, prog.sites["STUFF"], when=rnd.randrange(4))
        else:
            identifier = rnd.randrange(1 << 11)
            # 19 bits before the data, 24 data bits, 15 bits of checksum. Not the length
            # and format bits: a node that believes a wrong length waits for more bits.
            event = rnd.choice(list(range(1, 12)) + list(range(19, 19 + 24 + 15)))
            await chip.fault(0, 0, mh.FLIP, prog.sites["BIT"], when=event)
        await chip.run(1)
        await chip.send(0, mp.can_words(identifier, data))
        answer = await chip.receive_n(0, 1)
        await Timer(60, unit="us")
        assert node.messages == [], "a broken message was accepted: %s" % node.messages
        assert answer != [mp.CAN_OK] and len(node.errors) >= 1
        seen.add(node.errors[0])
        assert await chip.reg(0, mh.HITS) == 1
        task.cancel()
        chip.drive_uio(4, None)
        await chip.run(0)
    dut._log.info("the node noticed: %s", ", ".join(sorted(seen)))
