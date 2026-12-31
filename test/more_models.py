# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""The other side for the extra protocols: a JTAG test port, a CAN node, a 1-Wire device,
and decoders for PS/2 and WS2812. All of them follow the protocol rules only."""

from cocotb.triggers import FallingEdge, Timer, ValueChange

from harness import level_at, now


# ======== JTAG (IEEE 1149.1) ========
# state: (next state if TMS is 0, next state if TMS is 1)
TAP = {"reset": ("idle", "reset"), "idle": ("idle", "select dr"),
       "select dr": ("capture dr", "select ir"), "capture dr": ("shift dr", "exit1 dr"),
       "shift dr": ("shift dr", "exit1 dr"), "exit1 dr": ("pause dr", "update dr"),
       "pause dr": ("pause dr", "exit2 dr"), "exit2 dr": ("shift dr", "update dr"),
       "update dr": ("idle", "select dr"),
       "select ir": ("capture ir", "reset"), "capture ir": ("shift ir", "exit1 ir"),
       "shift ir": ("shift ir", "exit1 ir"), "exit1 ir": ("pause ir", "update ir"),
       "pause ir": ("pause ir", "exit2 ir"), "exit2 ir": ("shift ir", "update ir"),
       "update ir": ("idle", "select dr")}


class JtagTap:
    """A test port with a 4-bit instruction register. IDCODE is instruction 1 and is
    selected after a reset. All other instructions select the one-bit BYPASS register."""

    def __init__(self, chip, idcode, tck=0, tms=1, tdi=2, tdo=3):
        self.chip, self.idcode = chip, idcode
        self.tck, self.tms, self.tdi, self.tdo = tck, tms, tdi, tdo
        self.state, self.instruction = "pause dr", 15     # unknown until a reset
        self.dr, self.dr_bits, self.ir = 0, 1, 0

    async def serve(self):
        chip = self.chip
        clock = chip.uio(self.tck)
        while True:
            await ValueChange(chip.dut.pad)
            old, clock = clock, chip.uio(self.tck)
            if clock == old:
                continue
            if clock == 0:                                 # TDO changes at the falling edge
                await Timer(20, unit="ns")
                out = {"shift dr": self.dr & 1, "shift ir": self.ir & 1}.get(self.state)
                chip.drive_uio(self.tdo, out)
                continue
            tms, tdi = chip.uio(self.tms), chip.uio(self.tdi)
            if self.state == "capture dr":
                self.dr, self.dr_bits = (self.idcode, 32) if self.instruction == 1 else (0, 1)
            elif self.state == "shift dr":
                self.dr = self.dr >> 1 | tdi << self.dr_bits - 1
            elif self.state == "capture ir":
                self.ir = 0b0001
            elif self.state == "shift ir":
                self.ir = self.ir >> 1 | tdi << 3
            elif self.state == "update ir":
                self.instruction = self.ir
            self.state = TAP[self.state][tms]
            if self.state == "reset":
                self.instruction = 1


# ======== PS/2 ========
def decode_ps2(data, clock):
    """Read frames of 11 bits at the falling edges of the clock. Returns a list of
    (byte, everything ok)."""
    bits = [level_at(data, t) for t, v in clock[1:] if v == 0]
    out = []
    for i in range(0, len(bits) - 10, 11):
        frame = bits[i:i + 11]
        ok = frame[0] == 0 and frame[10] == 1 and sum(frame[1:10]) % 2 == 1
        out.append((sum(b << k for k, b in enumerate(frame[1:9])), ok))
    return out


# ======== WS2812 ========
def decode_ws2812(wave):
    """Read bytes from the pulse lengths. Limits in ns from the WS2812B datasheet:
    0 is 400 high and 850 low, 1 is 800 high and 450 low, all with +-150."""
    bits = []
    edges = wave[1:]
    for i in range(0, len(edges) - 1, 2):
        assert edges[i][1] == 1
        high = edges[i + 1][0] - edges[i][0]
        low = edges[i + 2][0] - edges[i + 1][0] if i + 2 < len(edges) else None
        bit = high > 600
        assert abs(high - (800 if bit else 400)) <= 150, "pulse of %d ns" % high
        # After a whole byte the pause may be longer (the LED waits up to 50 us).
        if low is not None and len(bits) % 8 != 7:
            assert abs(low - (450 if bit else 850)) <= 150, "pause of %d ns" % low
        assert low is None or low < 5000
        bits.append(int(bit))
    return [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]


# ======== 1-Wire ========
class OneWireDevice:
    """A device with a 64-bit number, like the DS18B20. It knows one command: READ ROM
    (0x33), and then sends its number, bit 0 first. us_ns: how many ns the device takes
    for one microsecond. With 100 instead of 1000 it lives ten times faster."""

    def __init__(self, chip, rom, us_ns=1000, pin=5):
        self.chip, self.rom, self.pin, self.us = chip, rom, pin, us_ns
        self.heard = []

    async def serve(self):
        chip, pin = self.chip, self.pin
        command, count, sending = 0, 0, None
        while True:
            while chip.uio(pin):
                await ValueChange(chip.dut.pad)
            begin = now()
            if sending is not None and sending < 64 and not self.rom >> sending & 1:
                chip.drive_uio(pin, 0)                     # a 0: hold the wire for 30 us
                await Timer(30 * self.us, unit="ns")
                chip.drive_uio(pin, None)
                await Timer(1, unit="ns")
            else:
                await Timer(30 * self.us, unit="ns")       # look at the wire after 30 us
                if sending is None:
                    command, count = command | chip.uio(pin) << count, count + 1
            if sending is not None:
                sending += 1
            while not chip.uio(pin):
                await ValueChange(chip.dut.pad)
            if now() - begin > 400 * self.us:              # that was a reset pulse
                await Timer(30 * self.us, unit="ns")
                chip.drive_uio(pin, 0)                     # "I am here"
                await Timer(120 * self.us, unit="ns")
                chip.drive_uio(pin, None)
                await Timer(1, unit="ns")
                command, count, sending = 0, 0, None
            elif count == 8:
                self.heard.append(command)
                sending = 0 if command == 0x33 else None
                command, count = 0, 0


def crc8_maxim(data):
    """The checksum of 1-Wire devices, calculated bit by bit."""
    crc = 0
    for byte in data:
        for i in range(8):
            mix = (crc ^ byte >> i) & 1
            crc = crc >> 1 ^ (0x8C if mix else 0)
    return crc


# ======== CAN ========
class CanError(Exception):
    """This message is broken."""


def crc15(bits):
    """The CAN checksum as the standard writes it: most significant bit first."""
    crc = 0
    for b in bits:
        top = crc >> 14 & 1
        crc = crc << 1 & 0x7FFF
        if top ^ b:
            crc ^= 0x4599
    return crc


class CanNode:
    """Listens to the bus, checks everything, and acknowledges good messages."""

    def __init__(self, chip, bit_ns, pin=4, acknowledge=True):
        self.chip, self.bit, self.pin, self.acknowledge = chip, bit_ns, pin, acknowledge
        self.messages = []                                 # (identifier, extended, data)
        self.errors = []

    async def serve(self):
        while True:
            try:
                await self._message()
            except CanError as e:
                self.errors.append(str(e))
                # Tell everybody: six 0 bits, which are never allowed inside a message.
                self.chip.drive_uio(self.pin, 0)
                await Timer(6 * self.bit, unit="ns")
                self.chip.drive_uio(self.pin, None)
            # Wait for 11 quiet bits.
            quiet = 0
            while quiet < 11:
                await Timer(self.bit, unit="ns")
                quiet = quiet + 1 if self.chip.uio(self.pin) else 0

    async def _message(self):
        chip = self.chip
        while chip.uio(self.pin):
            await ValueChange(chip.dut.pad)
        await Timer(self.bit * 3 // 4, unit="ns")          # look at 75 % of every bit
        run, last = 0, None

        async def raw():
            level = chip.uio(self.pin)
            await Timer(self.bit, unit="ns")
            return level

        async def bit():
            """One bit without the stuff bits."""
            nonlocal run, last
            if run == 5:
                stuff = await raw()
                if stuff == last:
                    raise CanError("stuff")
                run, last = 1, stuff
            level = await raw()
            run, last = (run + 1, last) if level == last else (1, level)
            return level

        async def bits(count):
            return [await bit() for _ in range(count)]

        def number(b):
            return int("".join(map(str, b)) or "0", 2)

        head = await bits(14)                              # start, 11 id, RTR or SRR, IDE
        extended = head[13] == 1
        head += await bits(18 + 3 if extended else 1)
        identifier = number(head[1:12])
        if extended:
            identifier = identifier << 18 | number(head[14:32])
        length = await bits(4)
        if number(length) > 8:
            raise CanError("length")
        data = await bits(8 * number(length))
        expected = crc15(head + length + data)
        check = number(await bits(15))
        if run == 5 and await raw() == last:               # a stuff bit after the last bit
            raise CanError("stuff")
        if chip.uio(self.pin) != 1:
            raise CanError("delimiter")
        good = check == expected
        await Timer(self.bit // 4, unit="ns")              # now the ACK slot begins
        if good and self.acknowledge:
            chip.drive_uio(self.pin, 0)
        await Timer(self.bit, unit="ns")
        chip.drive_uio(self.pin, None)
        await Timer(self.bit, unit="ns")
        if not good:
            raise CanError("checksum")
        self.messages.append((identifier, extended,
                              [number(data[i:i + 8]) for i in range(0, len(data), 8)]))


async def disturb_can(chip, bit_ns, number, pin=4):
    """Another node pulls the wire low during bit "number" after the start bit."""
    while chip.uio(pin):
        await FallingEdge(chip.dut.clk)
    await Timer(bit_ns * number, unit="ns")
    chip.drive_uio(pin, 0)
    await Timer(bit_ns * 3, unit="ns")
    chip.drive_uio(pin, None)
