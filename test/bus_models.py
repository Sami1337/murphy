# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""The outside world: devices that talk to the chip, and decoders that read waves.

Everything here follows the protocol rules, not the programs of the chip. A test
is only worth something if the two sides were written separately.
"""

from cocotb.triggers import Timer, ValueChange

from harness import level_at, now


# ======== UART ========
def decode_uart(changes, bit_ns, bits=8, end=None):
    """Read characters from a recorded line. Returns (time of start bit, value, stop ok)."""
    out = []
    free_from = changes[0][0]
    for time, value in changes:
        if value == 0 and time >= free_from and (not out or time != out[-1][0]):
            if end is not None and time + (bits + 1.5) * bit_ns > end:
                break
            word = 0
            for i in range(bits):
                word |= level_at(changes, time + (i + 1.5) * bit_ns) << i
            stop = level_at(changes, time + (bits + 1.5) * bit_ns)
            out.append((time, word, stop == 1))
            free_from = time + (bits + 1.5) * bit_ns
    return out


async def uart_send(chip, ui_bit, value, bit_ns, bits=8, stop=1):
    """Send one character into a ui pin."""
    chip.drive_ui(ui_bit, 0)
    await Timer(round(bit_ns), unit="ns")
    for i in range(bits):
        chip.drive_ui(ui_bit, value >> i & 1)
        await Timer(round(bit_ns), unit="ns")
    chip.drive_ui(ui_bit, stop)
    await Timer(round(bit_ns), unit="ns")
    chip.drive_ui(ui_bit, 1)


# ======== SPI ========
class SpiDevice:
    """An SPI target. It gives the words of "answers" and stores what it hears."""

    def __init__(self, chip, cpol, cpha, answers, bits=8, delay_ns=15, cs=0, mosi=1, miso=2, sck=3):
        self.chip, self.cpol, self.cpha = chip, cpol, cpha
        self.answers, self.bits, self.delay = list(answers), bits, delay_ns
        self.cs, self.mosi, self.miso, self.sck = cs, mosi, miso, sck
        self.frames = []              # one list of words for each CS low phase
        self.left_over = []           # bits of a word that never got complete

    async def serve(self):
        """Run for ever. Start it with cocotb.start_soon."""
        pad = self.chip.dut.pad
        old_cs, old_sck = self.chip.uio(self.cs), self.chip.uio(self.sck)
        shift_in, count, sent = 0, 0, 0          # sent = words that are completely done

        def show_bit():
            """Put bit number "count" of the current answer on MISO."""
            word = self.answers[sent] if sent < len(self.answers) else 0
            self.chip.drive_uio(self.miso, word >> (self.bits - 1 - count) & 1)

        while True:
            await ValueChange(pad)
            cs, sck = self.chip.uio(self.cs), self.chip.uio(self.sck)
            if cs != old_cs:
                old_cs, old_sck = cs, sck
                if cs == 0:
                    self.frames.append([])
                    shift_in, count = 0, 0
                    if self.cpha == 0:
                        show_bit()
                else:
                    if count:
                        self.left_over.append(count)
                    self.chip.drive_uio(self.miso, None)
                continue
            if sck == old_sck or cs == 1:
                old_sck = sck
                continue
            old_sck = sck
            leading = sck != self.cpol
            if leading == (self.cpha == 0):            # the edge where data is taken
                shift_in = shift_in << 1 | self.chip.uio(self.mosi)
                count += 1
                if count == self.bits:
                    self.frames[-1].append(shift_in)
                    shift_in, count, sent = 0, 0, sent + 1
            else:                                      # the edge where data changes
                await Timer(self.delay, unit="ns")
                show_bit()


class SpiController:
    """An SPI controller in mode 0. setup_ns: CS is low this long before the first edge."""

    def __init__(self, chip, half_ns, setup_ns=240, cs=0, mosi=1, miso=2, sck=3):
        self.chip, self.half, self.setup = chip, half_ns, setup_ns
        self.cs, self.mosi, self.miso, self.sck = cs, mosi, miso, sck
        chip.drive_uio(cs, 1)
        chip.drive_uio(sck, 0)
        chip.drive_uio(mosi, 0)

    async def transfer(self, words, bits=8, stop_after=None):
        """Send words and return what came back. "stop_after" ends CS after so many bits."""
        chip, half = self.chip, self.half
        left = stop_after if stop_after is not None else bits * len(words)
        out = []
        chip.drive_uio(self.cs, 0)
        if self.setup > half:
            await Timer(self.setup - half, unit="ns")
        for word in words:
            got = 0
            for i in range(bits - 1, -1, -1):
                if left == 0:
                    break
                left -= 1
                chip.drive_uio(self.mosi, word >> i & 1)
                await Timer(half, unit="ns")
                got = got << 1 | chip.uio(self.miso)
                chip.drive_uio(self.sck, 1)
                await Timer(half, unit="ns")
                chip.drive_uio(self.sck, 0)
            else:
                out.append(got)
        await Timer(half, unit="ns")
        chip.drive_uio(self.cs, 1)
        await Timer(2 * half, unit="ns")
        return out


# ======== I2C ========
class BusHang(Exception):
    """The clock line stayed low for too long."""


class I2cController:
    """An I2C controller with open drain outputs. It accepts clock stretching."""

    def __init__(self, chip, low_ns=1300, high_ns=600, sda=7, scl=6, timeout_ns=200_000):
        self.chip, self.low, self.high = chip, low_ns, high_ns
        self.sda, self.scl, self.timeout = sda, scl, timeout_ns
        self.stretched = 0            # the longest time that a target held the clock
        self.look_at_clock = True     # False: like a bad driver that never checks SCL

    def _set(self, line, value):
        self.chip.drive_uio(line, None if value else 0)

    async def _clock_up(self):
        self._set(self.scl, 1)
        await Timer(1, unit="ns")     # give the wire a moment to follow
        begin = now()
        while self.look_at_clock and self.chip.uio(self.scl) == 0:
            await Timer(10, unit="ns")
            if now() - begin > self.timeout:
                raise BusHang("SCL is stuck low")
        self.stretched = max(self.stretched, now() - begin)

    async def start(self):
        """START or repeated START."""
        await Timer(self.low / 2, unit="ns")
        self._set(self.sda, 1)
        await Timer(self.low / 2, unit="ns")
        await self._clock_up()
        await Timer(self.high, unit="ns")
        self._set(self.sda, 0)
        await Timer(self.high, unit="ns")
        self._set(self.scl, 0)

    async def stop(self):
        await Timer(self.low / 2, unit="ns")
        self._set(self.sda, 0)
        await Timer(self.low / 2, unit="ns")
        await self._clock_up()
        await Timer(self.high, unit="ns")
        self._set(self.sda, 1)
        await Timer(self.low, unit="ns")

    async def bit(self, value):
        """One clock pulse. Returns what is on the wire at the end of the high phase."""
        await Timer(self.low / 4, unit="ns")
        self._set(self.sda, value)
        await Timer(self.low * 3 / 4, unit="ns")
        await self._clock_up()
        await Timer(self.high, unit="ns")
        got = self.chip.uio(self.sda)
        self._set(self.scl, 0)
        return got

    async def write_byte(self, value):
        """Returns True if the target gave an ACK."""
        for i in range(7, -1, -1):
            await self.bit(value >> i & 1)
        return await self.bit(1) == 0

    async def read_byte(self, ack):
        value = 0
        for _ in range(8):
            value = value << 1 | await self.bit(1)
        await self.bit(0 if ack else 1)
        return value


class I2cDevice:
    """An I2C target with 256 bytes of memory, like a small EEPROM. The first byte of a
    write is the memory address. It can hold the clock low for a random time.
    A real device needs some time after SCL falls before it changes SDA: delay_ns."""

    def __init__(self, chip, address, rnd=None, stretch_ns=0, delay_ns=300, sda=7, scl=6):
        self.chip, self.address, self.rnd, self.delay = chip, address, rnd, delay_ns
        self.stretch, self.sda, self.scl = stretch_ns, sda, scl
        self.memory = [0] * 256
        self.pointer = 0
        self.dead = False                      # True: hold the clock low for ever

    def _set(self, line, value):
        self.chip.drive_uio(line, None if value else 0)

    async def serve(self):
        """Run for ever. Start it with cocotb.start_soon."""
        chip = self.chip
        sda, scl = chip.uio(self.sda), chip.uio(self.scl)
        phase, count, shift, reading, first = "idle", 0, 0, False, True
        while True:
            await ValueChange(chip.dut.pad)
            new_sda, new_scl = chip.uio(self.sda), chip.uio(self.scl)
            if new_scl and scl and new_sda != sda:             # START or STOP
                phase, count, shift = ("idle" if new_sda else "address"), 0, 0
                sda, scl = new_sda, new_scl
                self._set(self.sda, 1)
                continue
            rise, fall = new_scl and not scl, scl and not new_scl
            sda, scl = new_sda, new_scl
            if phase == "idle":
                continue
            if rise:
                if phase in ("address", "write"):
                    shift, count = shift << 1 | sda, count + 1
                elif phase == "read":
                    count += 1
                elif phase == "answer" and sda == 1:           # NACK: the reader has enough
                    phase = "idle"
            if fall:
                if self.dead:
                    self._set(self.scl, 0)
                    continue
                await Timer(self.delay, unit="ns")
                sda = chip.uio(self.sda)
                if phase in ("address", "write") and count == 8:
                    if phase == "address":
                        if shift >> 1 != self.address:
                            phase = "idle"
                            continue
                        reading, first = bool(shift & 1), True
                    elif first:
                        self.pointer, first = shift, False
                    else:
                        self.memory[self.pointer] = shift
                        self.pointer = self.pointer + 1 & 255
                    phase, count, shift = "ack", 0, 0
                    self._set(self.sda, 0)
                elif phase == "ack":
                    phase = "read" if reading else "write"
                    self._set(self.sda, 1)
                    if reading:
                        self._set(self.sda, self.memory[self.pointer] >> 7)
                elif phase == "read" and count == 8:
                    self.pointer = self.pointer + 1 & 255
                    phase, count = "answer", 0
                    self._set(self.sda, 1)
                elif phase == "read":
                    self._set(self.sda, self.memory[self.pointer] >> (7 - count) & 1)
                elif phase == "answer":                        # ACK: one more byte
                    phase = "read"
                    self._set(self.sda, self.memory[self.pointer] >> 7)
                if self.stretch and self.rnd.random() < 0.2:
                    self._set(self.scl, 0)
                    await Timer(self.rnd.randint(1, self.stretch), unit="ns")
                    self._set(self.scl, 1)


# Shortest allowed times in ns, from the I2C specification (NXP UM10204, table of the
# SDA and SCL timing): standard mode (100 kHz) and fast mode (400 kHz).
I2C_LIMITS = {
    100: dict(low=4700, high=4000, setup_start=4700, hold_start=4000, setup_data=250,
              setup_stop=4000, bus_free=4700),
    400: dict(low=1300, high=600, setup_start=600, hold_start=600, setup_data=100,
              setup_stop=600, bus_free=1300)}


def check_i2c_timing(sda, scl, mode):
    """Compare a recorded bus with the limits. Returns the shortest time of each kind."""
    limits = I2C_LIMITS[mode]
    shortest = {}

    def measure(kind, time):
        shortest[kind] = min(time, shortest.get(kind, time))
        assert time >= limits[kind], "%s is %d ns, the standard wants %d ns" % (
            kind, time, limits[kind])

    events = sorted([(t, 1, "scl", v) for t, v in scl[1:]] + [(t, 0, "sda", v) for t, v in sda[1:]])
    clock = scl[0][1]
    rise = fall = data = start = stop = None
    for time, _, line, value in events:
        if line == "sda":
            if clock and value == 0:
                if stop is not None:
                    measure("bus_free", time - stop)
                elif rise is not None:
                    measure("setup_start", time - rise)
                start, stop = time, None
            elif clock:
                measure("setup_stop", time - rise)
                stop = time
            data = time
        else:
            clock = value
            if value:
                if fall is not None:
                    measure("low", time - fall)
                if data is not None and (fall is None or data > fall):
                    measure("setup_data", time - data)
                rise = time
            else:
                if start is not None and (rise is None or start > rise):
                    measure("hold_start", time - start)
                elif rise is not None:
                    measure("high", time - rise)
                fall = time
    return shortest


def decode_i2c(sda, scl, min_setup=0):
    """Read a recorded bus. Returns "S", "P" and (byte, acked). Checks the timing rules."""
    events = sorted([(t, 1, "scl", v) for t, v in scl[1:]] + [(t, 0, "sda", v) for t, v in sda[1:]])
    d, c = sda[0][1], scl[0][1]
    out, bits, last_sda = [], None, 0
    for time, _, line, value in events:
        if line == "sda":
            d, last_sda = value, time
            if c == 1:                                  # SDA moves while SCL is high
                out.append("P" if value else "S")
                bits = None if value else []
        else:
            c = value
            if value == 1:
                assert last_sda == 0 or time - last_sda >= min_setup, \
                    "SDA changed only %d ns before SCL at %d ns" % (time - last_sda, time)
                if bits is not None:
                    bits.append(d)
            elif bits is not None and len(bits) == 9:
                out.append((int("".join(map(str, bits[:8])), 2), bits[8] == 0))
                bits = []
    return out
