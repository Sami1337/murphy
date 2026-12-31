# Murphy: a protocol chip that makes mistakes on purpose

*Whatever can go wrong, goes wrong exactly when you ask.*

Murphy is a small programmable chip that speaks UART, SPI, I2C and five more protocols only by
changing its program. It has one special talent: **it can break exactly one bit, one
ACK or one clock pulse, at the place that you choose**, and it can do the same thing again
tomorrow. So you can find out if your device survives a bad day.

Entry for the Jane Street and Tiny Tapeout Protocol Emulator ASIC competition.
Process: IHP SG13CMOS5L, 8x4 tiles, 50 MHz, all Verilog.

![Block diagram](docs/architecture.png)

## The problem

Your code reads an I2C sensor. In your lab the sensor always answers. At a customer, one ACK
in a million gets lost, and this line hangs for ever:

```c
while (!ack_received());
```

You never saw it, because in your lab the sensor never made a mistake. Murphy plays the
sensor, and then you give the order: "byte 3: no ACK".

## What happens to three ordinary drivers

This table is the output of a test in this repository (`test/test_campaign.py`), not an
invented example. Murphy plays an I2C temperature sensor with a checksum byte. Three drivers
read it again and again:

* **blind**: does not look at the ACK and does not wait for the clock,
* **waiting**: waits for the ACK and for the clock, but has no time limit,
* **careful**: has time limits, checks the checksum and tries again.

| What Murphy did | blind | waiting | careful |
|---|---|---|---|
| nothing | right value | right value | right value |
| flipped one data bit | **WRONG VALUE** | **WRONG VALUE** | right value |
| flipped 2 % of all data bits | 8 right, **2 WRONG** | 6 right, **4 WRONG** | 8 right, 2 errors reported |
| left out one ACK | right value | **HANGS** | 9 right, 1 error reported |
| gave no ACK any more from one byte on | right value | **HANGS** | error reported |
| held the clock for 50 us (allowed in I2C) | **WRONG VALUE** | right value | right value |
| held the clock for ever | **WRONG VALUE** | **HANGS** | error reported |

Each cell stands for 10 readings. Without a number, all 10 ended in the same way. Run it yourself:
`cd test && make TEST_SCALE=10 COCOTB_TEST_MODULES=test_campaign`.

All three drivers are perfect when nothing goes wrong. This is the point: **a normal test
cannot see the difference between them.** Murphy sees it in milliseconds.

## The idea: fault labels in the instruction set

You could write one wrong program for every mistake. Then 100 mistakes need 100 programs, and
each of them has its own bugs. Murphy does it differently. There is one correct program, and
some instructions carry a **label**:

```
      t pin sda=0      @ACK       ; give the ACK
      t pin scl=1      @CLK       ; let the clock go
```

A label costs no time and no instruction. A separate **fault unit** counts the labels and
breaks the one that you ordered. The program does not know about it:

| An order has | You can choose |
|---|---|
| Label | one of up to 3 labels in the program, for example ACK |
| Action | FLIP the bit, DROP the action, STRETCH the time (1 clock to 1.3 seconds, or until you say stop), add a short GLITCH |
| Mode | ONCE, EVERY n-th time, FROM a point on (the device "dies"), RANDOM with a chance that you set |
| Number | the n-th event, or the chance |

Two orders can be active in each lane. In Python:

```python
murphy.fault(lane=0, slot=0, action=DROP, site=program.sites["ACK"], when=3)
```

In the same clock in which the wrong bit appears on its wire, the pin **MARK** goes up. Use it
as the trigger of your oscilloscope, and the mistake is in the middle of the screen.

You can try it without any hardware:

```
$ python sw/murphy_sim.py programs/uart_tx.asm -D PERIOD=8 --send 0x55 --fault flip DATA 3
uart_tx, 2 clocks for each character
tx    ▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔▔▔▔
to the host: nothing

with flip DATA 3
tx    ▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔▔▔▔▔▔▔▔▔│▁▁▁│▔▔▔│▁▁▁│▔▔▔▔▔▔
MARK                    ^^^^^^^^^
to the host: nothing
```

**One promise, and its proof.** A fault tool must not make mistakes that nobody ordered. For
FLIP, DROP and GLITCH on outgoing signals, a formal proof shows this for *every* program and
*every* input: all registers, all queues and the complete timing stay the same, a FLIP changes
exactly one pin, and the next write makes this pin right again. See
[docs/VERIFICATION.md](docs/VERIFICATION.md).

## Flexibility: 11 programs, one chip

| Program | Role | Words (of 64) | Labels |
|---|---|---|---|
| `uart_tx`, `uart_rx` | sends up to 10 Mbaud, receives up to 3 Mbaud | 9 + 9 | DATA START STOP |
| `spi_controller` | modes 0 to 3, up to 16 bits per word | 15 | DATA CLK IN |
| `spi_target` | plays a device, SCK up to 2.9 MHz | 14 | DATA IN |
| `i2c_controller` | 100 and 400 kHz, waits for a stretched clock, with a time limit | 36 | DATA CLK START |
| `i2c_target` | plays a device, finds START and STOP at any moment | 49 | DATA ACK CLK |
| `jtag` | reads the ID of a chip | 11 | DATA MODE IN |
| `ps2_device` | plays a keyboard, makes the parity bit itself | 26 | BIT CLK |
| `ws2812` | color LEDs, 0 and 1 are different pulse lengths | 9 | DATA |
| `onewire` | reads the ID of a 1-Wire sensor | 27 | DATA SLOT RESET |
| `can_tx` | CAN at 500 kbit/s with stuff bits, CRC-15, arbitration and ACK check | 60 | BIT STUFF |

UART, SPI and I2C were the plan. **JTAG, PS/2, WS2812, 1-Wire and CAN were written after the
engine was finished, and no line of Verilog was changed for them.** CAN is the hardest one: the
chip adds the stuff bits, calculates the checksum, notices when another node wins the bus, and
reads the ACK, all in one lane with 60 words.

The chip has **four lanes** that work at the same time and cannot disturb each other. One test
runs UART, SPI and I2C together and breaks only one of them.

### What the engine can do

* Every instruction takes one clock. A `t` in front means "wait for the next tick first", so
  the edges come from a bit clock and not from the length of the code.
* **Traps**: "when SDA falls while SCL is high, jump to `start`". It works in the middle of
  every instruction. Without traps, I2C needs this check in each waiting loop.
* **A warning when the program is too slow.** If an instruction comes after its tick, the flag
  LATE is set. In this project it showed a missing `sync` in the CAN program.
* **A checksum unit** with a free polynomial: CAN, SMBus, 1-Wire, or just a parity bit.
* **A watchdog** for `wait`: it tells you "after this fault, your device never came back".
* `mov` with add, subtract, and, or, xor, byte swap, and even a jump to a calculated address.

The structure and the reasons for each decision are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), the complete instruction set is in
[docs/ISA.md](docs/ISA.md).

## What is different from RP2040 PIO and TI PRU?

PIO is a very good design, and Murphy learned from it: shift registers, queues, two pins
changed by one instruction. The PRU is a small real processor. These are the differences:

| | RP2040 PIO | TI PRU | Murphy |
|---|---|---|---|
| What it is | 4 state machines in each block | full 32 bit processor | 4 lanes |
| Program memory | 32 words, shared by 4 machines | kilobytes | 64 words for each lane, not shared |
| Timing comes from | counting instructions and delays | counting instructions | a bit clock, code length does not matter |
| Program too slow? | a flag for an empty queue | you must measure it | the LATE warning |
| Event at any moment (I2C START) | a check in each loop, or a second machine | a check in each loop | a trap |
| Checksum | outside of PIO | in software, on some chips a fixed CRC unit | together with each bit, free polynomial |
| Adding numbers | no | yes | yes |
| **Mistake in the n-th ACK** | a changed program, and counting changes the timing | a changed program | **an order to the fault unit, the program stays the same** |

If you need many pins or 100 MHz, take PIO. If you need big programs, take a PRU. Murphy is
for the question "what happens if?".

### Is fault injection new?

No, and good engineers use it already. Linux has an
[I2C fault injector](https://docs.kernel.org/i2c/gpio-fault-injection.html) for testing bus
drivers, and there are commercial instruments that disturb CAN or send wrong ACKs. They are
made for one protocol, or for a fixed list of protocols and errors. New here is the *place*
of the function: it sits in the instruction set. So it works for every protocol that somebody
writes a program for, including the ones that nobody has thought of yet.

## Verification in short

| Check | Result |
|---|---|
| Tests with random inputs (cocotb) | 38 tests, all pass, in 4 complete runs with different random numbers (seeds 1, 11, 12, 13) |
| The same tests on the real gates | 37 of 37 pass on the 35,648 gates of the finished layout (one more test looks inside the Verilog and skips itself here) |
| Random programs, chip against a Python model, clock by clock | 1.5 million clocks without a difference. The first 900,000 of them had 1.3 million instructions and 99,349 faults |
| Formal proofs, true for all programs and inputs | 7, and 23 of 23 planted mistakes noticed |
| Mistakes planted in the Verilog, to test the tests | 100 tried, 85 noticed. The other 15 change nothing that the chip does (each one checked by reading the code) |
| Assembler, host library, board script | 42 tests, all 65,536 instruction words go through the round trip |

The method, the numbers and the bugs that each step found are in
[docs/VERIFICATION.md](docs/VERIFICATION.md).

## Size and speed

These numbers come from a complete run of the Tiny Tapeout flow (LibreLane 3.1.0 with the settings in
`src/config.json`) before the first push. GitHub repeats it with its own build of the tools, so its
numbers can be a little different.

| | |
|---|---|
| Area | 8x4 tiles (1724 x 711 um), 61 % of it is used |
| Gates | 35,648 after the layout. In this number: 7,253 flip-flops, 410 clock gates, 3,882 delay gates and 300 protection diodes |
| Clock | 50 MHz, also for a hot chip with low voltage (1.08 V, 125 degrees): there 4.28 ns of the 20 ns are left. For a typical chip (1.20 V, 25 degrees) 10.08 ns are left |
| Hold time | 0.25 ns left in the worst case (1.32 V, -40 degrees) |
| Wires | 2.7 m of metal |
| Checks | 0 wiring errors, 0 antenna problems, LVS passed. Design rules: 0 findings in KLayout (333 rules) and in Magic, [checked piece by piece](EXPLAIN.md#9-from-verilog-to-a-chip). The other checks of the Tiny Tapeout precheck pass |
| Power | about 8 mW at 50 MHz. This is an estimate of the tool, not a measurement |

![Map of the finished layout](docs/layout_map.png)

The program memories (blue) take the most space. The special part, the fault units (orange), is small.
How the settings were found, with six tries and two detective stories, is in
[EXPLAIN.md, chapter 9](EXPLAIN.md#9-from-verilog-to-a-chip).

## Try it

```
pip install -r test/requirements.txt         # and Icarus Verilog 12 or newer
cd test && make                              # all tests, about 5 minutes
cd test && make COCOTB_TEST_MODULES=test_i2c # one group only
python -m pytest sw                          # the assembler
python sw/murphy_asm.py programs/i2c_target.asm
```

With the chip on the Tiny Tapeout demo board, the RP2350 is the host. How to connect it and a
first test without any other part are in [docs/info.md](docs/info.md).

## What it cannot do

* A lane has 64 words, made from flip-flops. A CAN sender fits. A CAN receiver would need a
  second lane, and it is not written. SRAM would give longer programs on less area. The official
  example for this process says that its power wiring is not proven on a real chip yet, so SRAM
  is an idea for a second version.
* As an SPI device, the clock must be 2.9 MHz or slower (at 50 MHz). The chip must see the
  edge first, and the safe input costs 2 to 3 clocks.
* The faults are digital: high, low, let go, too early, too late. Voltages between 0 and 1 or
  slow edges need an analog circuit.
* A program has at most 3 labels.
* The inputs have no filter against short spikes. In I2C fast mode a real device should ignore
  spikes below 50 ns. Murphy sees a spike if it is longer than one clock (20 ns).
* The program is lost when the power goes off or when another design on the chip is selected.
  Load it again.
* 10 Mbit Ethernet and USB were stretch goals of the contest. They are not here.

## What is where

| Folder | Content |
|---|---|
| `src/` | the chip, 12 small Verilog files |
| `programs/` | 11 example programs |
| `sw/` | assembler, host library, Python model, wave simulator |
| `test/` | cocotb tests and models of the devices on the other side |
| `formal/` | the seven proofs |
| `docs/ARCHITECTURE.md` | the structure, the decisions, and what was not chosen |
| `docs/ISA.md` | instructions, registers, assembler |
| `docs/VERIFICATION.md` | how it was tested, and what the tests found |
| `docs/AI_USE.md` | who did what: the part of the AI and the part of the human |
| `EXPLAIN.md` | every module explained in simple words |

## AI use

Most of this project was written by an AI, Claude. The idea, the requirements and the
decisions about the goal came from Sami Maitah. The honest and complete story is in
[docs/AI_USE.md](docs/AI_USE.md).

## License

Apache 2.0, see [LICENSE](LICENSE).
