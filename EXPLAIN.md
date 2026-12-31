# EXPLAIN: how Murphy works, module by module

This file is for Sami, and for everybody who wants to understand the chip and not only use
it. It explains every Verilog module and every Python file: what it does, why it exists,
how it works inside, and how it can go wrong. It was written by Claude, the AI that also wrote
the code (see [docs/AI_USE.md](docs/AI_USE.md)). So "I" in this file means Claude.

**If you have only 10 minutes**, read part 1, part 2 and part 6. After that you can explain
the chip to another engineer.

Contents:

1. [The big idea](#1-the-big-idea)
2. [Follow one bit through the chip](#2-follow-one-bit-through-the-chip)
3. [The map of the modules](#3-the-map-of-the-modules)
4. [The outside: project.v, pads.v, host_port.v](#4-the-outside)
5. [One lane: lane.v, prog_mem.v, fifo.v, ticker.v, trap_unit.v, pin_map.v, engine.v](#5-one-lane)
6. [The special part: fault_slot.v and fault_unit.v](#6-the-special-part)
7. [The software: assembler, host library, model, simulator](#7-the-software)
8. [The tests](#8-the-tests)
9. [From Verilog to a chip](#9-from-verilog-to-a-chip)
10. [How to add a new protocol yourself](#10-how-to-add-a-new-protocol-yourself)
11. [Questions that a judge may ask, with answers](#11-questions-that-a-judge-may-ask)
12. [Words](#12-words)

---

## 1. The big idea

**In one sentence:** Murphy is a small programmable chip that speaks UART, SPI, I2C and
other protocols, and it can make a mistake at the exact bit that you choose.

**The problem.** You build a device with an I2C sensor. In your lab the sensor always
answers. At the customer, a cable is loose, and one ACK in a million is missing. Your
code has a loop like `while (!ack);` and hangs for ever. You never saw this bug, because
in your lab the sensor never made a mistake.

**The solution.** Replace the sensor by Murphy. Murphy plays the sensor correctly, and then
you say: "at the third byte, do not give the ACK". Now you see in one second whether your
code survives.

**A picture from life.** A crash test for cars. Nobody waits until a customer has an
accident. The engineers drive the car into a wall on purpose, at exactly 50 km/h, and look
at the dummy. Murphy is the wall. It hits at exactly the bit that you ordered, and it can
do the same hit again tomorrow.

**The trick that makes it work.** There are two ways to build a chip that makes mistakes:

| Way | Problem |
|---|---|
| Write a wrong program for every mistake | 100 mistakes need 100 programs, and each of them can have its own bugs |
| Write one correct program and put **labels** on its instructions. A separate unit counts the labels and breaks the one that you choose | none of the above |

Murphy does the second. The instruction that sends an ACK looks like this:

```
t pin sda=0   @ACK
```

`@ACK` is only a name tag. It costs no time. The program never knows whether the fault unit
will touch it. So the tested program and the correct program are **the same program**.

---

## 2. Follow one bit through the chip

This is the most important part of this file. If you understand these few clocks, you
understand the chip.

The program `programs/uart_tx.asm` sends the letter U (0x55). UART sends bit 0 first, so
the wire should show 1, 0, 1, 0, 1, 0, 1, 0. We order one fault: **flip data bit number 3**.
We start counting at 0, and bit 3 of 0x55 is a 0. So we expect a 1 at this place.

The loop of the program:

```
bit:  t out tx, lsb  @DATA    ; wait for the tick, then send one bit
        djnz x, bit           ; 8 times
```

To keep the table short, one bit lasts only 8 clocks here (PERIOD = 8). A real UART with
115200 baud needs 434 clocks (50,000,000 clocks per second / 115,200 bits per second).
These lines come from the simulator, they are not made up:

| Clock | Instruction | Tick waits? | Clocks to next tick | `count` in the slot | Pin value inside | Wire `uo[4]` | MARK |
|---|---|---|---|---|---|---|---|
| 33 | `t out tx` waits | no | 2 | 3 | 1 | 1 | 0 |
| 34 | `t out tx` waits | no | 1 | 3 | 1 | 1 | 0 |
| **35** | `t out tx` **runs** | yes | 8 | 3 | 1 | 1 | 0 |
| 36 | `djnz x, bit` | no | 7 | 3 | **1 (wrong)** | 1 | 0 |
| **37** | `t out tx` waits | no | 6 | 3 | 1 | **1 (wrong)** | **1** |

What happens, step by step:

1. **Clock 33 and 34.** The instruction has the T flag, so it waits for the tick. The
   ticker counts 2, 1.
2. **Clock 35.** The tick is here. The instruction is *ready*. This moment is an **event**.
   The engine shows the label (DATA = 1) to the fault unit. The slot compares: my label is
   1, yes. My count is 3 and WHEN is 3, yes. So it answers *hit*, and the wire `flip`
   becomes 1.
3. **Still clock 35.** The engine takes bit 0 of `osr`. It is 0, which is right. Then it
   calculates `0 XOR flip = 0 XOR 1 = 1`. This wrong bit goes to the flip-flop `pin_val`.
4. **Clock 36.** `pin_val` holds the wrong bit.
5. **Clock 37.** The last flip-flop, in `pads.v`, puts it on the wire. In the same clock
   MARK goes up. If you connect MARK to the trigger of an oscilloscope, the wrong bit is
   exactly in the middle of the screen.

Two things to remember:

* **The shift register is still right.** Only the wire is wrong. So the next bits are right
  again, and a checksum that the chip calculates is right too. This is how a real
  disturbance behaves: the sender does not know about it.
* **Every pin change needs 2 clocks** from the instruction to the wire. This is the same
  for all pins, so the distance between two edges is exact: 8 clocks here, not 7 and not 9.

**See it yourself:**

```
python sw/murphy_sim.py programs/uart_tx.asm -D PERIOD=8 --send 0x55 --fault flip DATA 3
```

---

## 3. The map of the modules

```
                     tt_um_sami1337_murphy (project.v)
   ui[2:0] ----> +-----------+  addr, data   +----------------------------------------+
   uo[0]   <---- | host_port | ------------> | lane 0   (lane.v)                      |
                 +-----------+               |                                        |
                                             |  prog_mem --> engine --> pin_map ------|--+
                                             |                ^  ^  ^                 |  |
                                             |    fifo x 2 ---+  |  |                 |  |
                                             |    ticker --------+  |                 |  |
                                             |    trap_unit --------+                 |  |
                                             |    fault_unit (2 x fault_slot) --+     |  |
                                             +----------------------------------------+  |
                                             | lane 1, 2, 3: the same again           |--+
                                             +----------------------------------------+  |
   uio[7:0], ui[7:3], uo[7:3] <------------------------- pads.v <------------------------+
```

| File | One sentence | Like in real life |
|---|---|---|
| `project.v` | Connects everything to the chip pins | The mainboard |
| `pads.v` | Joins the lanes and the pins, with clean edges | The connector panel |
| `host_port.v` | The door for the host: a small SPI memory | The reception desk |
| `lane.v` | One complete protocol machine with its settings | One worker with his own desk |
| `prog_mem.v` | 64 instructions | The worker's instruction sheet |
| `fifo.v` | A queue of 8 words | The in-tray and the out-tray |
| `ticker.v` | The bit clock | A metronome |
| `trap_unit.v` | Jumps when something happens on the pins | A doorbell |
| `engine.v` | Reads and does the instructions | The worker |
| `pin_map.v` | Decides which chip pin is P0, P1, P2, P3 | A telephone switchboard |
| `fault_slot.v` | One order: which event, which mistake | One order form |
| `fault_unit.v` | Makes the mistake | The saboteur |

**Why four lanes and not one fast processor?** One processor that does UART, SPI and I2C at
the same time has to jump between them. Then the timing of one depends on the others. In
Murphy each lane has its own memory, its own counter and its own engine. The lanes share only
the pins and the door to the host. So "UART is exact" stays true, no matter what the other
lanes do. The price is area: four copies of everything.

---

## 4. The outside

### 4.1 project.v (the top module)

**What it does.** It has the fixed pins that Tiny Tapeout gives us, and connects the host
port, the four lanes and the pads. It also holds three small things: the reset, the global
registers and MARK.

**The reset, in detail.** Flip-flops in a real chip start with random values. (In an FPGA
they often start at 0, and this is a classic trap for people who come from FPGAs.) So
everything needs a reset. Our reset *starts* at once, without waiting for the clock, but it
*ends* in step with the clock:

```verilog
always @(posedge clk or negedge rst_n)
  if (!rst_n) rst_sync <= 2'b00;
  else        rst_sync <= {rst_sync[0], 1'b1};
```

Why so complicated? If the reset ended in the middle of a clock edge, some flip-flops would
start one clock earlier than others. With these two flip-flops all of them start together.
This circuit is called a **reset synchroniser**, and you will meet it in almost every chip.

**MARK.** A fault lasts one clock, which is 20 ns at 50 MHz (1 / 50,000,000). A cheap logic
analyser with 24 MHz looks only every 42 ns (1 / 24,000,000), so it would often miss the
pulse. Therefore MARK stays high for 16 clocks = 320 ns.

**LANES.** One line, `localparam LANES = 4`, decides how many lanes the chip has. The
`generate` loop makes the copies.

### 4.2 pads.v (the pins)

**What it does.** All lanes send their wishes: "I drive place 7 low". This module joins the
wishes and drives the pins. In the other direction it makes the inputs safe.

**Rule: 0 wins.** If two lanes drive the same pin, the pin is low if at least one wants low.
This is how an I2C wire behaves: everybody can pull it down, nobody pushes it up. So lane 0
can be the I2C controller and lane 1 the I2C device, on the same wire. And two lanes can
never make a short circuit inside the chip.

**The two input flip-flops.** The outside world does not know our clock. If an input changes
exactly at the clock edge, a flip-flop can hang between 0 and 1 for a moment. This is called
**metastability**. Think of a ball that lands exactly on top of a hill: it will roll down
to one side, but nobody knows when. The first flip-flop catches the ball, and the second
one looks one clock later, when the ball has rolled down (almost always). The price is a
delay of 2 to 3 clocks.

**The two output rules.** A pin has two wires: the value and the enable ("drive or let go").
Inside a chip they never change in exactly the same moment. Before I added the rules, the
gate simulation showed a problem: when an open drain pin was let go, value and enable
changed together. For a tiny moment the chip could *push* the wire high while another
device pulled it low. That is a short circuit, and for a fault injector it is worse: a
fault that nobody ordered. The rules are:

1. When a pin is let go, only the enable changes. The value stays.
2. When a pin starts to drive and its value is still wrong, the value changes first and the
   enable one clock later.

**Loopback.** With the LOOP register, a wire stays inside the chip and gets its own pull-up.
Then lane 0 can talk to lane 1 without any part on the board. This is the first test that
you should run on real silicon.

### 4.3 host_port.v (the door)

**What it does.** The host, for example the RP2350 on the demo board, must be able to load
programs and read results. This module makes the chip look like a small SPI memory: first
word = address and read/write bit, next words = data.

**Is this not a "fixed SPI block"?** Yes, and that is allowed, because it is only the door.
The contest says that the *emulated* protocols must not be fixed blocks. UART, SPI and I2C
on the program pins are software.

**How it works.** It does not use the SPI clock as a clock. It looks at SCK with the chip
clock and searches for changes: `rise = sck & ~sck_old`. So the whole chip has only one
clock, which makes the layout much easier. The price: SCK must be slow, at most clk / 10.

*Where does the 10 come from?* After SCK falls, the chip needs up to 3 clocks until MISO has
changed (two for the safe input, one for the output). The pads and the wires need some more
time. I assume 10 ns, half a clock. The host reads at the next rising edge. With clk / 10 the
time between falling and rising edge is 5 clocks, so more than 1 clock is left as reserve.

**A nice detail: nothing gets lost.** When the host reads the queue, the word must disappear
from the queue. But when exactly? If we removed it as soon as it is *shown*, a transfer that
is cut off would lose a word. So the port removes it at the first rising edge of the word,
when the host really takes the first bit. The wire is called `taken`.

**A real bug lived here, and it is a good lesson.** The queue is empty, and the host reads it
anyway. At the falling edge the chip shows 0. Two clocks later a word arrives. At the rising edge
the old chip said: "the host took a word", and removed the new word. But the host saw only the 0.
The word was lost.

* 37 tests, a second chip in Python and a million random clocks did not find it. My own host
  library asks for the level first, so it never reads an empty queue. And the Python model had
  the same wrong idea, because the same head wrote it.
* I found it by reading my own sentence "nothing gets lost" and asking: is this true in *every*
  clock?
* Then I wrote a test where a word arrives at 50 different times, one clock apart. At time
  number 180 it failed. (`host_word_in_the_last_moment`)
* The repair is one flip-flop: `real_word` remembers if the shown word was a real one.
* The proof `formal/door.v` now shows that it is true for every clock.

**Next time:** when two things can happen at almost the same time (here "show" and "arrive"), do not
hope that a random test hits the bad moment. Move one of them step by step across the other.

---

## 5. One lane

### 5.1 lane.v (the frame)

**What it does.** It holds the settings that the host writes (PERIOD, pins, traps, ...),
connects the parts of one lane, and answers when the host reads.

**The warnings.** Five bits stay 1 until the host clears them. Each one tells you about a
problem that would otherwise be invisible:

| Warning | It means | What to do |
|---|---|---|
| LATE | The program reached a T instruction after its tick | The program is too slow, or a `sync` is missing |
| ILLEGAL | The lane found a word that is not an instruction | Wrong program or wrong jump |
| LOST | A received word found a full queue | The host reads too slowly |
| OVER | The host wrote into a full queue | The host writes too fast |
| HANG | The watchdog ended a `wait` | The other device is dead |

A true story from this project: in the first version of the CAN program a `sync` was missing.
The LATE warning showed it.

### 5.2 prog_mem.v (the program)

**What it does.** 64 words with 16 bits. The host writes, the engine reads.

**Why flip-flops and not SRAM?** SRAM is the usual memory block of a chip, and it is much
smaller. Tiny Tapeout has an example with an SRAM of 256 words x 16 bits for this process. The
block needs 236.8 um x 118.78 um = 28,127 um2. Our four memories have the same number of bits
together and need 4 x 77,864 = 311,456 um2, so 11 times more. I still decided for flip-flops,
for three reasons:

1. The example itself says that its power wiring is not proven on a real chip yet. I do not
   want to bet the whole project on it.
2. That SRAM gives one word in each clock. Four lanes need four different words in each clock.
3. An SRAM needs one clock to answer. Flip-flops answer in the same clock, so every
   instruction takes exactly one clock, also after a jump.

**Who gives the address?** Only `pc`. But the host must also be able to read the memory while the
lane is stopped. The first version had a multiplexer: "running? then pc, else the host address".
The timing tool then found a slow path from the host address through the memory into the engine.
This path can never be used, because a running lane does not listen to the host address. But the
tool cannot know that. Now `pc` itself follows the host address while the lane is stopped. The
multiplexer and the impossible path are gone.

The price is area: about half of each lane is program memory. When the SRAM is proven, one
block for each lane would be a very good second version: four times longer programs on less
area.

### 5.3 fifo.v (the queues)

**What it does.** First in, first out, like people waiting for a bus. 8 words for each
direction.

**Why it exists.** The host and the engine never work at the same speed. The queue is the
buffer between them.

**How it works.** Think of 8 boxes in a circle. `wp` points to the box where the next word
goes in. `rp` points to the box where the next word comes out. Both move forward and start
again at 0 after 7 (they have 3 bits, so this happens by itself). `level` counts how many
boxes are full, 0 to 8. That needs 4 bits, because 0 to 8 are nine different numbers. A
classic exam trap: with only the two pointers you cannot see the difference between "empty"
and "full", because in both cases `rp == wp`.

### 5.4 ticker.v (the metronome)

**What it does.** It gives one tick every PERIOD clocks. An instruction with the T flag
waits for it.

**Why it exists.** Imagine you play the piano and count the time by the length of your own
movements. Every small extra movement makes you late, and the delays add up. With a
metronome it does not matter how long a movement takes, as long as you are ready at the
next "tack". The ticker is the metronome. In a normal microcontroller program, each `if`
changes the time of the next pin edge. In Murphy the edges come from the ticker.

**How it works.** `cnt` counts down from PERIOD to 1. At 1 it raises `pend` ("a tick is
waiting") and starts again. A T instruction uses up the tick.

**`sync` and `sync half`.** A UART receiver does not know when a character begins. It waits
for the falling edge of the start bit and then says `sync half`. The next tick comes after
half a bit, so in the *middle* of the start bit, and then every full bit. So all bits are
read in their middle, where the signal is most stable:

```
wire:   ‾‾‾‾\_start_/‾bit0‾\_bit1_/‾‾
ticks:         ^      ^      ^          first tick after half a bit, then every bit
```

**Worked example.** 115200 baud at 50 MHz: 50,000,000 / 115,200 = 434.028. We take 434. The
error is 0.028 / 434 = 0.006 %. A UART character has 10 bits and the last one is read in its
middle, so after 9.5 bits. If both sides together are wrong by 5 %, the error there is
9.5 x 5 % = 47 % of a bit, almost half a bit, and the receiver reads the wrong bit. Usually
engineers allow 2 % for each side. We are about 300 times better (2 / 0.0064).

**The deadline check.** If a program comes too late to a T instruction, the tick is already
old. The ticker knows this (`fresh` is 0 then), and the lane sets LATE. I do not know a
microcontroller that tells you this by itself.

### 5.5 trap_unit.v (the doorbell)

**What it does.** It watches the pins all the time. When the ordered edge comes, the program
jumps, no matter where it is.

**Why it exists.** I2C has two special signals: START (SDA falls while SCL is high) and STOP
(SDA rises while SCL is high). They can come at *any* moment, also in the middle of a byte.
Without traps, every single `wait` in the program would also have to look for START and
STOP. With traps, the program is short, and one setting does the job:

```
.trap fall sda if scl=1 goto start
.trap rise sda if scl=1 goto idle
```

It is like a doorbell. You can cook and do not have to walk to the door every minute.

**How it works.** The unit remembers the pins of the last two clocks, `p1` (one clock ago)
and `p2` (two clocks ago). A falling edge is `p2 = 1` and `p1 = 0`.

**One extra clock against a trap in the trap.** On I2C, SCL falls and shortly after it SDA
may change. If both happen between two clock edges, the input flip-flops may see SDA one
clock *before* SCL. This would look like a START that never happened. So the unit checks
that SCL is still high one clock later.

**The watchdog.** It counts ticks while one `wait` instruction waits. If the limit is
reached, it jumps to an address and sets HANG. For a test tool this is the most important
answer of all: "after this fault, your device never came back".

### 5.6 pin_map.v (the switchboard)

**What it does.** The program knows only P0, P1, P2, P3. The host decides which chip pins
these are, and if they are open drain or inverted.

**Why it exists.** The same UART program can run on any pin, and four lanes can use four
different pins. There is one more trick: SPI has a setting CPOL, which only means "the
clock is upside down". The program thinks in CPOL 0, and for CPOL 1 the pin map inverts the
wire. So one program can do all four SPI modes.

**Open drain** means: a transistor can pull the wire to 0, but nobody pushes it to 1. A
resistor pulls it up when everybody lets go. In the module, value 0 = drive low, value 1 =
do not drive.

### 5.7 engine.v (the worker)

**What it does.** In every clock it reads the instruction at `pc`, decides if it may run,
and does it. The file has seven numbered parts. Here is how to read them.

**Part 1: take the word apart.** An instruction is 16 bits. Bits 15 to 12 are the operation.
`t out tx, lsb @DATA` is the number 0x2A00:

```
0x2A00 = 0010 1 01 000000000
         |    | |  |
         |    | |  pin 0, lsb first, no side action
         |    | fault label 1 (DATA)
         |    T flag
         operation 2 = OUT
```

**Part 2: may it run now?** There are only four reasons to wait: the tick is not here, the
pin has the wrong level, the queue is empty (`pull`), or the queue is full (`push`). If
nothing blocks, `ready` is 1. Then the fault unit may still say `hold`. The instruction runs
when `exec = ready & ~hold`. **This one line is where the fault unit sits.**

**Part 3: jumps.** 16 conditions, and bit 6 turns them around. `cond ^ instr[6]` does this:
XOR with 1 inverts, XOR with 0 does nothing.

**Part 4: pins.** The function `act` turns an action (low, high, let go, toggle) into a value
and a drive bit. For `out`, `out_bit ^ flip` is the place where a FLIP happens.

**Part 5: the calculator.** `mov`, `add`, `xor` and friends. Look at the adder:

```verilog
wire [15:0] sum = a + (b ^ {16{minus}}) + {15'd0, minus};
```

This does + and - with one adder. In binary, `a - b = a + (not b) + 1`. Check it with 4
bits: 7 - 2: not 2 = 1101 = 13. 7 + 13 + 1 = 21 = 1 0101. Without the fifth bit: 0101 = 5.
Right.

**Part 6: the checksum.** A CRC is the remainder of a long division, but with XOR instead of
subtraction. The hardware needs only one shift and one XOR for every bit:

```verilog
crc_new = {1'b0, crc[15:1]} ^ ((crc[0] ^ crc_bit) ? poly : 16'd0);
```

With another POLY the same 16 flip-flops can do the CRC of CAN (15 bits), of SMBus and
1-Wire (8 bits), and of USB. With POLY = 1 it is a parity bit, because then only bit 0 is
left: `crc[0] = crc[0] XOR bit`. The PS/2 program uses this.

**Part 7: do it.** One big `case` that changes the registers. Everything before was only
calculation. Changes happen only here, and only when `exec` is 1.

**Security view.** The engine always needs one clock for an instruction, whatever the data
are. This is called **constant time**. In a chip that handles secret keys this is important:
if a 1 took longer than a 0, an attacker could measure the time and learn the key. The
power use still depends on the data, and that is another door for attackers (power
analysis). Murphy itself can be the attacker's tool in the lab: a glitch at the right clock
of a boot ROM's SPI read is a known way to test secure boot.

---

## 6. The special part

### 6.1 fault_slot.v (one order)

**What it does.** One order says: *count the instructions with this label, and when the count
fits, hit*. Each lane has two slots, so two different faults can be active.

**The four modes, with the order "label ACK, WHEN = 2":**

| Mode | ACK number 0 1 2 3 4 5 6 7 8 | A real cause |
|---|---|---|
| ONCE | `. . X . . . . . .` | a spike from a motor |
| EVERY | `. . X . . X . . X` | a problem that repeats, like a bad table entry |
| FROM | `. . X X X X X X X` | the device died |
| RANDOM | each one with a chance of WHEN / 65536 | a bad cable |

**How it works.** `count` counts the events with this label. `reached = (count == when_n)`.
ONCE switches itself off after the hit. EVERY sets the count back to 0, so the distance
between two hits is WHEN + 1. FROM stops counting, so `reached` stays true.

**Which number do I need?** You want to flip bit 5 of byte 3 in an SPI transfer. SPI sends
bit 7 first, and we count from 0. Byte 3 begins at event 3 x 8 = 24. Bit 7 is event 24,
bit 6 is 25, bit 5 is **26**. For UART it is different, because bit 0 goes first: there it
is 24 + 5 = 29. The top of every `.asm` file says what its labels count.

### 6.2 fault_unit.v (the saboteur)

**What it does.** It asks both slots in every event, and then does one of four things:

| Action | What it changes | A bug that it finds |
|---|---|---|
| FLIP | the pin gets the opposite value | nobody checks the CRC or the parity |
| DROP | the instruction runs, but the pin stays | nobody checks the ACK, or waits for it for ever |
| STRETCH | the lane freezes for N clocks | nobody allows clock stretching, or there is no time limit |
| GLITCH | a short false pulse | a missing input filter |

**Why "event" and not "clock"?** An instruction can wait for many clocks. It must count only
once. An event is the *first* clock in which the instruction could run. The flip-flop
`after` remembers "this one was counted already".

**STRETCH in detail.** When it hits, `hold` becomes 1. Then `exec` is 0, the ticker stands
still, and a counter counts down. The world outside goes on, but for the lane no time
passes. That is important: if the ticker kept running, the next bit would be too short, and
we would make a second mistake that nobody ordered. A test proves it: after a stretch of N
clocks, *every* later edge is exactly N clocks later.

**How long can it be?** LEN has 16 bits, and they are used like a small floating point
number: 14 bits number, 2 bits scale (x1, x16, x256, x4096). The longest freeze is
16383 x 4096 = 67,104,768 clocks. At 50 MHz this is 1.34 seconds. SMBus says that a device
gives up after 25 to 35 ms, so we can test this limit too.

**RANDOM, but the same every time.** A random test that you cannot repeat is almost useless.
Bug found, bug gone. So the random numbers come from a formula:

```
r = r XOR (r << 7);   r = r XOR (r >> 9);   r = r XOR (r << 8)
```

It is called **xorshift**. It visits all 65535 values before it repeats (a test checks
this). The same SEED gives the same faults. And because a new number is made for every
*event* and not for every clock, the faults are also the same at another speed. The Python
function `random_hits()` can tell you before the test which bits will be wrong.

**Why `left` stops at 1 and not at 0.** This is a small speed trick. The decision "yes, this
event is a STRETCH" comes late in the clock, because the chip must read the instruction first. In
the first version the module then calculated N - 1 and stored it. A subtraction with 26 bits is a
long chain of gates, and it was at the end of the slowest path of the whole chip. Now it stores N
as it is, and the freeze ends at 1. The same number of clocks, but no subtraction in the slow
path. **The rule:** do the calculations before the late signal arrives, and let the late signal
only choose.

**With no armed slot nothing happens.** Look at the code: every output of the unit is "ev AND
hit AND ...". Without a hit they are all 0. So the program runs as if this unit did not
exist. This is what you want from a saboteur on holiday.

---

## 7. The software

### 7.1 sw/murphy_asm.py (the assembler)

**What it does.** It turns text into numbers. `set x, 8` becomes 0x7008.

**How it works: two passes.** In the first pass it reads all lines and writes down where the
labels are. In the second pass it makes the numbers. Why two? Look at `jmp end`: when the
assembler reads it, the label `end` may come 20 lines later. Every assembler in the world
has this problem, and most solve it in this way.

It also collects the settings (`.pin`, `.trap`, `.period`) and turns them into register
values. So one `.asm` file is everything that a lane needs.

### 7.2 sw/murphy_host.py and sw/murphy_protocols.py (for the host)

`murphy_host.py` knows the register numbers and makes the SPI words. The class `Murphy` has
simple calls: `load`, `run`, `send`, `receive`, `fault`. You give it one function that sends
SPI words. In the tests this function moves simulated wires. On a real board it calls the
SPI of the microcontroller.

`murphy_protocols.py` packs your data in the way that each example program wants it.

### 7.3 sw/murphy_model.py (the second chip)

**What it does.** It is the whole chip again, in Python. Its only purpose is to be compared
with the Verilog.

**Why it exists.** If I write a chip and then a test, my test knows only the cases that I
thought of. With a model, the computer can invent programs, run them on both, and compare.
I do not need to know the right answer. The two must only agree.

**Two different ways.** If I copied the Verilog into Python, I would copy its bugs too. So
the model often works in another way. The Verilog counts a freeze *down*. The model writes
the clock number when the freeze *ends*.

### 7.4 sw/murphy_sim.py (see it)

It draws the waves of a program as text. Good for learning and for writing new programs,
because you need nothing but Python.

### 7.5 sw/demo_board.py (the first day with the real chip)

**What it does.** It runs on the demo board, talks to the chip, and tests it without any other
part. Lane 0 plays an I2C controller, lane 1 plays the device, and the wires stay inside the
chip. Then it makes three mistakes on purpose and checks that each one looks as it should.

**How can we test it when the chip does not exist?** In two ways. In the simulation, the same
file talks to the Verilog (`test/test_demo_board.py`). And a fake board library lets the
complete script run against the Python model (`sw/test_board_script.py`), even the part that
moves the pins.

---

## 8. The tests

The details and all numbers are in [docs/VERIFICATION.md](docs/VERIFICATION.md). Here is the
way of thinking.

**Three kinds of tests, and each one finds bugs that the others miss:**

1. **Does the other side understand us?** `test/bus_models.py` has a UART receiver, SPI and
   I2C devices, a CAN node and so on. They were written from the protocol rules, not from
   our programs. If I misunderstood UART, the two would not fit together.
2. **Is the mistake exactly the ordered one?** `test_faults.py` runs everything twice, once
   clean and once with a fault. Then it compares the two waves. Only the ordered bit may be
   different.
3. **Do chip and model agree?** `test_lockstep.py` with random nonsense programs. It finds
   the strange cases that nobody would think of.

**And who tests the tests?** `test/sabotage.py` breaks the chip on purpose, many times, and
looks if a test complains. This is called **mutation testing**. It is the idea of Murphy, used
on Murphy.

**A proof is stronger than a test.** A test says "I tried it many times". A proof says "there is
no input that breaks it". How can a tool know that for ever? With **induction**, the same idea
as in math class:

1. After the reset, the statement is true.
2. If the statement is true in this clock, then it is also true in the next one, whatever the
   inputs do.

From 1 and 2 it is true for ever, like a row of dominoes. The tool (a *solver*) does not try all
inputs one by one. It asks: "is there any state and any input where step 2 fails?" If the answer
is no, the proof is done. The seven statements are in the folder `formal/`, and the most important
one is `same.v`: two lanes side by side, only one of them gets faults, and their insides can
never become different.

**A trap for beginners:** if you forbid too many inputs, every statement becomes "true", because
nothing can happen. So `formal/break_it.py` puts mistakes into the chip and checks that the
proofs fail.

**Random numbers with a seed.** Every test prints its seed. If a test fails, run it again
with the same seed and you get the same failure:

```
cd test
make TEST_SEED=1234
```

---

## 9. From Verilog to a chip

When you push to GitHub, four jobs start:

| Action | What it does |
|---|---|
| `test` | runs all tests on the Verilog |
| `formal` | runs the seven proofs, and checks that they notice mistakes |
| `docs` | checks `info.yaml` and `docs/info.md` |
| `gds` | makes the chip layout, checks it, and runs the tests again on the real gates |

The steps inside `gds`:

1. **Synthesis.** A tool (Yosys) translates Verilog into about 24 thousand small gates from
   the library of the factory: NAND, flip-flop, multiplexer.
2. **Placement.** A tool (OpenROAD) finds a place for every gate.
3. **Clock tree.** The clock must arrive at 7253 flip-flops at almost the same time. So the
   tool builds a tree of buffers, like the roots of a tree.
4. **Routing.** Metal wires connect everything.
5. **Checks.** Are all wires far enough apart (DRC)? Is the layout the same circuit as the
   netlist (LVS)? Is every path fast enough (STA)?

**This is the result.** Every small rectangle is a gate at its real place. Nobody drew this by hand,
the tool found all places:

![Map of the finished layout](docs/layout_map.png)

Look at two things. The four program memories (blue) fill the right side, so you can see with your own
eyes what the table in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) says: half of the area is program
memory. And each fault unit (orange) sits closer to its own engine than to any other engine, although
nobody told the tool what belongs together. It only wants short wires, because they are fast wires.

**What I changed in `src/config.json` and why.** This is a good example of how a real chip
project goes. The numbers are from my own runs:

| Try | Setting | Gates after synthesis | What happened |
|---|---|---|---|
| 1 | the settings of the template (strategy "DELAY 4") | 67,855, that is 84 % of the area | too full to wire. And the tool had put two giant pad cells into the middle of the logic, as strong buffers |
| 2 | strategy "AREA 0", pad cells forbidden | 33,027 = 52.6 % | later the tool had to add 8,016 small delay gates (69.5 %), and the wiring got stuck |
| 3 | the same, plus **clock gates** | 24,402 = 44.1 % | only 2,264 delay gates (58.3 %), and the wiring worked: 34,060 rule violations in the first round, then 16,359, 14,883, 709, 65 ... and 0. But the last timing check failed: a hot chip with low voltage was 8.7 ns too slow |
| 4 | the same, plus **real wire values**, more reserve, and shorter slow paths in the Verilog | 24,069 = 43.8 % | the slow corner is fine now (0.81 ns left). But in the fast corner one single path was too fast, by 0.009 ns |
| 5 | the same, only signal layers in the wire values, and 0.3 ns reserve for hold instead of 0.2 | 24,207 = 43.9 % | **everything fits**, and all three corners pass. But only 0.85 ns were left in the slow corner, and the tool had planned about 6.5 ns. Where did the rest go? |
| 6 | the same, and the wire plan may use 80 % of the room instead of 70 % | 24,207 = 43.9 % | **everything fits, with reserve.** 4.28 ns left in the slow corner and 0.25 ns in the fast one. 35,648 gates at the end (61.0 % of the area), 0 wiring errors |

**Why was try 3 too slow? A detective story in four steps.**

A wire is a small bucket, and a gate must fill it with charge before the next gate sees a 1. A
long wire is a big bucket. Before the wires exist, the tool must guess how big the buckets will
be, and it chooses the strength of each gate for this guess.

1. *Look at the slowest path, gate by gate.* Most gates needed 0.2 to 0.5 ns. One tiny gate needed
   4.4 ns alone. A strange number is a clue.
2. *Compare guess and reality for one wire.* The first wire of this path was guessed with
   0.12 pF. After the wiring it had 0.36 pF.
3. *Check if it is only this wire or all of them.* I compared 15,554 wires. The design kit says
   0.093 fF for each micrometre. The real wires had 0.157 to 0.190 fF. So **every bucket was about
   twice as big as the tool believed.** The numbers in the design kit forget something: two wires
   that run side by side are also a capacitor. I wrote the real numbers into `config.json`
   (`LAYERS_RC`).
4. *Check that the repair really works.* The result (try 4) was good enough for the slow corner,
   but not as good as in my own calculation. So I let the tool print every number that it uses. It
   took the average of four metal layers, and one of them was TopMetal1: a thick metal with a low
   resistance. On Tiny Tapeout this layer belongs to the power supply, and no signal may use it. So
   the average was too good again. Two more lines name the three layers that signals really use.

After that (try 5) the tool saw the problem itself and made 860 gates stronger.

**And where did the reserve of try 5 go? The same method again.**

1. *Read the slowest path.* Again there was one strange number: a tiny gate that needed 4.3 ns alone.
2. *Did the tool know this before the wiring?* No. The gate and its partner are 341 um apart. But the
   wire between them was about 1,850 um long. It went down to the bottom of the chip and up again.
3. *Only this wire?* I compared the length of every wire with the distance between its gates. 33 wires
   had a detour of more than 1 mm.
4. *Why?* Think of a navigation app that believes "this street is full" and sends you around the
   whole city, although one lane is still free. Before the real wiring, the tool makes a plan. It
   kept 30 % of the room free, just to be safe. Metal3 is the only layer for horizontal signal wires
   here, so on paper it was too full in 1,752 places, and the plan went around them. With 20 %
   (`GRT_ADJUSTMENT`) no place is too full, and the wires go straight. All wires together became
   shorter, 2.69 m instead of 2.85 m.

**Next time, for any timing problem:** (1) read the slowest path and look for one strange number,
(2) ask "did the tool know this before the wiring?", (3) check if it is one wire or all of them,
(4) correct the model or the plan, and not the symptom.

**A side effect, and its repair.** Now the chip had 54 wires with an *antenna problem*. While the
factory etches a long wire, the wire collects electric charge like an antenna. If only the tiny gate
of a transistor is connected to it at this moment, the charge can break the gate. The tool puts a
small diode next to the gate, so the charge can flow away. But the new diode moves other wires, and
one of them can get the same problem. So the tool works in rounds: 54 problems, then 10, then 2, then
2, then 0. The default limit of 3 rounds was one too few (`DRT_ANTENNA_REPAIR_ITERS`).

**Is the drawing allowed?** The factory has rules for the drawing: how thin a wire may be, how close
two wires may be, and so on. Two programs check them, KLayout and Magic. In my workspace the complete
check of the whole chip took too long, so I cut the drawing into 32 pieces with some overlap and
checked piece by piece. Findings exactly on a cutting line do not count, because there I had cut the
shapes myself. Both programs found nothing. But a check that finds nothing must first prove that it
*can* find something. So I drew a mistake into the layout, a strip of metal that is too thin. It was
not found! By bad luck I had put it inside an existing wire, so the drawing did not change at all.
Then I drew three mistakes at free places. KLayout found two of them, and Magic found all three. (The
third one, a via without metal around it, is not covered by the KLayout rules. And my KLayout was
version 0.28, the official check uses a newer one.)

On GitHub, KLayout checks the whole chip in the *precheck*. This is the official check of Tiny
Tapeout. Magic is switched off there (`RUN_MAGIC_DRC`), because it did not finish in two hours, and a
job on GitHub may last only 6 hours.

**What are the corners?** The factory never makes two equal chips, and a chip gets hot and its
voltage moves. So the tool checks three cases: *typical* (1.20 V, 25 degrees), *slow* (1.08 V, 125
degrees) and *fast* (1.32 V, -40 degrees). In the slow corner the danger is that a signal comes too
late (**setup**). In the fast corner the danger is that it comes too early (**hold**).

**What is a clock gate?** A flip-flop takes a new value at every clock edge. But usually it
should keep the old one. The simple way is a multiplexer in front of each flip-flop: "new value
or old value?" A program word has 16 flip-flops, so it needs 16 multiplexers. A clock gate does
the same with one gate for all 16: it stops their clock. No clock edge, no change. This saves
thousands of multiplexers, and power too.

**And why so many delay gates in try 2?** A flip-flop needs its input to stay stable for a short
moment *after* the clock edge (the *hold time*). With a multiplexer there is a very short loop:
from the output of the flip-flop, through the multiplexer, back to its own input. The tool is
careful. It assumes that the clock may be wrong by 0.25 ns, so this loop looks too fast, and it
adds a delay gate. I counted in the netlist: at least 4,396 of the 8,016 delay gates sit in such
a loop. With clock gates the loops are gone.

**The trap of clock gates:** a clock gate must never cut a clock pulse into two halves. The
library has a special cell for this (`sg13cmos5l_lgcp_1`), with a small latch inside that lets
the enable signal change only while the clock is low. Never build it yourself from an AND gate.

**If the layout fails on GitHub** (for example because a tool was updated), try this, one step
at a time:

| Problem in the log | What to change |
|---|---|
| "Global placement failed", density too low | raise `PL_TARGET_DENSITY_PCT` in `src/config.json` in steps of 5 |
| many violations are left after detailed routing, or it takes longer than 6 hours | set `LANES = 3` in `src/project.v`. The tests read this number by themselves (tried: all pass, and the one test that needs four lanes is skipped). Correct the texts that say "four lanes" |
| antenna violations are left at the end | raise `DRT_ANTENNA_REPAIR_ITERS` from 6 to 10 |
| hold violations | raise `PL_RESIZER_HOLD_SLACK_MARGIN` from 0.3 to 0.35 |
| setup violations | raise `CLOCK_PERIOD` from 20 to 22 (45 MHz), and `clock_hz` in `info.yaml` |

---

## 10. How to add a new protocol yourself

You do not need Verilog for this. As an example, think of a servo motor: one wire, and a
pulse of 1 to 2 ms every 20 ms says the position.

1. **Draw the wave on paper.** Which wire changes when? What is the shortest time in the
   picture? This time becomes your tick. For the servo: 10 us is a good tick (500 clocks at
   50 MHz), because then you can set the position in steps of 1 %.
2. **Decide the pins.** Who drives them? Open drain or not?
3. **Write the loop for one bit or one pulse first.** Put `t` in front of every pin change.
   After `pull` or `wait`, use `sync`.
4. **Put labels** on the instructions that you want to break later.
5. **Look at it** with `murphy_sim.py`. Then write a small model of the other side in Python
   and test against it.

The servo program could look like this. The host sends the length of the pulse in ticks:

```
.program servo
.period 500                  ; 10 us at 50 MHz
.pin s p0 uo6
.site PULSE 1
        pin s=0
next:   pull
        mov x, osr           ; 100 = 1 ms, 200 = 2 ms
        sync
        pin s=1      @PULSE
high: t djnz x, high         ; one tick for every round
        pin s=0
        jmp next             ; the host waits 20 ms before the next word
```

This program was tried on the chip model. The words 100, 150 and 200 gave pulses of 1.00002,
1.50002 and 2.00002 ms. The 0.00002 ms are one clock: the last `pin s=0` runs one clock after
the tick.

**Next time, for any protocol:** (1) find the shortest time, make it the tick, (2) `t` in
front of every edge, (3) `sync` after everything with unknown length, (4) look at LATE. If
it is 0, your timing is right.

---

## 11. Questions that a judge may ask

**"RP2040 PIO can do all of this. What is new?"**
PIO can speak the protocols. To make mistakes with PIO, you must write a wrong program for
each mistake, and it cannot count "the third ACK" without extra instructions that change the
timing. In Murphy the labels are part of the instruction set, and the faults are separate
from the program. Three more things that PIO does not have: traps (START and STOP at any
moment), a warning when the program misses its deadline, and a checksum unit for any
polynomial.

**"How do you know that a fault does not disturb anything else?"**
For FLIP and STRETCH a test compares the wave with and without the fault, clock by clock.
And with no armed slot all outputs of the fault unit are 0, you can see it in the code.

**"Why did you not use SRAM?"**
See part 5.2. It would be 11 times smaller, but its power wiring is not proven on a real chip
yet, and one block cannot feed four lanes in every clock.

**"What are the limits?"**
64 instructions for each lane. About 3 MHz when the chip is an SPI device, because it has to
see the clock first (2 to 3 clocks for safety) and then answer. The inputs have no filter
against short spikes. A program has only three labels.

**"What happens if the host is too slow?"**
As an I2C device the chip holds the clock low until a byte comes. This is allowed in I2C. In
UART reception a word can get lost, and then the warning LOST is set.

**"What did you do and what did the AI do?"**
Answer this one honestly, with [docs/AI_USE.md](docs/AI_USE.md). The judges allow AI. They
will notice if you cannot explain your own chip, so this file exists.

---

## 12. Words

| Word | Meaning |
|---|---|
| ACK | "I got it": the receiver pulls SDA low for one clock pulse |
| Arbitration | Two CAN nodes send at the same time. The one that sends 0 wins. |
| Clock stretching | An I2C device holds SCL low because it needs more time |
| CRC | A checksum: the remainder of a division with XOR |
| CTS | Clock tree synthesis: building the tree that carries the clock |
| Fault injection | Making mistakes on purpose, to see if a system survives |
| FIFO | A queue: first in, first out |
| Flip-flop | A memory for one bit that changes only at the clock edge |
| Glitch | A short false pulse |
| Hold time | The data must stay stable for a moment after the clock edge |
| Metastability | A flip-flop that cannot decide between 0 and 1 for a moment |
| Open drain | An output that can only pull low or let go |
| PIO | The programmable pin machines of the RP2040 and RP2350 |
| Setup time | The data must be ready before the clock edge |
| Stuff bit | CAN adds one opposite bit after five equal bits, so the receiver stays in step |
| Synthesis | Translating Verilog into gates |
| Tick | One step of the bit clock |
| Trap | A jump that is caused by an event on the pins |
