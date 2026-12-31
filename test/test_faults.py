# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Fault tests: the mistake must be the one we ordered, at the bit we ordered, and
nothing else may change. The programs are the normal ones, without any change."""

import cocotb
from cocotb.triggers import Timer

from bus_models import BusHang, I2cController, SpiDevice, decode_uart
from harness import CLK_NS, Chip, Recorder, assemble, level_at, mh, program, rng, scaled


async def uart_run(chip, prog, period, data, faults=()):
    """Send data once. Returns the wave of TX and the wave of MARK."""
    await chip.load(0, prog)
    await chip.write(mh.lane_reg(0, mh.HITS), 0)
    for f in faults:
        await chip.fault(0, **f)
    await chip.send(0, data)
    rec = Recorder(chip.dut.uo_out)
    await chip.run(1)
    extra = sum(mh.len_to_clocks(f.get("length", 0)) for f in faults)
    await Timer((len(data) * 10 * (period + 5) + extra) * CLK_NS + 3000, unit="ns")
    rec.stop()
    await chip.run(0)
    return rec.pin(4), rec.pin(1)


def first_edge(wave):
    return next(t for t, v in wave if v == 0)


@cocotb.test()
async def uart_flip_one_bit(dut):
    """FLIP one random data bit: exactly this bit is wrong, all other edges stay."""
    rnd = rng("uart_flip_one_bit")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(8)):
        period = rnd.randint(8, 100)
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 6))]
        event = rnd.randrange(8 * len(data))
        prog = program("uart_tx", PERIOD=period)
        clean, no_mark = await uart_run(chip, prog, period, data)
        assert await chip.reg(0, mh.HITS) == 0 and len(no_mark) == 1
        bad, mark = await uart_run(chip, prog, period, data, [
            dict(slot=rnd.randrange(2), action=mh.FLIP, site=prog.sites["DATA"], when=event)])
        got = [v for _, v, ok in decode_uart(bad, period * CLK_NS) if ok]
        expected = list(data)
        expected[event // 8] ^= 1 << event % 8
        assert got == expected, "event %d: %s -> %s" % (event, data, got)

        # Compare the two waves clock by clock. They may differ only inside this one bit.
        t0, t1 = first_edge(clean), first_edge(bad)
        a = {(t - t0, v) for t, v in clean if t >= t0}
        b = {(t - t1, v) for t, v in bad if t >= t1}
        starts = [t for t, _, _ in decode_uart(clean, period * CLK_NS)]
        begin = starts[event // 8] - t0 + (event % 8 + 1) * period * CLK_NS
        assert {t for t, _ in a ^ b} <= {begin, begin + period * CLK_NS}, "another edge moved"

        # MARK goes up in the same clock in which the wrong bit starts.
        assert mark[1] == (t1 + begin, 1), "MARK at %s, bit at %s" % (mark[1], t1 + begin)
        assert mark[2][0] - mark[1][0] == 16 * CLK_NS
        assert await chip.reg(0, mh.HITS) == 1
        assert await chip.reg(0, mh.LOG) == event


@cocotb.test()
async def uart_stretch_exact(dut):
    """STRETCH a random bit by N clocks: everything after it is exactly N clocks later."""
    rnd = rng("uart_stretch_exact")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(8)):
        period = rnd.randint(8, 60)
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 4))]
        event = rnd.randrange(8 * len(data))
        code = mh.fault_len(rnd.choice([1, 2, 3, rnd.randint(4, 300), rnd.randint(16384, 40000)]))
        clocks = mh.len_to_clocks(code)
        prog = program("uart_tx", PERIOD=period)
        clean, _ = await uart_run(chip, prog, period, data)
        bad, mark = await uart_run(chip, prog, period, data, [
            dict(slot=0, action=mh.STRETCH, site=prog.sites["DATA"], when=event, length=code)])
        t0, t1 = first_edge(clean), first_edge(bad)
        cut = mark[1][0] - t1                       # the freeze begins here
        moved = [(t - t0, v) if t - t0 < cut else (t - t0 + clocks * CLK_NS, v)
                 for t, v in clean if t >= t0]
        assert [(t - t1, v) for t, v in bad if t >= t1] == moved, "%d clocks" % clocks
        assert await chip.warnings(0) == 0          # the freeze must not look like a late program


@cocotb.test()
async def uart_every_nth_bit(dut):
    """Mode EVERY: each Nth data bit is wrong."""
    rnd = rng("uart_every_nth_bit")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(5)):
        data = [rnd.randrange(256) for _ in range(8)]
        gap = rnd.randint(0, 20)
        prog = program("uart_tx", PERIOD=20)
        bad, _ = await uart_run(chip, prog, 20, data, [
            dict(slot=1, action=mh.FLIP, site=prog.sites["DATA"], when=gap, mode=mh.EVERY)])
        expected = list(data)
        for event in range(gap, 64, gap + 1):
            expected[event // 8] ^= 1 << event % 8
        assert [v for _, v, _ in decode_uart(bad, 20 * CLK_NS)] == expected
        assert await chip.reg(0, mh.HITS) == 64 // (gap + 1)


@cocotb.test()
async def i2c_drop_ack(dut):
    """DROP one ACK: the controller sees a NACK at this byte and at no other byte."""
    rnd = rng("i2c_drop_ack")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(6)):
        prog = program("i2c_target")
        await chip.load(0, prog)
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 5))]
        event = rnd.randrange(len(data) + 1)        # 0 is the address byte
        await chip.fault(0, slot=0, action=mh.DROP, site=prog.sites["ACK"], when=event)
        await chip.run(1)
        bus, host = I2cController(chip), chip.reader(0)
        await bus.start()
        acks = [await bus.write_byte(b) for b in [0xA0] + data]
        await bus.stop()
        assert acks == [i != event for i in range(len(data) + 1)], "event %d: %s" % (event, acks)
        assert await host.finish() == [0xA0] + [b | 0x100 for b in data]
        await chip.run(0)


@cocotb.test()
async def i2c_stretch_clock(dut):
    """STRETCH the clock at one byte: the controller has to wait, and the data stay right."""
    rnd = rng("i2c_stretch_clock")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(6)):
        prog = program("i2c_target")
        await chip.load(0, prog)
        data = [rnd.randrange(256) for _ in range(3)]
        event, clocks = rnd.randrange(4), rnd.randint(200, 5000)
        await chip.fault(0, slot=0, action=mh.STRETCH, site=prog.sites["CLK"], when=event,
                         length=clocks)
        await chip.run(1)
        bus, host = I2cController(chip), chip.reader(0)
        await bus.start()
        waits = []
        for b in [0xA0] + data:
            bus.stretched = 0
            assert await bus.write_byte(b)
            waits.append(bus.stretched)
        await bus.stop()
        assert await host.finish() == [0xA0] + [b | 0x100 for b in data]
        for i, w in enumerate(waits):
            if i != event:
                assert w == 0, "byte %d was stretched too" % i
        # The controller holds the clock low for 1300 ns itself. The program needs about
        # 40 clocks before it lets the clock go. So the extra wait is a bit under the freeze.
        assert abs(waits[event] - (clocks * CLK_NS - 1300 + 40 * CLK_NS)) <= 120, waits
        await chip.run(0)


@cocotb.test()
async def spi_lose_a_clock(dut):
    """DROP one SCK edge: the device misses a pulse, so its last word stays unfinished."""
    rnd = rng("spi_lose_a_clock")
    chip = await Chip(dut, rnd).start()
    for i in range(scaled(8)):
        cpol, cpha = i >> 1 & 1, i & 1
        prog = program("spi_controller", PERIOD=12, CPOL=cpol, CPHA=cpha)
        await chip.load(0, prog)
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 4))]
        event = rnd.randrange(8 * len(data))
        await chip.fault(0, slot=0, action=mh.DROP, site=prog.sites["CLK"], when=event)
        await chip.run(1)
        await chip.read(0, 1)
        device = SpiDevice(chip, cpol, cpha, [0] * 5)
        task = cocotb.start_soon(device.serve())
        await chip.send(0, [b | (k == len(data) - 1) << 8 for k, b in enumerate(data)])
        await chip.receive_n(0, len(data))
        await chip.read(0, 1)
        task.cancel()
        if cpha == 1 and event % 8 == 7:
            # SCK goes back to rest after the byte. The pulse is longer, but not lost.
            assert device.frames == [data] and device.left_over == []
        else:
            # The device hears all bits but this one, so its last word has only 7 bits.
            bits = "".join("%d" % (b >> k & 1) for b in data for k in range(7, -1, -1))
            bits = bits[:event] + bits[event + 1:]
            whole = [int(bits[k:k + 8], 2) for k in range(0, len(bits) - 7, 8)]
            assert device.frames == [whole], "event %d of %s: %s" % (event, data, device.frames)
            assert device.left_over == [7]
        await chip.run(0)
        chip.drive_uio(2, None)


def rises_and_falls(wave):
    return [(t, v) for t, v in wave[1:]]


@cocotb.test()
async def uart_glitch_shape(dut):
    """GLITCH: one short false pulse with the ordered width, at the ordered place."""
    rnd = rng("uart_glitch_shape")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(6)):
        period = rnd.randint(60, 120)
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 3))]
        event = rnd.randrange(8 * len(data))
        width = rnd.randint(1, 20)
        delay = rnd.randint(1, period - width - 1)
        prog = program("uart_tx", PERIOD=period)
        clean, _ = await uart_run(chip, prog, period, data)
        bad, mark = await uart_run(chip, prog, period, data, [
            dict(slot=1, action=mh.GLITCH, site=prog.sites["DATA"], when=event,
                 length=mh.glitch_len(width, delay))])
        shift = first_edge(bad) - first_edge(clean)
        extra = sorted(set(rises_and_falls(bad)) - {(t + shift, v) for t, v in clean[1:]})
        begin = mark[1][0] + delay * CLK_NS
        assert [t for t, _ in extra] == [begin, begin + width * CLK_NS], "%s" % extra
        assert len(bad) == len(clean) + 2, "another edge changed"
        # The false pulse is not in the middle of a bit for all delays, but the edges of the
        # real bits are at their places, so a good receiver with a filter still reads them.
        assert await chip.reg(0, mh.LOG) == event


@cocotb.test()
async def uart_random_faults_repeat(dut):
    """RANDOM: the same seed gives the same wrong bits, also at another speed, and the host
    library knows them in advance."""
    rnd = rng("uart_random_faults_repeat")
    chip = await Chip(dut, rnd).start()
    data = [rnd.randrange(256) for _ in range(8)]
    seed, when = rnd.randrange(1, 65536), mh.chance(rnd.uniform(0.05, 0.3))
    hits = mh.random_hits(seed, when, 64)
    expected = list(data)
    for event in hits:
        expected[event // 8] ^= 1 << event % 8
    for period in (12, 40):
        prog = program("uart_tx", PERIOD=period)
        await chip.write(mh.lane_reg(0, mh.SEED), seed)
        bad, _ = await uart_run(chip, prog, period, data, [
            dict(slot=0, action=mh.FLIP, site=prog.sites["DATA"], when=when, mode=mh.RANDOM)])
        got = [v for _, v, _ in decode_uart(bad, period * CLK_NS)]
        assert got == expected, "seed %d, period %d" % (seed, period)
        assert await chip.reg(0, mh.HITS) == len(hits)
        if hits:
            assert await chip.reg(0, mh.LOG) == hits[-1]


@cocotb.test()
async def i2c_broken_for_good(dut):
    """FROM: from one byte on, the device never answers again, also in later transfers."""
    rnd = rng("i2c_broken_for_good")
    chip = await Chip(dut, rnd).start()
    prog = program("i2c_target")
    await chip.load(0, prog)
    event = rnd.randrange(1, 6)
    await chip.fault(0, slot=0, action=mh.DROP, site=prog.sites["ACK"], when=event, mode=mh.FROM)
    await chip.run(1)
    bus, acks = I2cController(chip), []
    for _ in range(3):
        await bus.start()
        for b in [0xA0, 1, 2]:
            acks.append(await bus.write_byte(b))
        await bus.stop()
    assert acks == [i < event for i in range(9)]


@cocotb.test()
async def frozen_until_released(dut):
    """STRETCH with length 0 holds the clock until the host writes a CTL register."""
    rnd = rng("frozen_until_released")
    chip = await Chip(dut, rnd).start()
    prog = program("i2c_target")
    await chip.load(0, prog)
    await chip.fault(0, slot=0, action=mh.STRETCH, site=prog.sites["CLK"], when=1, length=0)
    await chip.run(1)
    bus = I2cController(chip, timeout_ns=60_000)
    await bus.start()
    assert await bus.write_byte(0xA0)
    try:
        await bus.write_byte(0x12)
        assert False, "the clock was not held"
    except BusHang:
        pass
    assert await chip.reg(0, mh.STATUS) & mh.FROZEN
    await chip.frames(mh.disarm_frames(0, 0))
    assert not await chip.reg(0, mh.STATUS) & mh.FROZEN
    assert chip.uio(6) == 1                          # the clock line is free again


@cocotb.test()
async def crc_sees_the_right_bit(dut):
    """A flipped bit does not change the checksum. So the message on the wire has a wrong
    checksum, and a good receiver throws it away."""
    rnd = rng("crc_sees_the_right_bit")
    chip = await Chip(dut, rnd).start()
    # Sends 8 bits and then the CRC-8 of these bits (the one of SMBus: x^8+x^2+x+1).
    prog = assemble("""
        .pin d p0 uo4
        .pin c p1 uo5
        .site DATA 1
        .poly 0xE0
        .period 4
        .width 8
        pull
        set x, 8
        crc on
        sync
a:    t out d, msb, c=0   @DATA
      t pin c=1
        djnz x, a
        crc off
        mov osr, crc
        set x, 8
b:    t out d, lsb, c=0
      t pin c=1
        djnz x, b
end:    jmp end
    """)

    def crc8(byte):
        for _ in range(8):
            byte = (byte << 1 ^ (0x07 if byte & 0x80 else 0)) & 0xFF
        return byte

    for flipped in (None, rnd.randrange(8)):
        byte = rnd.randrange(256)
        await chip.load(0, prog)
        if flipped is not None:
            await chip.fault(0, slot=0, action=mh.FLIP, site=1, when=flipped)
        rec = Recorder(dut.uo_out)
        await chip.send(0, [byte])
        await chip.run(1)
        await Timer(300 * CLK_NS, unit="ns")
        data, clock = rec.pin(4), rec.pin(5)
        rec.stop()
        bits = "".join(str(level_at(data, t)) for t, v in clock[1:] if v == 1)
        sent, check = int(bits[:8], 2), int(bits[8:16], 2)
        assert len(bits) == 16 and check == crc8(byte)
        assert sent == (byte if flipped is None else byte ^ 0x80 >> flipped)
        assert (check == crc8(sent)) == (flipped is None)
        await chip.run(0)
