# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""All protocols at the same time: UART in both directions, SPI and I2C on four lanes."""

import cocotb
from cocotb.triggers import Combine, Timer

from bus_models import I2cController, SpiDevice, decode_uart, uart_send
from harness import CLK_NS, LANES, Chip, Recorder, mh, program, rng, scaled
from test_uart import expected_edges


@cocotb.test(skip=LANES < 4)
async def three_protocols_at_once(dut):
    """Four lanes run four programs with their own traffic. In the second round lane 3
    makes faults, and the other lanes must not feel anything."""
    rnd = rng("three_protocols_at_once")
    chip = await Chip(dut, rnd).start()
    period, address = 200, 0x3C
    i2c = program("i2c_target", ADDR=address)
    for lane, prog in enumerate([program("uart_tx", PERIOD=period), program("uart_rx", PERIOD=period),
                                 program("spi_controller", PERIOD=20), i2c]):
        await chip.load(lane, prog)
    await chip.run(0b1111)
    await Timer(1, unit="us")

    for with_faults in (False, True):
        size = scaled(5) + 2
        text_out, text_in, spi_out, spi_in, i2c_out = (
            [rnd.randrange(256) for _ in range(size)] for _ in range(5))
        victim = rnd.randrange(size)
        if with_faults:
            await chip.fault(3, 0, mh.DROP, i2c.sites["ACK"], when=victim + 1)
            await chip.fault(3, 1, mh.STRETCH, i2c.sites["CLK"], when=victim, length=700)
        tx = Recorder(dut.uo_out)
        hosts = [chip.reader(lane) for lane in range(1, 4)]
        device = SpiDevice(chip, 0, 0, spi_in, delay_ns=30)
        device_task = cocotb.start_soon(device.serve())
        acks = []

        async def send_uart():
            for byte in text_in:
                await uart_send(chip, 3, byte, period * CLK_NS)

        async def use_i2c():
            bus = I2cController(chip)
            await bus.start()
            for byte in [address << 1] + i2c_out:
                acks.append(await bus.write_byte(byte))
            await bus.stop()

        async def host():
            for a, b in zip(text_out, spi_out):
                await chip.send(0, [a])
                await chip.send(2, [b | 0x100])

        await Combine(cocotb.start_soon(send_uart()), cocotb.start_soon(use_i2c()),
                      cocotb.start_soon(host()))
        await Timer(size * 11 * period * CLK_NS, unit="ns")
        uart_got, spi_got, i2c_got = [await h.finish() for h in hosts]
        wave = tx.pin(4)
        tx.stop()
        device_task.cancel()
        chip.drive_uio(2, None)

        characters = decode_uart(wave, period * CLK_NS)
        assert [c[1] for c in characters] == text_out
        for begin, value, _ in characters:
            edges = [(t - begin, v) for t, v in wave if begin <= t < begin + 9.5 * period * CLK_NS]
            assert edges == expected_edges(value, period), "the other lanes moved a UART edge"
        assert uart_got == [b | 0x100 for b in text_in]
        assert device.frames == [[b] for b in spi_out] and spi_got == spi_in
        assert i2c_got == [address << 1] + [b | 0x100 for b in i2c_out]
        assert acks == [not with_faults or i != victim + 1 for i in range(size + 1)]
        assert await chip.reg(3, mh.HITS) == (2 if with_faults else 0)
        for lane in range(4):
            assert await chip.warnings(lane) == 0
