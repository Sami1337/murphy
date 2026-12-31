# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""murphy_protocols: what to put into the queue of each example program.

The programs in programs/ expect their data in a certain form, which is written at the
top of every .asm file. These functions make that form, so nobody has to count bits by
hand. This file uses only simple Python, so it also runs under MicroPython.
"""


# ---- spi_controller.asm ----
def spi_words(data):
    """One transfer: CS stays low from the first to the last byte."""
    return [b | (i == len(data) - 1) << 8 for i, b in enumerate(data)]


# ---- i2c_controller.asm ----
I2C_START, I2C_STOP, I2C_HANG = 0x200, 0x400, 0x200


def i2c_write(address, data, stop=True):
    """Write bytes to a 7-bit address."""
    words = [I2C_START | address << 2 | 1] + [b << 1 | 1 for b in data]
    if stop:
        words[-1] |= I2C_STOP
    return words


def i2c_read(address, count, stop=True):
    """Read bytes. The chip gives an ACK for every byte except the last one."""
    words = [I2C_START | address << 2 | 3] + [0x1FE] * (count - 1) + [0x1FF]
    if stop:
        words[-1] |= I2C_STOP
    return words


def i2c_answer(word):
    """What came back for one word: (byte on the wire, was there an ACK)."""
    return word >> 1 & 0xFF, not word & 1


# ---- jtag.asm ----
def jtag_words(tms, tdi):
    """tms and tdi are lists of bits, one for each clock pulse. Missing pulses at the end
    of the last word are filled with TMS 0 and TDI 0, so end in a state that stays there."""
    words = []
    for i in range(0, len(tms), 8):
        word = 0
        for k, (m, d) in enumerate(zip(tms[i:i + 8], tdi[i:i + 8])):
            word |= m << 2 * k | d << 2 * k + 1
        words.append(word)
    return words


def jtag_tdo(words, count):
    """The TDO bits from the words that came back."""
    return [words[i // 8] >> i % 8 & 1 for i in range(count)]


# ---- onewire.asm ----
ONEWIRE_RESET, ONEWIRE_READ, ONEWIRE_NOBODY = 0x100, 0xFF, 0x80


# ---- can_tx.asm ----
def can_words(identifier, data, extended=False):
    """A CAN data frame with 0 to 8 bytes. extended=True uses a 29-bit identifier."""
    def bits(value, count):
        return [value >> i & 1 for i in range(count - 1, -1, -1)]

    if extended:
        frame = [0] + bits(identifier >> 18, 11) + [1, 1] + bits(identifier, 18) + [0, 0, 0]
    else:
        frame = [0] + bits(identifier, 11) + [0, 0, 0]
    frame += bits(len(data), 4)
    for byte in data:
        frame += bits(byte, 8)
    words = []
    for i in range(0, len(frame), 15):
        part = frame[i:i + 15] + [1]                  # the marker
        part += [0] * (16 - len(part))
        words.append(sum(b << 15 - k for k, b in enumerate(part)))
    return words + [0]


CAN_OK, CAN_NO_ACK, CAN_LOST = 5, 7, 8            # 0 to 4 and 6: another node saw an error
