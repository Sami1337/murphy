# Copyright (c) 2026 Sami Maitah
# SPDX-License-Identifier: Apache-2.0
"""murphy_model: the whole chip in Python, clock by clock.

It was written from docs/ISA.md, not from the Verilog. The tests in test_lockstep.py run
random programs on both and compare them in every clock. If the two disagree, one of
them is wrong, and the document decides which.

Lane is one lane. Chip is everything: four lanes, the host port and the pins.

Where possible the model works in another way than the hardware. The hardware counts
down. The model writes down the moment when something ends. Two different ways rarely
contain the same mistake.
"""

import murphy_host as mh

MASK = 0xFFFF
SYS, PIN, OUT, IN, WAIT, JMP, JB, SET, MOV, PULL, PUSH = range(11)


class Slot:
    """One fault order."""

    def __init__(self):
        self.armed, self.action, self.mode, self.site = 0, 0, 0, 0
        self.when, self.length, self.count = 0, 0, 0

    def write_ctl(self, value):
        self.armed, self.action = value >> 15, value >> 12 & 3
        self.mode, self.site = value >> 10 & 3, value >> 8 & 3
        self.count = 0

    def read_ctl(self):
        return self.armed << 15 | self.action << 12 | self.mode << 10 | self.site << 8

    def listens(self, site):
        return bool(self.armed and self.site and self.site == site)

    def event(self, random_number):
        """An event of our label happened. Returns True if it must go wrong."""
        if self.mode == mh.RANDOM:
            hit = random_number < self.when
            self.count = self.count + 1 & MASK
            return hit
        hit = self.count == self.when
        if not hit:
            self.count = self.count + 1 & MASK
        elif self.mode == mh.ONCE:
            self.armed = 0
        elif self.mode == mh.EVERY:
            self.count = 0
        return hit


class Lane:
    """One lane. Call clock() once for every clock edge."""

    def __init__(self):
        self.t = 0                                   # number of the current clock
        self.mem = [0] * 64
        self.period, self.pins, self.width = 0, [0, 0, 0, 0], 8
        self.pins_raw = [0, 0]                       # PINS_A and PINS_B as the host wrote them
        self.trap = [0, 0]
        self.wdog, self.poly = 0, 0
        self.slots = [Slot(), Slot()]
        self.hits, self.log, self.random = 0, 0, 1
        self.to_program, self.to_host = [], []
        self.warnings = 0
        self.old_pins = [[1, 1, 1, 1], [1, 1, 1, 1]]  # one and two clocks ago
        self.mark = False
        self.seen = {}                               # what happened, for the test's coverage
        self._stop()
        self.loaded_at = 0

    def _stop(self):
        """The state of a stopped lane."""
        self.pc = self.x = self.y = self.osr = self.isr = self.crc = 0
        self.crc_on = self.bit = 0
        self.val, self.drv = [1, 1, 1, 1], [0, 0, 0, 0]
        self.new = True                              # the current instruction just began
        self.tick_waits, self.tick_came_at = False, None
        self.loaded, self.loaded_at = self.period, self.t + 1
        self.jump_to = None
        self.waited_ticks = 0
        self.frozen_until = None                     # a clock number, or "host"
        self.counted = False                         # this instruction had its event
        self.kept = (False, False, None)             # flip, drop, slot of a kept glitch
        self.stands_still = False                    # frozen in the clock that just ended
        self.glitch = None                           # (pin, first clock, last clock)

    def note(self, what):
        self.seen[what] = self.seen.get(what, 0) + 1

    # ---- things that can be seen from outside in the current clock ----
    def time_left(self):
        return max(0, self.loaded - (self.t - self.loaded_at))

    def is_frozen(self):
        return self.frozen_until == "host" or \
            (self.frozen_until is not None and self.t < self.frozen_until)

    def levels(self, places):
        """The four program pins, read from the 16 places."""
        return [(places >> (p & 15) & 1) ^ (p >> 5 & 1) for p in self.pins]

    def glitch_mask(self):
        if self.glitch and self.glitch[1] <= self.t <= self.glitch[2]:
            return 1 << self.glitch[0]
        return 0

    def drives(self):
        """What this lane does to the 16 places: (places it drives, places it drives low)."""
        drv = low = 0
        for i, p in enumerate(self.pins):
            value = self.val[i] ^ (self.glitch_mask() >> i & 1)
            if p >> 4 & 1:                           # open drain
                on, level = not value, 0
            else:
                on, level = self.drv[i], value ^ (p >> 5 & 1)
            if on:
                drv |= 1 << (p & 15)
                low |= (1 - level) << (p & 15)
        return drv, low

    def irq(self):
        return bool(self.to_host or self.warnings)

    def read(self, number, run):
        """What the host reads. Numbers from 64 up are the program memory. The memory always
        shows the word at pc, and in a stopped lane pc follows the address of the host."""
        if number >= 64:
            return self.mem[self.pc]
        if number == mh.STATUS:                      # Chip adds the bit FROZEN
            return self.warnings | bool(run) << 8 | len(self.to_program) << 4 | len(self.to_host)
        slot = self.slots[(number - mh.F0_CTL) // 3] if mh.F0_CTL <= number <= mh.F1_LEN else None
        if slot:
            return [slot.read_ctl(), slot.when, slot.length][(number - mh.F0_CTL) % 3]
        return {mh.QUEUE: self.to_host[0] if self.to_host else 0, mh.PERIOD: self.period,
                mh.PINS_A: self.pins_raw[0], mh.PINS_B: self.pins_raw[1], mh.WIDTH: self.width,
                mh.TRAP0: self.trap[0], mh.TRAP1: self.trap[1], mh.WDOG: self.wdog,
                mh.POLY: self.poly, mh.HITS: self.hits, mh.LOG: self.log, mh.PC: self.pc,
                mh.SEED: self.random, mh.X: self.x, mh.Y: self.y, mh.OSR: self.osr,
                mh.ISR: self.isr, mh.CRC: self.crc}.get(number, 0)

    # ---- one clock ----
    def clock(self, run, places, writes=(), host_took_word=False, start=0):
        """writes: list of (number, value) for registers, number + 64 for the program.
        start: the value of pc while the lane is stopped."""
        pins = self.levels(places)
        pushed, popped, new_period = None, False, None
        warnings, hit = 0, False
        was_full = len(self.to_program) == 8
        was_empty = not self.to_host

        if not run:
            self._stop()
            self.pc = start
        else:
            pushed, popped, new_period, warnings, hit = self._run(pins)

        self.old_pins = [pins, self.old_pins[0]]
        self.mark = hit

        # The host acts at the end of the clock.
        clear = flush_rx = flush_tx = 0
        for number, value in writes:
            if number == mh.STATUS:
                clear, flush_rx, flush_tx = value & mh.WARNINGS, value & 1, value >> 4 & 1
            elif number == mh.QUEUE:
                if was_full:
                    warnings |= mh.OVER
                else:
                    self.to_program.append(value)
            else:
                if number == mh.PERIOD:
                    new_period = None
                self._write(number, value)
        self.warnings = self.warnings & ~clear | warnings
        if popped:
            self.to_program.pop(0)
        if host_took_word and not was_empty:
            self.to_host.pop(0)
        if pushed is not None:
            self.to_host.append(pushed)
        if flush_rx:
            self.to_host = []
        if flush_tx:
            self.to_program = []
        if new_period is not None:
            self.period = new_period
        self.t += 1

    def _write(self, number, value):
        if number >= 64:
            self.mem[number - 64] = value
        elif number == mh.PERIOD:
            self.period = value
        elif number in (mh.PINS_A, mh.PINS_B):
            i = 0 if number == mh.PINS_A else 2
            self.pins[i], self.pins[i + 1] = value & 0x3F, value >> 8 & 0x3F
            self.pins_raw[i // 2] = value
        elif number == mh.WIDTH:
            self.width = value & 15
        elif number in (mh.TRAP0, mh.TRAP1):
            self.trap[number - mh.TRAP0] = value
        elif number == mh.WDOG:
            self.wdog = value
        elif number == mh.POLY:
            self.poly = value
        elif mh.F0_CTL <= number <= mh.F1_LEN:
            slot, what = self.slots[(number - mh.F0_CTL) // 3], (number - mh.F0_CTL) % 3
            if what == 0:
                slot.write_ctl(value)
                if self.frozen_until == "host":
                    self.frozen_until = None
            elif what == 1:
                slot.when = value
            else:
                slot.length = value
        elif number == mh.HITS:
            self.hits = self.log = 0
        elif number == mh.SEED:
            self.random = value or 1

    def _load_timer(self, value):
        self.loaded, self.loaded_at = value, self.t + 1

    def _run(self, pins):
        """The program does one clock. Returns what the queues and warnings need."""
        word = self.mem[self.pc]
        op, t_flag = word >> 12, word >> 11 & 1
        arg = word & 0x7FF
        warnings, hit, frozen = 0, False, self.is_frozen()
        jumping = self.jump_to
        legal = op <= PUSH and not (op == SYS and arg & 7 > 4)
        main = arg >> 2 & 3

        # May the instruction run?
        tick_ok = not t_flag or self.tick_waits
        level_ok = op != WAIT or pins[main] == (arg & 1)
        queue_ok = not (op == PULL and not self.to_program) and \
            not (op == PUSH and len(self.to_host) == 8 and not arg & 1)
        ready = jumping is None and legal and tick_ok and level_ok and queue_ok
        if jumping is None and not legal:
            warnings |= mh.ILLEGAL
            self.note("illegal word")
        if jumping is None and self.new and t_flag and self.tick_waits \
                and self.tick_came_at != self.t - 1:
            warnings |= mh.LATE
            self.note("late")

        # Faults: the first ready clock of a labelled instruction is an event.
        flip = drop = False
        glitch_slot = None
        site = arg >> 9 & 3 if op <= WAIT else 0
        starts_freeze = False
        if ready and site and not frozen and not self.counted:
            listeners = [s.listens(site) for s in self.slots]
            uses_random = any(li and s.mode == mh.RANDOM for li, s in zip(listeners, self.slots))
            numbers = (self.random, int("{:016b}".format(self.random)[::-1], 2))
            results = []
            for i, s in enumerate(self.slots):
                before = s.count
                wrong = listeners[i] and s.event(numbers[i])
                results.append((wrong, before))
            if uses_random:
                self.random = mh.next_random(self.random)
            bad = [i for i in (0, 1) if results[i][0]]
            if bad:
                hit = True
                if self.hits < MASK:
                    self.hits += 1
                self.log = results[bad[0]][1]
            actions = {i: self.slots[i].action for i in bad}
            for i in bad:
                self.note("fault: action %d on op %d" % (actions[i], op))
                self.note("fault: slot %d mode %d" % (i, self.slots[i].mode))
            if len(bad) == 2:
                self.note("two faults: %d and %d" % (actions[0], actions[1]))
            flip = mh.FLIP in actions.values()
            drop = mh.DROP in actions.values()
            glitches = [i for i in bad if actions[i] == mh.GLITCH]
            glitch_slot = glitches[0] if glitches else None
            stretches = [i for i in bad if actions[i] == mh.STRETCH]
            if stretches:
                starts_freeze = True
                clocks = mh.len_to_clocks(self.slots[stretches[0]].length)
                self.frozen_until = self.t + clocks if clocks else "host"
                self.counted = True
                self.kept = (flip, drop, glitch_slot)
        elif self.counted:
            flip, drop, glitch_slot = self.kept

        stand_still = self.stands_still = frozen or starts_freeze
        runs = ready and not stand_still
        jumps = jumping is not None and not stand_still

        # Watch the pins for traps. The new wish replaces an old one.
        one, two = self.old_pins
        wish = None
        for t in reversed(self.trap):
            pin, edge = t >> 12 & 3, t >> 14 & 1
            second, level = t >> 8 & 3, t >> 10 & 1
            if t >> 15 and two[pin] == 1 - edge and one[pin] == edge and \
                    (not t >> 11 & 1 or one[second] == level == pins[second]):
                wish = t & 63
                self.note("trap %d" % self.trap.index(t))
                if frozen:
                    self.note("trap while frozen")

        # The bit clock.
        ticks = not stand_still and self.time_left() <= 1

        # The watchdog.
        waits = op == WAIT and jumping is None and tick_ok and not level_ok
        limit = self.wdog & 0x3FF
        if waits and limit and self.waited_ticks >> 4 == limit:
            warnings |= mh.HANG
            self.note("watchdog")
            if wish is None:
                wish = self.wdog >> 10
            self.waited_ticks = 0
        elif waits:
            self.waited_ticks = self.waited_ticks + ticks & 0x3FFF
        else:
            self.waited_ticks = 0

        pushed, popped, new_period, resync = None, False, None, None
        address = self.pc
        if stand_still:
            self.loaded_at += 1                      # time stands still
        if jumps:
            address = jumping
        elif runs:
            address, pushed, popped, new_period, resync, lost = \
                self._execute(op, arg, main, pins, flip, drop)
            warnings |= lost
            has_pin = op in (PIN, IN, WAIT) or op == OUT and not arg & 1
            if glitch_slot is not None and has_pin:
                length = self.slots[glitch_slot].length
                begin = self.t + 1 + (length >> 8)
                self.glitch = (main, begin, begin + (length & 255) - 1)
        moved = runs or jumps

        if not stand_still:
            if resync is not None:
                self.tick_waits, self.tick_came_at = False, None
                self._load_timer(resync)
            else:
                if runs and t_flag:
                    self.tick_waits = False
                if ticks:
                    self.tick_waits, self.tick_came_at = True, self.t
                    self._load_timer(self.period)
        elif self.tick_came_at is not None:
            self.tick_came_at += 1
        if wish is not None:
            self.jump_to = wish
        elif jumps:
            self.jump_to = None
        if moved:
            self.counted = False
        self.new = moved
        self.pc = address & 63
        return pushed, popped, new_period, warnings, hit

    def _set_pin(self, pin, action, flip=False):
        if action == 2:
            value, drive = 1, 0
        else:
            value, drive = (action if action < 2 else 1 - self.val[pin]), 1
        if flip:
            value, drive = 1 - value, 1
        return value, drive

    def _checksum(self, bit):
        if self.crc_on:
            feedback = (self.crc ^ bit) & 1
            self.crc = self.crc >> 1 ^ (self.poly if feedback else 0)

    def _execute(self, op, arg, main, pins, flip, drop):
        """Do one instruction. Returns (next address, pushed, popped, period, resync, lost)."""
        self.note("op %d" % op)
        following = self.pc + 1
        pushed, popped, new_period, resync, lost = None, False, None, None, 0
        top = (self.width - 1) & 15
        changes = []                                 # (pin, value, drive)

        if op in (PIN, OUT, IN) and arg >> 8 & 1:
            side = arg >> 6 & 3
            side_change = (side,) + self._set_pin(side, arg >> 4 & 3)
        else:
            side_change = None

        if op == SYS:
            what = arg & 7
            self.note("sys %d" % what)
            if what == 1:
                resync = self.period
            elif what == 2:
                resync = self.period >> 1
            elif what in (3, 4):
                self.crc_on = int(what == 3)
        elif op == PIN:
            if not drop:
                changes.append((main,) + self._set_pin(main, arg & 3, flip))
        elif op == OUT:
            if arg >> 1 & 1:
                self.bit, self.osr = self.osr >> top & 1, self.osr << 1 & MASK
            else:
                self.bit, self.osr = self.osr & 1, self.osr >> 1
            self._checksum(self.bit)
            if not drop and not arg & 1:
                changes.append((main, self.bit ^ flip, 1))
        elif op == IN:
            if not drop:
                self.bit = pins[main] ^ flip
                self._checksum(self.bit)
                if arg >> 1 & 1:
                    self.isr = (self.isr << 1 | self.bit) & MASK
                else:
                    self.isr = self.isr >> 1 | self.bit << top
        elif op == JMP:
            number, inverted = arg >> 7 & 15, arg >> 6 & 1
            if number == 2:
                self.x = self.x - 1 & MASK
            if number == 3:
                self.y = self.y - 1 & MASK
            true = [True, self.bit, self.x != 0, self.y != 0, self.x == 0, self.y == 0,
                    self.isr == self.y, self.x == self.y, not self.to_program,
                    len(self.to_host) == 8, self.tick_waits, self.crc == 0, *pins][number]
            self.note("condition %d %s" % (number, bool(true)))
            if bool(true) != bool(inverted):
                following = arg & 63
        elif op == JB:
            if self.y >> (arg >> 7 & 15) & 1 == arg >> 6 & 1:
                following = arg & 63
        elif op == SET:
            if arg >> 8 & 1:
                self.y = arg & 255
            else:
                self.x = arg & 255
        elif op == MOV:
            following, new_period = self._calculate(arg, pins, following)
        elif op == PULL:
            self.osr, popped = self.to_program[0], True
        elif op == PUSH:
            if len(self.to_host) < 8:
                pushed = self.isr
            else:
                lost = mh.LOST
            self.isr = 0

        if side_change:                              # the side action has the last word
            changes.append(side_change)
        for pin, value, drive in changes:
            self.val[pin], self.drv[pin] = int(value), drive
        return following, pushed, popped, new_period, resync, lost

    def _calculate(self, arg, pins, following):
        def number(bits):
            return sum(b << i for i, b in enumerate(bits))

        target, source = arg >> 3 & 7, arg & 7
        self.note("mov: calculation %d" % (arg >> 6 & 7))
        self.note("mov: target %d" % target)
        self.note("mov: source %d" % source)
        old = [self.x, self.y, self.osr, self.isr, self.pc, number(self.val),
               self.period, self.crc][target]
        b = [self.x, self.y, self.osr, self.isr, 0, number(pins),
             self.time_left(), self.crc][source]
        value = [b, ~b, old + b, old - b, old & b, old | b, old ^ b,
                 b >> 8 | b << 8][arg >> 6 & 7] & MASK
        new_period = None
        if target == 0:
            self.x = value
        elif target == 1:
            self.y = value
        elif target == 2:
            self.osr = value
        elif target == 3:
            self.isr = value
        elif target == 4:
            following = value
        elif target == 5:
            self.val = [value >> i & 1 if self.drv[i] else 1 for i in range(4)]
        elif target == 6:
            new_period = value
        else:
            self.crc = value
        return following, new_period


class Port:
    """The host port: SPI mode 0, first the address word, then data words."""

    def __init__(self):
        self.old_sck = self.bits = self.shift = self.out = 0
        self.open, self.is_write = False, False      # open: the address word is complete
        self.address = 0
        self.real = False                            # the word on its way is from a queue
        self.write, self.taken = None, False         # what the lanes see in this clock

    def _next(self):
        """The address after this one. The queue of a lane stays where it is."""
        if self.address & 0x27F == 0:
            return self.address
        return self.address & ~63 | self.address + 1 & 63

    def asks(self):
        """True while the host may want to see the first bit of a word."""
        return self.open and not self.is_write and self.bits == 0

    def clock(self, cs, sck, mosi, word, real):
        """word: what the addressed register held one clock ago. real: its queue had a word."""
        shift_out = self.old_sck and not sck
        load = shift_out and self.asks()
        rise = sck and not self.old_sck
        self.old_sck = sck
        if self.write is not None:
            self.address = self._next()
        self.write, self.taken = None, False
        if cs:
            self.bits, self.open, self.out = 0, False, 0
        elif rise:
            self.taken = self.asks() and self.real   # a 0 from an empty queue takes nothing
            self.shift = (self.shift << 1 | mosi) & MASK
            self.bits = self.bits + 1 & 15
            if self.bits == 0:                       # a word is complete
                if not self.open:
                    self.open, self.is_write = True, bool(self.shift >> 15)
                    self.address = self.shift & 0x3FF
                elif self.is_write:
                    self.write = self.shift
                else:
                    self.address = self._next()
        elif load:
            self.out, self.real = word, real
        elif shift_out:
            self.out = self.out << 1 & MASK


class Chip:
    """The complete chip. clock() takes the levels of all inputs just before a clock edge."""

    def __init__(self, lanes=4, version=1):
        self.lanes = [Lane() for _ in range(lanes)]
        self.version = version
        self.port = Port()
        self.answer = 0, False                       # the word for the host waits here one clock
        self.run = self.loop = 0
        self.uio_out = self.uio_oe = 0               # the output flip-flops of the pins
        self.uo_top, self.irq = 31, False
        self.mark_until = 0                          # MARK is high while t < mark_until
        self.meta = self.safe = MASK                 # the two input flip-flops
        self.t = 0

    def uo_out(self):
        return self.uo_top << 3 | self.irq << 2 | (self.t < self.mark_until) << 1 | \
            self.port.out >> 15

    def _read(self, address):
        if address & mh.GLOBAL:
            return {mh.ID: 0x4D00 | len(self.lanes) << 4 | self.version, mh.RUN: self.run,
                    mh.LOOP: self.loop}.get(address & 63, 0)
        lane = address >> 7 & 3
        if lane >= len(self.lanes):
            return 0
        return self.lanes[lane].read(address & 127, self.run >> lane & 1)

    def clock(self, ui, uio):
        """One clock edge. ui: the 8 dedicated inputs, uio: the levels of the 8 wires."""
        port, places, address, write = self.port, self.safe, self.port.address, self.port.write
        cs, sck, mosi = places >> 8 & 1, places >> 9 & 1, places >> 10 & 1

        # 1. Everything that can be seen before the edge.
        drives = [lane.drives() for lane in self.lanes]
        irq = any(lane.irq() for lane in self.lanes)
        mark = any(lane.mark for lane in self.lanes)
        word, real = 0, False
        if port.asks() or port.bits == 15 and sck and not port.old_sck:
            word = self._read(address)               # (else nobody will look at it)
            if not address & mh.GLOBAL and address >> 7 & 3 < len(self.lanes):
                real = bool(self.lanes[address >> 7 & 3].to_host)
        inside = (self.uio_out | ~self.uio_oe) & 255      # a looped wire has its own pull-up
        wires = self.loop & inside | ~self.loop & uio & 255

        # 2. The edge: lanes, global registers, host port.
        for i, lane in enumerate(self.lanes):
            mine = not address & mh.GLOBAL and address >> 7 & 3 == i
            writes = [(address & 127, write)] if mine and write is not None else []
            lane.clock(self.run >> i & 1, places, writes,
                       bool(mine and port.taken and not address & 127),
                       address & 63 if mine and address & mh.PROGRAM else 0)
            if mine and address & 127 == mh.STATUS and lane.stands_still:
                word |= mh.FROZEN
        if write is not None and address & mh.GLOBAL:
            if address & 63 == mh.RUN:
                self.run = write & (1 << len(self.lanes)) - 1
            elif address & 63 == mh.LOOP:
                self.loop = write & 255
        port.clock(cs, sck, mosi, *self.answer)
        self.answer = word, real

        # 3. The flip-flops of the pins, with their two rules (see pads.v).
        self.meta, self.safe = ui << 8 | wires, self.meta
        drv = low = 0
        for d, w in drives:
            drv, low = drv | d, low | w
        for b in range(8):
            bit = 1 << b
            want = 0 if low & bit else bit
            on = drv & bit and (self.uio_oe & bit or self.uio_out & bit == want)
            if drv & bit:
                self.uio_out = self.uio_out & ~bit | want
            self.uio_oe = self.uio_oe | bit if on else self.uio_oe & ~bit
        self.uo_top = ~low >> 11 & 31
        self.irq = irq
        self.t += 1
        if mark:
            self.mark_until = self.t + 16
