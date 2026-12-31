# How Murphy was verified

A chip cannot be repaired after it is made. And a chip that makes mistakes on purpose needs an
extra promise: **it makes exactly the ordered mistake and no other one.** So the question in
this file is always the same: how can we be sure?

There are six layers. Each one finds bugs that the others miss.

| Layer | The question | Tool |
|---|---|---|
| 1. Protocol tests | Does the other side understand us? | cocotb, models written from the protocol rules |
| 2. Fault tests | Is the mistake exactly the ordered one? | the wave with the fault is compared with the wave without it |
| 3. Lockstep | Do two independent descriptions of the chip agree? | random programs on the Verilog and on a Python model |
| 4. Proofs | Is it true for ever, and not only in the tests? | SymbiYosys, 7 proofs |
| 5. Gates | Is it still true after synthesis and layout? | the same tests on the netlist |
| 6. Sabotage | Who tests the tests? | mistakes planted in the Verilog |

All random inputs come from one number, TEST_SEED. It is printed, so every failure can be
repeated. `make soak` runs many new seeds.

## 1. Protocol tests

`test/bus_models.py` and `test/more_models.py` contain the other side: UART, SPI and I2C
devices, an I2C controller, JTAG, PS/2, WS2812 and 1-Wire parts, and a CAN node with its own
stuff bits, checksum and error frame. They were written from the protocol rules and do not use
our programs. They also check the times:

| Rule of the standard | Limit | Shortest time that was measured |
|---|---|---|
| I2C fast mode, SCL low | 1300 ns | 1320 ns |
| I2C fast mode, SCL high | 600 ns | 1421 ns |
| I2C fast mode, data ready before SCL rises | 100 ns | 660 ns |
| I2C fast mode, hold after START | 600 ns | 1320 ns |
| I2C 100 kHz, SCL low | 4700 ns | 5000 ns |
| I2C 100 kHz, SCL high | 4000 ns | 5120 ns |
| I2C 100 kHz, setup of a repeated START | 4700 ns | 5120 ns |
| I2C 100 kHz, hold after START | 4000 ns | 5000 ns |

What is random: data, lengths, addresses, baud rates, SPI modes, pauses, the clock error of the
other side (UART up to 2 %), the moment inside a clock when the outside signals change, and in
the fault tests also the place of the fault.

One test runs UART, SPI and I2C in different lanes at the same time and breaks only one of them.

## 2. Fault tests

Each test runs the same data twice, clean and with one order, and records every edge.

* **FLIP**: exactly the ordered bit is different. All other edges are at the same picosecond.
* **STRETCH**: every edge after the fault comes later by exactly the ordered number of clocks.
* **DROP**: the ACK is missing, or the clock pulse is missing, and nothing else.
* **GLITCH**: position and width are exact to one clock.
* **EVERY, FROM, RANDOM**: the hit events are the ones that the formula predicts. For RANDOM,
  the Python function `random_hits()` knows them before the test starts.
* A freeze without an end is ended by the host, and the CRC sees the right bit.
* **MARK** rises in the same clock in which the wrong bit reaches its pin.

## 3. Lockstep with a second chip in Python

`sw/murphy_model.py` describes the chip a second time, and on purpose in another way (example:
the Verilog counts a freeze down, the model writes down when it will end). Two tests compare
them:

* `lockstep_random_programs`: the computer invents programs, orders, pin noise and host
  writes. After every clock all registers of the lanes are compared.
* `lockstep_through_the_pins`: the complete chip from outside. The host port loads random
  programs, and all output pins are compared in every clock. This one also runs on the gates.

The random programs are nonsense, and that is their strength: they reach cases that no human
would write. The test counts what was reached: every instruction with every important
property, every fault in every mode, and combinations like "two faults on one event". In the
long run all 121 of 121 cases were reached.

**The long run on the final Verilog** (`make TEST_SEED=99 TEST_SCALE=15 COCOTB_TEST_MODULES=test_lockstep`,
about 8 minutes):

| Test | Compared | Instructions | Faults | Differences |
|---|---|---|---|---|
| `lockstep_random_programs` | 900,000 clocks on 4 lanes, all registers | 1,333,675 | 99,349 | 0 |
| `lockstep_through_the_pins` | 600,000 clocks, all output pins | not counted | not counted | 0 |

## 4. Proofs

A test says "I tried it a million times". A proof says "there is no input that breaks it". The
files are in `formal/`. The tool may choose every input in every clock, and the program memory
is replaced by a part that answers with any word. So the result is true for **every program**.

| Proof | The statement |
|---|---|
| `idle.v` | Without an armed order, the fault unit can never touch anything. |
| `same.v` | Two lanes, the same program and inputs, only lane A gets FLIP, DROP and GLITCH orders on its outgoing signals. All 51 registers inside stay the same for ever, so the program cannot notice the fault and no edge moves. A FLIP changes exactly one pin. The next normal write makes it right again. |
| `stretch.v` | A STRETCH lasts exactly as long as LEN says. A freeze without an end stops in the clock after a CTL write. |
| `frozen.v` | During a STRETCH the engine and the bit clock do not move. A stopped lane drives no pin. |
| `pins.v` | Value and enable of a pin never change in the same clock. An open drain pin is never driven high. If one lane pulls low, the pin is low. |
| `queue.v` | A queue loses no word, invents no word and keeps the order. |
| `door.v` | When a word leaves the queue, it is exactly the word that the host sees on MISO. |

A proof can be worthless without telling you: if its rules forbid too much, everything is
"true". So `formal/break_it.py` puts 23 mistakes into the chip, one at a time. The proofs noticed
**23 of 23**, and for 20 of them the tool also shows a real example that begins with a reset. Three
of these mistakes are real bugs that this project had.

What is *not* proven: the instructions themselves (layers 1 to 3 test them), and faults on IN
instructions, where the program is supposed to see a wrong bit.

## 5. Gates

The same tests run on the netlist of the finished layout: 35,648 gates, with the clock tree, the clock
gates and all delay gates, and with the cell models of the factory. **All 37 tests pass** (seed 1).
The 38th, `lockstep_random_programs`, looks into the modules of the chip. A netlist has no modules any
more, so this test skips itself. `lockstep_through_the_pins` ran on these gates with the seeds 1 to 5:
about 200,000 clocks, all output pins compared in each clock, no difference.

These gates have no delays in the simulation. The delays are the job of the timing tool. It checks
every path with the real wires, for a slow, a typical and a fast chip, and finds no violation.

This layer is not a formality. It found the most interesting bug of the project: when an open
drain pin was let go, value and enable changed in the same clock. In the Verilog simulation this
is invisible. With real gates, the pin could push the wire high for a moment, a fault that
nobody had ordered. `src/pads.v` has two rules against it now, and `pins.v` proves them.

## 6. Sabotage

A test that never fails is worthless. So `test/sabotage.py` finds all places in the Verilog where a
small mistake is possible (968 places: `==` becomes `!=`, a number is wrong by one, an assignment is
missing, a condition is turned around, and so on). It takes some of them by chance, builds the
broken chip, and looks if a test fails.

**The result for the final chip** (`python sabotage.py --count 100 --seed 2`):

| | |
|---|---|
| Mistakes tried | 100 |
| Noticed | 85 (79 by the lockstep tests, most of them within seconds, and 6 by the fault and host tests) |
| Not noticed | 15 |

Each of the 15 was checked by reading the code. In 14 cases, a value after a reset or a stop is
wrong, but it is overwritten before anything can use it. In one case, the wrong default value is
overwritten by the next lines. So none of the 15 changes what the chip does.

**It found real holes before that.** In the first round, two mistakes were not noticed although they
matter: two registers had no reset value or a wrong one. No test had ever compared the registers
after a reset. The test `host_reset_values` exists because of this. It also does a second reset
after filling everything with other values, because after power-up a simulation can hide this kind of
mistake. In the second round, a broken read of the global registers was not noticed, because no test
had read RUN and LOOP back. Now `host_registers_random` does it.

## Bugs that this work found

In the chip (the last two were found last, and they are the most instructive ones):

| Bug | Found by |
|---|---|
| MARK came one clock before the wrong bit | fault test |
| An open drain pin could push high when it was let go | gates |
| A CTL write in the same clock as the begin of an endless freeze was lost, so the lane stayed frozen | lockstep |
| After a freeze, a glitch took its length from the wrong order | lockstep |
| A word that arrived just after the host was shown "empty" got lost | reading the design again, then a directed test |
| The slowest path was too slow for a hot chip with low voltage (8.7 ns) | timing check after the layout |

In the example programs:

| Bug | Found by |
|---|---|
| I2C controller: START and STOP were too fast for 100 kHz | time check in the I2C model |
| SPI device: the first bit came too late | SPI test at high speed |
| CAN: a missing `sync` | the LATE warning of the chip itself |
| CAN: the error frame of another node was taken for an ACK | fault test |

## What is not verified

* No test ran on real silicon, because the chip does not exist yet. `sw/demo_board.py` was
  tested with the simulated chip and with a fake board library.
* The device models were written by the same author as the chip. If a protocol rule was
  misunderstood, model and program can be wrong together. The best protection would be a test
  against real parts.
* The analog side (voltages, edges, noise) is not simulated.
* Metastability is not simulated. The design uses the usual two flip-flops for each input.

## Run it yourself

```
cd test
make                                   # all tests, always the same random numbers
make TEST_SEED=random                  # new random numbers
make TEST_SCALE=10                     # ten times as many random rounds
make soak                              # ten complete runs with new numbers
cd ../formal && make && make break     # the proofs, and the test of the proofs
cd .. && python -m pytest sw           # assembler, host library, board script
```
