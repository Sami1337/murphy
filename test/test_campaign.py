# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""What the chip is made for: does a device survive the mistakes of its neighbour?

The chip plays an I2C temperature sensor (the normal program i2c_target, unchanged).
Three drivers read it, as three different programmers would write them:

  blind    never looks at an ACK and never looks if the clock is held low
  waiting  waits for everything with "while (!ready);" and has no time limit
  careful  checks every ACK and the checksum, has a time limit, and tries again

The result of each reading is one of: right value, error reported, WRONG VALUE, HANG.
The last two are what an engineer wants to find before the customer does."""

import os

import cocotb
from cocotb.triggers import SimTimeoutError, Timer, with_timeout

from bus_models import BusHang, I2cController
from harness import HERE, Chip, mh, program, rng, scaled

ADDRESS = 0x48


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ (0x07 if crc & 0x80 else 0)) & 0xFF
    return crc


class DriverError(Exception):
    """The driver knows that something went wrong and says so."""


# ---- the three drivers under test ----
async def read_blind(bus):
    bus.look_at_clock = False
    await bus.start()
    for byte in (ADDRESS << 1, 0x00):
        await bus.write_byte(byte)                       # the ACK is ignored
    await bus.start()
    await bus.write_byte(ADDRESS << 1 | 1)
    high, low = await bus.read_byte(True), await bus.read_byte(False)
    await bus.stop()
    return high << 8 | low


async def read_waiting(bus):
    bus.timeout = float("inf")

    async def send(byte):
        while not await bus.write_byte(byte):            # "while (!ACK);"
            await Timer(10, unit="us")
            while True:
                await Timer(100, unit="us")              # the flag never comes

    await bus.start()
    await send(ADDRESS << 1)
    await send(0x00)
    await bus.start()
    await send(ADDRESS << 1 | 1)
    high, low = await bus.read_byte(True), await bus.read_byte(False)
    await bus.stop()
    return high << 8 | low


async def read_careful(bus):
    bus.timeout = 200_000                                # 200 us, then the bus is broken
    for _ in range(4):
        try:
            await bus.start()
            acks = [await bus.write_byte(ADDRESS << 1), await bus.write_byte(0x00)]
            if all(acks):
                await bus.start()
                if await bus.write_byte(ADDRESS << 1 | 1):
                    data = [await bus.read_byte(True), await bus.read_byte(True),
                            await bus.read_byte(False)]
                    await bus.stop()
                    if crc8(data[:2]) == data[2]:
                        return data[0] << 8 | data[1]
                    continue
            await bus.stop()
        except BusHang:
            raise DriverError("the clock line is stuck") from None
    raise DriverError("no good answer after four tries")


DRIVERS = {"blind": read_blind, "waiting": read_waiting, "careful": read_careful}
OUTCOMES = ["right value", "error reported", "WRONG VALUE", "HANG"]


def make_faults(rnd, sites):
    """The list of the campaign: name and a function that gives a random fault of this kind."""
    data, ack, clk = sites["DATA"], sites["ACK"], sites["CLK"]
    return {
        "no fault": lambda: None,
        "one data bit flipped": lambda: dict(action=mh.FLIP, site=data, when=rnd.randrange(16)),
        "2 % of all data bits flipped": lambda: dict(action=mh.FLIP, site=data, mode=mh.RANDOM,
                                                     when=mh.chance(0.02)),
        "one ACK missing": lambda: dict(action=mh.DROP, site=ack, when=rnd.randrange(3)),
        "no ACK any more from one byte on": lambda: dict(action=mh.DROP, site=ack, mode=mh.FROM,
                                                         when=rnd.randrange(3)),
        "clock held for 50 us (allowed)": lambda: dict(action=mh.STRETCH, site=clk, length=2500,
                                                       when=rnd.randrange(12)),
        "clock held for ever": lambda: dict(action=mh.STRETCH, site=clk, length=0,
                                            when=rnd.randrange(12)),
    }


async def sensor_firmware(chip, value):
    """The host side of the sensor: a new transfer begins, so prepare the answer."""
    answer = [value >> 8, value & 255]
    answer.append(crc8(answer))
    while True:
        for word in await chip.receive(0):
            if word == ADDRESS << 1:
                await chip.write(mh.lane_reg(0, mh.STATUS), mh.FLUSH_TX)
                await chip.send(0, answer)


async def one_reading(chip, driver, fault, value, seed):
    """Start the sensor, order one fault, let the driver read once. Returns the outcome."""
    await chip.write(mh.lane_reg(0, mh.STATUS), mh.WARNINGS | mh.FLUSH_RX | mh.FLUSH_TX)
    await chip.write(mh.lane_reg(0, mh.SEED), seed)
    if fault:
        await chip.fault(0, slot=0, **fault)
    else:
        await chip.frames(mh.disarm_frames(0, 0))
    await chip.run(1)
    firmware = cocotb.start_soon(sensor_firmware(chip, value))
    bus = I2cController(chip)
    task = cocotb.start_soon(driver(bus))
    try:
        got = await with_timeout(task, 1200, "us")
        outcome = "right value" if got == value else "WRONG VALUE"
    except DriverError:
        outcome = "error reported"
    except SimTimeoutError:
        outcome = "HANG"
    if not task.done():
        task.cancel()
    async with chip.port:
        firmware.cancel()
    chip.drive_uio(6, None)
    chip.drive_uio(7, None)
    await chip.run(0)
    await Timer(5, unit="us")
    return outcome


@cocotb.test()
async def survival_campaign(dut):
    """Every driver meets every kind of fault. The table goes to test/output/campaign.md."""
    rnd = rng("survival_campaign")
    chip = await Chip(dut, rnd).start()
    prog = program("i2c_target", ADDR=ADDRESS)
    await chip.load(0, prog)
    rounds = scaled(1)
    table = {}
    for name, make in make_faults(rnd, prog.sites).items():
        for who, driver in DRIVERS.items():
            count = dict.fromkeys(OUTCOMES, 0)
            for _ in range(rounds):
                # Not a value that looks right by accident: both bytes are different.
                value = rnd.randrange(0x0100, 0x7F00) | 1
                count[await one_reading(chip, driver, make(), value, rnd.randrange(1, 65536))] += 1
            table[name, who] = count

    def cell(count):
        return ", ".join("%s %d" % (o, n) for o, n in count.items() if n)

    rows = ["| Fault | blind driver | waiting driver | careful driver |", "|---|---|---|---|"]
    for name in dict.fromkeys(n for n, _ in table):
        rows.append("| %s | %s |" % (name, " | ".join(cell(table[name, w]) for w in DRIVERS)))
    text = "Number of readings for every cell: %d\n\n%s\n" % (rounds, "\n".join(rows))
    os.makedirs(os.path.join(HERE, "output"), exist_ok=True)
    with open(os.path.join(HERE, "output", "campaign.md"), "w", encoding="utf-8") as f:
        f.write(text)
    dut._log.info("\n%s", text)

    for who in DRIVERS:
        assert table["no fault", who]["right value"] == rounds, "%s fails without a fault" % who
    for (name, who), count in table.items():
        if who == "careful":
            assert not count["WRONG VALUE"] and not count["HANG"], "careful driver, %s" % name
    assert sum(c["WRONG VALUE"] for (_, w), c in table.items() if w == "blind") > 0
    assert sum(c["HANG"] for (_, w), c in table.items() if w == "waiting") > 0
