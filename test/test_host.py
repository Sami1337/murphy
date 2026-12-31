# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""Host port tests: write, read back, broken transfers, full queues."""

import cocotb

from harness import CLK_NS, LANES, Chip, assemble, mh, program, rng, scaled

# The bits that exist in each register that the host can write.
MASKS = {mh.PERIOD: 0xFFFF, mh.PINS_A: 0xFFFF, mh.PINS_B: 0xFFFF, mh.WIDTH: 0x000F,
         mh.TRAP0: 0xFFFF, mh.TRAP1: 0xFFFF, mh.WDOG: 0xFFFF, mh.POLY: 0xFFFF,
         mh.F0_CTL: 0xBF00, mh.F0_WHEN: 0xFFFF, mh.F0_LEN: 0xFFFF,
         mh.F1_CTL: 0xBF00, mh.F1_WHEN: 0xFFFF, mh.F1_LEN: 0xFFFF, mh.SEED: 0xFFFF}


@cocotb.test()
async def host_memory_random(dut):
    """Write random words to random places at random speeds and read everything back."""
    rnd = rng("host_memory_random")
    chip = await Chip(dut, rnd).start()
    ident = (await chip.read(mh.GLOBAL | mh.ID))[0]
    assert ident >> 8 == 0x4D
    memory = [0] * 64
    for _ in range(scaled(10)):
        chip.half = rnd.randint(5 * CLK_NS, 12 * CLK_NS)      # clk / 10 and slower
        begin = rnd.randrange(64)
        words = [rnd.randrange(65536) for _ in range(rnd.randint(1, 64 - begin))]
        memory[begin:begin + len(words)] = words
        await chip.write(mh.PROGRAM | begin, *words)
        begin = rnd.randrange(64)
        count = rnd.randint(1, 64 - begin)
        assert await chip.read(mh.PROGRAM | begin, count) == memory[begin:begin + count]


@cocotb.test()
async def host_registers_random(dut):
    """Every setting of every lane can be written and read back, and none disturbs another."""
    rnd = rng("host_registers_random")
    chip = await Chip(dut, rnd).start()
    places = [(lane, number) for lane in range(LANES) for number in MASKS]
    values = {}
    for _ in range(scaled(3)):
        rnd.shuffle(places)
        for lane, number in places:
            value = rnd.randrange(1, 65536)
            await chip.write(mh.lane_reg(lane, number), value)
            values[lane, number] = value & MASKS[number]
        rnd.shuffle(places)
        for lane, number in places:
            assert await chip.reg(lane, number) == values[lane, number], (lane, number)
    # The global registers. The programs are empty (only nop), so the lanes may run.
    ident = 0x4D00 | LANES << 4 | 1
    for _ in range(4):
        run, loop = rnd.randrange(1 << LANES), rnd.randrange(256)
        await chip.write(mh.GLOBAL | mh.RUN, run, loop)       # LOOP comes right after RUN
        assert await chip.read(mh.GLOBAL, 3) == [ident, run, loop]
        for lane in range(LANES):
            assert bool(await chip.reg(lane, mh.STATUS) & mh.RUNNING) == bool(run >> lane & 1)
    await chip.run(0)
    for lane, number in places:
        assert await chip.reg(lane, number) == values[lane, number], (lane, number)


@cocotb.test()
async def host_reset_values(dut):
    """After a reset, every register has the value that docs/ISA.md promises, whatever was
    there before. Before the second reset, everything is filled with other values."""
    rnd = rng("host_reset_values")
    chip = await Chip(dut, rnd).start()
    # This program puts something into every register of the engine and drives a pin.
    dirt = assemble("""
            .site HERE 1
            .pin  d  p0 uio0
            set x, 0x5A
            set y, 0xA5
            mov osr, x
            mov isr, y
            push
            mov isr, y
            mov crc, x
            crc on
            pin d=0
            nop            @HERE
    rest:   jmp rest
    """)
    for dirty in (False, True):
        if dirty:
            for lane in range(LANES):
                await chip.write(mh.lane_reg(lane, mh.PROGRAM),
                                 *dirt.words, *[rnd.randrange(1, 65536) for _ in range(64 - len(dirt.words))])
                for number in MASKS:
                    await chip.write(mh.lane_reg(lane, number), rnd.randrange(1, 65536) & 0x7FFF)
                await chip.write(mh.lane_reg(lane, mh.PINS_A), 0xFF00 | lane)     # P0 = uio[lane]
                await chip.send(lane, [rnd.randrange(65536) for _ in range(9)])   # one too many
                await chip.fault(lane, 1, mh.STRETCH, 1, when=0, length=0)        # and freeze it
            await chip.write(mh.GLOBAL | mh.LOOP, 0xF0)
            await chip.run((1 << LANES) - 1)
            for lane in range(LANES):
                assert await chip.warnings(lane) & mh.OVER
                assert await chip.reg(lane, mh.HITS) == 1
                assert await chip.reg(lane, mh.CRC) == 0x5A
            assert int(dut.uio_oe.value) == (1 << LANES) - 1
            await chip.reset()
        assert int(dut.uio_oe.value) == 0 and int(dut.uo_out.value) == 0xF8
        assert await chip.read(mh.GLOBAL | mh.RUN, 2) == [0, 0]                   # RUN and LOOP
        for lane in range(LANES):
            want = {number: 0 for number in range(1, 25)}
            want[mh.WIDTH], want[mh.SEED] = 8, 1
            got = await chip.read(mh.lane_reg(lane, 1), 24)
            assert dict(zip(range(1, 25), got)) == want, "lane %d" % lane
            assert await chip.read(mh.lane_reg(lane, mh.PROGRAM), 64) == [0] * 64


@cocotb.test()
async def host_broken_transfer(dut):
    """CS goes up in the middle of a word: this word must not be written or lost."""
    rnd = rng("host_broken_transfer")
    chip = await Chip(dut, rnd).start()
    await chip.write(mh.PROGRAM | 5, 0x1234, 0x5678)
    for _ in range(scaled(10)):
        await chip.transfer([mh.WRITE | mh.PROGRAM | 5, 0xFFFF], bits=rnd.randint(1, 31))
        assert await chip.read(mh.PROGRAM | 5, 2) == [0x1234, 0x5678]


@cocotb.test()
async def host_queue_limits(dut):
    """The queues hold 8 words. More words raise a warning and do no other harm."""
    rnd = rng("host_queue_limits")
    chip = await Chip(dut, rnd).start()
    status = mh.lane_reg(0, mh.STATUS)
    data = [rnd.randrange(65536) for _ in range(9)]
    await chip.send(0, data[:8])
    assert (await chip.read(status))[0] == 8 << 4
    assert int(dut.irq.value) == 0
    await chip.send(0, data[8:])
    assert (await chip.read(status))[0] == 8 << 4 | mh.OVER
    assert int(dut.irq.value) == 1
    await chip.write(status, mh.OVER)
    assert (await chip.read(status))[0] == 8 << 4
    # This program copies the queue to the host. It must be the first 8 words, in order.
    copy = assemble("loop: pull\n mov isr, osr\n push drop\n jmp loop")
    await chip.write(mh.PROGRAM, *copy.words)
    await chip.run(1)
    assert (await chip.read(status))[0] == mh.RUNNING | 8
    assert int(dut.irq.value) == 1
    # Look at the queue register, but stop before the first data bit: nothing is lost.
    await chip.transfer(mh.read_frame(mh.lane_reg(0, mh.QUEUE)), bits=16)
    assert (await chip.read(status))[0] == mh.RUNNING | 8
    await chip.send(0, [1])
    assert (await chip.read(status))[0] == mh.RUNNING | 8 | mh.LOST
    assert await chip.receive(0) == data[:8]
    await chip.write(status, mh.LOST)
    assert (await chip.read(status))[0] == mh.RUNNING
    assert int(dut.irq.value) == 0


@cocotb.test()
async def host_word_in_the_last_moment(dut):
    """The host reads the queue without looking at the level first. The word arrives just
    then: before, during or after the moment when the chip decides what to show. The
    arrival moves clock by clock. The host must get the word exactly once, now or later."""
    rnd = rng("host_word_in_the_last_moment")
    chip = await Chip(dut, rnd).start()
    # The host sends a number of clocks. The program waits that long and sends it back.
    echo = assemble("""
    next:   pull
            mov x, osr
            mov isr, osr
    wait:   djnz x, wait
            push
            jmp next
    """)
    await chip.load(0, echo)
    await chip.run(1)
    queue, first, later = mh.lane_reg(0, mh.QUEUE), 0, 0
    for delay in range(150, 200):
        await chip.send(0, [delay])
        now_, then = (await chip.read(queue))[0], (await chip.read(queue))[0]
        assert sorted([now_, then]) == [0, delay], "delay %d: %d, then %d" % (delay, now_, then)
        first += now_ != 0
        later += then != 0
    dut._log.info("%d words came at once, %d came later", first, later)
    assert first > 5 and later > 5, "the critical moment is not in this range"


@cocotb.test()
async def host_stop_lets_go(dut):
    """A stopped lane drives no pin, and an unknown instruction raises a warning."""
    rnd = rng("host_stop_lets_go")
    chip = await Chip(dut, rnd).start()
    await chip.load(0, program("spi_controller"))
    assert int(dut.uio_oe.value) == 0
    await chip.run(1)
    await chip.read(0)
    assert int(dut.uio_oe.value) == 0b00001001          # CS and SCK
    await chip.run(0)
    assert int(dut.uio_oe.value) == 0
    await chip.write(mh.PROGRAM, 0x0000, 0xF000)
    await chip.run(1)
    assert await chip.warnings(0) == mh.ILLEGAL
    assert await chip.reg(0, mh.PC) == 1                # it stays at the bad word
