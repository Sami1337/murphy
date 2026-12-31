# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""I2C tests: the chip as a device, as a controller, and as both at the same time."""

import cocotb

from cocotb.triggers import Timer

from bus_models import I2cController, I2cDevice, check_i2c_timing, decode_i2c
from harness import CLK_NS, Chip, Recorder, mh, program, rng, scaled


@cocotb.test()
async def i2c_target_random(dut):
    """Random writes, reads and repeated STARTs, also to addresses that are not ours."""
    rnd = rng("i2c_target_random")
    chip = await Chip(dut, rnd).start()
    for _ in range(scaled(8)):
        address = rnd.randrange(8, 120)
        await chip.load(0, program("i2c_target", ADDR=address))
        await chip.run(1)
        # 400 kHz (1300 and 600 ns), 100 kHz (4700 and 4000 ns) or between
        low, high = rnd.choice([(1300, 600), (4700, 4000), (rnd.randint(1300, 4700), rnd.randint(600, 4000))])
        bus = I2cController(chip, low, high)
        rec, host = Recorder(dut.pad), chip.reader(0)
        expect_host, expect_bus = [], []
        for _ in range(rnd.randint(1, 4)):                    # parts, joined by repeated START
            mine = rnd.random() < 0.75
            target = address if mine else rnd.choice([a for a in range(8, 120) if a != address])
            read = rnd.random() < 0.5
            data = [rnd.randrange(256) for _ in range(rnd.randint(1, 4))]
            await bus.start()
            expect_bus += ["S", (target << 1 | read, mine)]
            if mine:
                expect_host.append(target << 1 | read)
            if mine and read:
                await chip.send(0, data)
            assert await bus.write_byte(target << 1 | read) == mine
            if not mine:
                continue
            for i, byte in enumerate(data):
                last = i == len(data) - 1
                if read:
                    assert await bus.read_byte(ack=not last) == byte
                    expect_bus.append((byte, not last))
                else:
                    assert await bus.write_byte(byte)
                    expect_bus.append((byte, True))
                    expect_host.append(byte | 0x100)
        await bus.stop()
        expect_bus.append("P")
        assert await host.finish() == expect_host
        seen = decode_i2c(rec.pin(7), rec.pin(6), min_setup=250)
        rec.stop()
        assert seen == expect_bus, "%s\nexpected %s" % (seen, expect_bus)
        assert await chip.warnings(0) == 0
        await chip.run(0)


START, STOP = 0x200, 0x400


def write_words(address, data, stop=True):
    """Queue words of the program i2c_controller for a write transfer."""
    words = [START | address << 2 | 1] + [b << 1 | 1 for b in data]
    words[-1] |= STOP * stop
    return words


def read_words(address, count, stop=True):
    """The same for a read. We give an ACK for every byte except the last one."""
    words = [START | address << 2 | 3] + [0x1FE] * (count - 1) + [0x1FF]
    words[-1] |= STOP * stop
    return words


@cocotb.test()
async def i2c_controller_random(dut):
    """The chip writes and reads the memory of a model device, which stretches the clock
    at random. The bus must respect all time limits of the I2C standard."""
    rnd = rng("i2c_controller_random")
    chip = await Chip(dut, rnd).start()
    for i in range(scaled(4)):
        mode, period = rnd.choice([(100, 125), (400, 33)]) if i else (400, 33)
        await chip.load(0, program("i2c_controller", PERIOD=period))
        address = rnd.randrange(8, 120)
        device = I2cDevice(chip, address, rnd, stretch_ns=rnd.choice([0, 3000]))
        task = cocotb.start_soon(device.serve())
        rec = Recorder(dut.pad)
        await chip.run(1)
        for _ in range(rnd.randint(1, 3)):
            place, count = rnd.randrange(256), rnd.randint(1, 4)
            data = [rnd.randrange(256) for _ in range(count)]
            words = write_words(address, [place] + data)
            await chip.send(0, words)
            answers = await chip.receive_n(0, len(words))
            assert answers == [w & 0x1FE for w in words], "write: no ACK or wrong echo"
            assert [device.memory[place + k & 255] for k in range(count)] == data
            # Set the address again, then read back after a repeated START.
            words = write_words(address, [place], stop=False) + read_words(address, count)
            await chip.send(0, words)
            answers = await chip.receive_n(0, len(words))
            assert [a >> 1 for a in answers[3:]] == data
        other = (address + 1) % 128                           # nobody lives here
        await chip.send(0, [START | STOP | other << 2 | 1])
        assert await chip.receive_n(0, 1) == [other << 2 | 1]  # bit 0 = 1: no ACK
        await Timer(20 * period * CLK_NS, unit="ns")
        shortest = check_i2c_timing(rec.pin(7), rec.pin(6), mode)
        dut._log.info("%d kHz limits: shortest times in ns %s", mode, shortest)
        rec.stop()
        task.cancel()
        assert await chip.warnings(0) == 0
        await chip.run(0)


@cocotb.test()
async def i2c_dead_device(dut):
    """The device pulls the clock low and never lets go. The watchdog must notice it."""
    rnd = rng("i2c_dead_device")
    chip = await Chip(dut, rnd).start()
    await chip.load(0, program("i2c_controller", PERIOD=33, PATIENCE=20))
    device = I2cDevice(chip, 0x50)
    task = cocotb.start_soon(device.serve())
    await chip.run(1)
    await chip.send(0, write_words(0x50, [1, 2], stop=False)[:1])
    assert await chip.receive_n(0, 1) == [0xA0 << 1]
    device.dead = True
    await chip.send(0, [0x155])
    assert await chip.receive_n(0, 1) == [0x200]
    assert await chip.warnings(0) == mh.HANG
    task.cancel()
    await chip.run(0)


@cocotb.test()
async def i2c_inside_the_chip(dut):
    """Lane 0 is the controller, lane 1 is the device, and the wires stay inside the chip.
    No other part is needed, so this is also the first test for real silicon."""
    rnd = rng("i2c_inside_the_chip")
    chip = await Chip(dut, rnd).start()
    await chip.write(mh.GLOBAL | mh.LOOP, 0xC0)
    await chip.load(0, program("i2c_controller", PERIOD=33))
    await chip.load(1, program("i2c_target", ADDR=0x2A))
    data = [rnd.randrange(256) for _ in range(3)]
    answer = [rnd.randrange(256) for _ in range(2)]
    await chip.send(1, answer)
    await chip.run(0b11)
    chip.drive_uio(7, 0)                                      # noise outside must not matter
    words = write_words(0x2A, data, stop=False) + read_words(0x2A, 2)
    await chip.send(0, words)
    got = await chip.receive_n(0, len(words))
    assert got[:4] == [w & 0x1FE for w in words[:4]]
    assert [g >> 1 for g in got[5:]] == answer
    assert await chip.receive_n(1, 5) == [0x54] + [0x100 | b for b in data] + [0x55]
    assert await chip.warnings(0) == 0 and await chip.warnings(1) == 0
