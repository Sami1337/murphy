# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""SPI tests: the chip as controller in all four modes, and as a device in mode 0."""

import cocotb

from bus_models import SpiController, SpiDevice
from harness import Chip, program, rng, scaled


@cocotb.test()
async def spi_controller_random(dut):
    """Random transfers in all four modes, both directions checked."""
    rnd = rng("spi_controller_random")
    chip = await Chip(dut, rnd).start()
    for i in range(scaled(16)):
        cpol, cpha = (i >> 1) & 1, i & 1
        period = rnd.randint(8, 40)
        await chip.load(0, program("spi_controller", PERIOD=period, CPOL=cpol, CPHA=cpha))
        await chip.run(1)
        await chip.read(0, 1)                                 # let the lines reach their rest level
        frames = [[rnd.randrange(256) for _ in range(rnd.randint(1, 5))]
                  for _ in range(rnd.randint(1, 4))]
        flat = [b for f in frames for b in f]
        answers = [rnd.randrange(256) for _ in flat]
        device = SpiDevice(chip, cpol, cpha, answers, delay_ns=rnd.randint(1, 60))
        task = cocotb.start_soon(device.serve())
        words = [b | (k == len(f) - 1) << 8 for f in frames for k, b in enumerate(f)]
        got = []
        for w in words:
            await chip.send(0, [w])
            got += await chip.receive(0)
        got += await chip.receive_n(0, len(flat) - len(got))
        await chip.read(0, 1)
        task.cancel()
        assert device.frames == frames, "mode %d%d: device heard %s" % (cpol, cpha, device.frames)
        assert got == answers, "mode %d%d: chip heard %s, not %s" % (cpol, cpha, got, answers)
        assert device.left_over == []
        assert await chip.warnings(0) == 0
        await chip.run(0)
        chip.drive_uio(2, None)


@cocotb.test()
async def spi_target_random(dut):
    """The chip plays an SPI device. A model controller sends random transfers, and some
    of them end in the middle of a byte."""
    rnd = rng("spi_target_random")
    chip = await Chip(dut, rnd).start()
    await chip.load(0, program("spi_target"))
    bus = SpiController(chip, 170)
    await chip.run(1)
    for _ in range(scaled(20)):
        bus.half = rnd.choice([170, rnd.randint(170, 600)])   # 170 ns: almost 3 MHz
        count = rnd.randint(1, 5)
        data = [rnd.randrange(256) for _ in range(count)]
        answers = [rnd.randrange(256) for _ in range(rnd.randint(0, count))]
        if answers:
            await chip.send(0, answers)
        stop = rnd.randrange(1, 8 * count) if rnd.random() < 0.3 else None
        back = await bus.transfer(data, stop_after=stop)
        whole = count if stop is None else stop // 8
        assert await chip.receive_n(0, whole) == data[:whole]
        assert back == (answers + [0] * count)[:len(back)]
        assert chip.uio(2) == 1 and not int(dut.uio_oe.value) & 4, "MISO is not free"
        await chip.write(1, 0x3F11)                           # empty the queues
    assert await chip.warnings(0) == 0
