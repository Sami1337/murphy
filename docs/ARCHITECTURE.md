# Architecture

Two pages for engineers. The same content for beginners, module by module, is in
[../EXPLAIN.md](../EXPLAIN.md). The instruction set is in [ISA.md](ISA.md).

![Block diagram](architecture.png)

## The structure

* **Four equal lanes.** A lane is a complete protocol machine: program memory (64 x 16 bits), an
  engine, a bit clock, two pin traps with a watchdog, two queues (8 x 16 bits each), a checksum
  unit, a fault unit, a pin map. The lanes share only the pins and the host port.
* **One host port** (SPI mode 0, at most clk / 10). It looks like a memory: address word, then data.
* **One pad stage.** It joins the wishes of all lanes (0 wins, like open drain) and drives the pins
  from flip-flops.
* One clock (50 MHz), one reset (starts at once, ends in step with the clock).

## One instruction, clock by clock

```
clock n     pc --> program memory --> instruction --> "may it run?" --> fault unit --> run --> registers
clock n+1   pin value and drive are in the engine flip-flops --> pin map --> join lanes
clock n+2   the pin moves (pad flip-flops), and MARK moves in the same clock if it was a fault
```

* Every instruction takes one clock, also jumps. It takes longer only when it waits for the bit clock,
  a pin or a queue.
* The way from an instruction to the pin is always 2 clocks, so the distance between two edges is
  exact. The way from a pin to the program is 2 to 3 clocks (two flip-flops against metastability).
* The slowest path is the first line above. It ends in the 16 bit adder or in the write enables.

## Where the mistakes are made

```
                      label                    hold
instruction --ready-->  fault unit: 2 slots  -------> run = ready AND NOT hold
                        count, compare        flip
                                             -------> pin value = bit XOR flip
                                              drop
                                             -------> pin write enable = NOT drop
                                              glitch
                                             -------> behind the engine: pin XOR glitch
```

An *event* is the first clock in which a labelled instruction could run. That is why an instruction
that waits for 1000 clocks counts once, and why the numbers of the events do not depend on the speed.

* FLIP, DROP and GLITCH touch only wires, and only after all registers got their right value. This is
  proven (`formal/same.v`).
* STRETCH stops the engine and the bit clock together. So everything after it comes later by exactly
  the same number of clocks (`formal/stretch.v`, `formal/frozen.v`).
* The random generator moves only at events. So the same seed gives the same faults at any speed.

## Decisions, and what was not chosen

| Decision | The other way | Why |
|---|---|---|
| Fault labels in the instruction word, a separate fault unit | one wrong program per mistake, or faults as instructions | The tested program stays the correct program, and its timing does not change |
| Four small lanes | one fast processor, or two bigger lanes | No lane can disturb the timing of another. An I2C controller, an I2C device and two UART lanes can run together |
| A bit clock and a T flag | delay fields in each instruction (PIO) | The time between two edges does not depend on the number of instructions between them |
| Traps for START and STOP | more checks in each waiting loop | I2C START can come in the middle of a byte. The device program needs 49 words with traps |
| 64 private words per lane, in flip-flops | SRAM, 11 times smaller for the same bits | The power wiring of the SRAM is not proven in silicon for this process, and one block cannot feed four lanes in every clock |
| Checksum fed bit by bit by `out` and `in` | a CRC instruction for whole words | Works for any width and any polynomial up to 16 bits, and costs no instruction |
| Host port samples SCK with the chip clock | SCK as a second clock | One clock domain. The price is SCK at most clk / 10 |
| Value first, enable one clock later | both together | With real gates, value and enable never change at the same time, and an open drain pin could push high for a moment |

## Size

| Part of a lane | Area | Share |
|---|---|---|
| Program memory, 64 words | 77,864 um2 | 50 % |
| Two queues | 21,480 um2 | 14 % |
| Fault unit with two orders | 19,709 um2 | 13 % |
| Engine | 17,179 um2 | 11 % |
| Settings, and reading them back | 12,182 um2 | 8 % |
| Traps and watchdog, pin map, bit clock | 8,007 um2 | 5 % |

One lane needs 156,421 um2, and the four lanes are 98 % of the chip. These numbers come from a
synthesis that keeps the modules apart, before clock gates and layout. The numbers of the finished
layout are in the [README](../README.md#size-and-speed).

**The complete fault injection costs 13 % of a lane.** Half of the chip is program memory.

## Speed, as tested at 50 MHz

| Program | Tested up to |
|---|---|
| UART | 10 Mbaud sending, 3.1 Mbaud receiving |
| SPI controller | 3.1 MHz in all four modes |
| SPI device | 2.9 MHz |
| I2C | 100 and 400 kHz, both roles |
| CAN | 500 kbit/s, sending |
