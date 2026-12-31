# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""UART tests: random speeds, random bytes, exact edge times."""

import cocotb
from cocotb.triggers import Timer

from bus_models import decode_uart, uart_send
from harness import CLK_NS, Chip, Recorder, program, rng, scaled

TX_BIT, RX_BIT = 4, 3                      # uo[4] and ui[3]


def expected_edges(data, period):
    """Where the edges of one character must be, counted in ns from the start bit."""
    bits = [0] + [data >> i & 1 for i in range(8)] + [1]
    edges, old = [], 1
    for i, b in enumerate(bits):
        if b != old:
            edges.append((i * period * CLK_NS, b))
        old = b
    return edges


@cocotb.test()
async def uart_tx_random(dut):
    """Random bytes at random speeds: every edge must be at the exact clock."""
    rnd = rng("uart_tx_random")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(12)):
        period = rnd.choice([rnd.randint(5, 40), rnd.randint(41, 500), 434])
        data = [rnd.randrange(256) for _ in range(rnd.randint(1, 8))]
        await chip.load(0, program("uart_tx", PERIOD=period))
        rec = Recorder(dut.uo_out)
        await chip.send(0, data)
        await chip.run(1)
        await Timer((len(data) + 1) * 10 * (period + 5) * CLK_NS + 2000, unit="ns")
        wave = rec.pin(TX_BIT)
        rec.stop()
        got = decode_uart(wave, period * CLK_NS)
        assert [v for _, v, _ in got] == data, "period %d: sent %s, got %s" % (period, data, got)
        assert all(ok for _, _, ok in got)
        for begin, value, _ in got:
            real = [(t - begin, v) for t, v in wave if begin <= t < begin + 9.5 * period * CLK_NS]
            assert real == expected_edges(value, period), "wrong edge time at period %d" % period
        assert await chip.warnings(0) == 0
        await chip.run(0)


@cocotb.test()
async def uart_rx_random(dut):
    """Random bytes from a sender whose clock is up to 2 percent wrong."""
    rnd = rng("uart_rx_random")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(12)):
        period = rnd.choice([rnd.randint(16, 60), rnd.randint(61, 434)])
        await chip.load(0, program("uart_rx", PERIOD=period))
        await chip.run(1)
        await Timer(20 * CLK_NS, unit="ns")
        bit_ns = period * CLK_NS * rnd.uniform(0.98, 1.02)
        expected = []
        for _ in range(rnd.randint(1, 8)):
            data, stop = rnd.randrange(256), rnd.random() > 0.2
            await uart_send(chip, RX_BIT, data, bit_ns, stop=int(stop))
            expected.append(data | stop << 8)
            # After a broken stop bit the line has to rest, or the next start is hidden.
            await Timer(round(rnd.uniform(0 if stop else 1, 3) * bit_ns) + 1, unit="ns")
        got = await chip.receive_n(0, len(expected))
        assert got == expected, "period %d: %s, expected %s" % (period, got, expected)
        assert await chip.warnings(0) == 0
        await chip.run(0)
