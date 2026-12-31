<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Murphy is a small programmable engine for pin protocols. It speaks UART, SPI, I2C, JTAG, PS/2,
WS2812, 1-Wire and CAN only by changing its program. Its special job: it makes mistakes on
purpose, at the exact bit that you choose. So you can test if your device survives a flipped
bit, a missing ACK or a clock that stands still.

![Block diagram](architecture.png)

The chip has four lanes that work at the same time. Each lane has:

* a program memory of 64 words, and an engine that does one instruction in one clock,
* a bit clock, so all edges come at exact times,
* two traps that jump when something happens on the pins (for example an I2C START), and a
  watchdog for a device that never answers,
* two queues of 8 words to and from the host,
* a checksum unit with a free polynomial,
* a fault unit with two orders.

Some instructions carry a label, for example `@ACK`. A label costs no time. The fault unit
counts the labels and breaks the one that you ordered: FLIP the bit, DROP the action, STRETCH
the time, or add a short GLITCH. It can do this once, every n-th time, from a point on, or by
chance with a seed that makes it repeatable. The program is not changed. The pin MARK goes up
in the same clock as the mistake.

The host loads programs and orders through a small SPI port (mode 0, most significant bit
first, at most clock / 10). A transfer begins with one address word, and then come 16 bit data
words:

| Address bits | Meaning |
|---|---|
| 15 | 1 = write, 0 = read |
| 9 | 1 = global registers: 0 ID (0x4D41), 1 RUN (one bit for each lane), 2 LOOP |
| 8, 7 | the lane |
| 6 | 1 = program memory, 0 = registers |
| 5 to 0 | the number of the word or register |

All instructions and registers are described in `docs/ISA.md` in the repository.

## How to test

**Step 1: without any other part.** In this test lane 0 plays an I2C controller and lane 1
plays an I2C device. The wires stay inside the chip (register LOOP). Copy
`sw/murphy_host.py`, `sw/murphy_protocols.py` and `sw/demo_board.py` to the demo board and type
in the MicroPython prompt:

```
import demo_board
demo_board.main()
```

It reads the ID, tests the program memory of all lanes, sends and reads bytes over I2C, and then
makes three mistakes: a missing ACK, a flipped bit and a stretched clock. Every line must begin
with `ok`, and the last line is `0 problems`.

**Step 2: see it.** Connect a logic analyser to `uio[6]` (SCL), `uio[7]` (SDA) and `uo[1]`
(MARK). Trigger on MARK. The mistake is in the middle of the picture.

**Step 3: test your own device.** Example: is your I2C driver able to live with a missing ACK?

1. Connect SDA and SCL of your board to `uio[7]` and `uio[6]`, and connect the grounds.
2. Load the program `i2c_target` into a lane and start it. Murphy is now a device with address
   0x50.
3. Let your driver read from it. It works.
4. Order a mistake, for example "drop ACK number 1", and let your driver read again.
5. Read the register HITS to be sure that the mistake was made. Then look at your driver: did
   it notice the problem, did it try again, or does it hang?

The programs use these pins, and you can choose others with the registers PINS_A and PINS_B:

| Protocol | Pins |
|---|---|
| UART | `ui[3]` RX, `uo[4]` TX |
| SPI | `uio[0]` CS, `uio[1]` MOSI, `uio[2]` MISO, `uio[3]` SCK |
| I2C | `uio[6]` SCL, `uio[7]` SDA |
| JTAG, PS/2, WS2812, 1-Wire, CAN | written at the top of each file in `programs/` |

The clock is 50 MHz. A slower clock works too, but then all times get longer: change PERIOD.

The chip forgets the program when it loses power or when another project is selected. Load it
again after that.

## External hardware

None is needed for the first test.

* For I2C and 1-Wire: pull-up resistors, for example 4.7 kOhm to 3.3 V. Many modules have them.
* For CAN: a 3.3 V CAN transceiver, for example SN65HVD230. It needs two pins, so give the
  program pins `tx` and `rx` two different places.
* For parts with 5 V signals (PS/2 ports of old computers, some WS2812 LEDs): a level shifter.
  The pins of the chip are made for 3.3 V.
