# Murphy: instructions, registers and host port

This is the reference. The Verilog in `src/` and the Python model in `sw/murphy_model.py`
were both written to follow it, and a test compares them in every clock.

## 1. What one lane looks like

The chip has 4 lanes. Each lane is a complete small machine and shares nothing with the
other lanes except the chip pins. So one lane can never disturb the timing of another.

| Part | Size | What it is for |
|---|---|---|
| Program | 64 words of 16 bits | The host loads it. It can be replaced at any time. |
| `x`, `y` | 16 bits | Counters and work values. |
| `osr` | 16 bits | Output shift register. `out` takes bits from it. |
| `isr` | 16 bits | Input shift register. `in` puts bits into it. |
| `crc` | 16 bits | Running checksum over the bits that go out or come in. |
| `bit` | 1 bit | The last bit that `out` sent or `in` read. |
| `pc` | 6 bits | The address of the current instruction. |
| P0 to P3 | 4 pins | The pins of the program. The host decides which chip pins they are. |
| Tick | 16-bit counter | The bit clock: one tick every PERIOD clocks. |
| Queues | 8 words each way | To the host and from the host. |

When a lane stops (RUN bit = 0), all registers in this table go to 0 except the program
and the queues, and all four pins are let go.

## 2. Timing

1. **One instruction takes one clock.** It takes longer only when it has to wait: for a
   tick (T flag), for a pin (`wait`), or for a queue (`pull`, `push`).
2. **The T flag** (written `t` in front of an instruction) means: wait for the next tick,
   then run. If the tick already came and is not used yet, run at once.
3. **Pins change 2 clocks after the instruction runs.** This is the same for all pins, so
   the distance between two edges is exact. (One exception: a push-pull pin that was let
   go and is now driven high needs 1 clock more. Its value has to be right before its
   driver turns on.)
4. **Inputs arrive 2 to 3 clocks late**, because two flip-flops make them safe.
5. **LATE warning:** if a program reaches a T instruction and the tick came earlier than
   in this very clock, the program missed its deadline. The warning LATE is set.
   After something of unknown length (`pull`, `wait`) use `sync` before the next T.

PERIOD 0 and 1 both mean: one tick in every clock.

## 3. Instruction word

| Bits | Meaning |
|---|---|
| 15:12 | operation |
| 11 | T flag |
| 10:9 | fault label, 0 = none (only for operations 0 to 4) |
| 8:0 | depends on the operation |

| Number | Name | Bits 8:0 (or 10:0) |
|---|---|---|
| 0 | SYS | [2:0] 0 `nop`, 1 `sync`, 2 `sync half`, 3 `crc on`, 4 `crc off` |
| 1 | PIN | [8] side action used, [7:6] side pin, [5:4] side action, [3:2] pin, [1:0] action |
| 2 | OUT | [8:4] side action as in PIN, [3:2] pin, [1] 1 = msb first, [0] 1 = no pin |
| 3 | IN | [8:4] side action as in PIN, [3:2] pin, [1] 1 = msb first |
| 4 | WAIT | [3:2] pin, [0] level |
| 5 | JMP | [10:7] condition, [6] 1 = jump if the condition is false, [5:0] address |
| 6 | JB | [10:7] bit number, [6] value, [5:0] address |
| 7 | SET | [8] 0 = `x`, 1 = `y`, [7:0] value |
| 8 | MOV | [8:6] calculation, [5:3] target, [2:0] source |
| 9 | PULL | none |
| 10 | PUSH | [0] 1 = drop |
| 11 to 15 | | not used. The lane stops there and sets the warning ILLEGAL. |

SYS numbers 5 to 7 are ILLEGAL too. The word 0x0000 is `nop`.

## 4. The instructions

**`nop`** does nothing for one clock. `t nop` waits for one tick.

**`sync`** restarts the bit clock: the next tick comes after a full PERIOD. `sync half`
restarts it with half a PERIOD (rounded down). A tick that was not used is forgotten.
UART reception uses `sync half` to look at the middle of each bit.

**`pin a=ACTION [, b=ACTION]`** changes one or two pins in the same clock.
Actions: `0` low, `1` high, `z` let go, `~` toggle. After `z` the pin counts as 1, so the
next toggle drives it low.

**`out a, lsb|msb [, b=ACTION]`** sends one bit of `osr` to pin `a`. The bit is also
stored in `bit`. The side action on pin `b` happens in the same clock.
* `lsb`: sends bit 0, then shifts right.
* `msb`: sends bit WIDTH-1, then shifts left.
* `out none, lsb|msb` shifts and sets `bit`, but touches no pin.

**`in a, lsb|msb [, b=ACTION]`** reads pin `a` into `isr` and into `bit`.
* `msb`: shifts left, the new bit goes into bit 0.
* `lsb`: shifts right, the new bit goes into bit WIDTH-1.

In both cases a complete word ends up in bits WIDTH-1 to 0.

**`wait a=0|1`** waits until the pin has this level.

**`jmp LABEL`** jumps always. **`jmp COND, LABEL`** jumps if the condition is true:

| Number | Condition | True when |
|---|---|---|
| 0 | (none) | always |
| 1 | `bit` | the last bit was 1 |
| 2 | `djnz x` | `x` is not 0 after 1 was subtracted from it |
| 3 | `djnz y` | the same with `y` |
| 4 | `x==0` | |
| 5 | `y==0` | |
| 6 | `isr==y` | |
| 7 | `x==y` | |
| 8 | `txempty` | there is no word from the host |
| 9 | `rxfull` | there is no room for a word to the host |
| 10 | `tick` | a tick came and was not used yet |
| 11 | `crc==0` | the checksum is 0 |
| 12 to 15 | pin name | P0 to P3 is high |

A `!` in front turns a condition around: `jmp !bit, LABEL`. For pins, `jmp a=0, LABEL`
works too.

**`djnz x|y, LABEL`** subtracts 1 and jumps if the result is not 0. With `set x, 8` before
the loop, the loop runs 8 times. **`djz x|y, LABEL`** is the opposite (bit 6 = 1): it
subtracts 1 and jumps if the result is 0.

**`jb N, LABEL`** jumps if bit N of `y` is 1. `jb !N, LABEL` jumps if it is 0.

**`set x|y, VALUE`** loads a number from 0 to 255.

**`mov TARGET, SOURCE`** and its family. First the calculation, then the target gets it:

| Number | Name | Result |
|---|---|---|
| 0 | `mov` | source |
| 1 | `not` | every bit of the source inverted |
| 2 | `add` | target + source |
| 3 | `sub` | target - source |
| 4 | `and` | target AND source |
| 5 | `or` | target OR source |
| 6 | `xor` | target XOR source |
| 7 | `swap` | source with its two bytes exchanged |

| Number | Target | Source |
|---|---|---|
| 0 to 3 | `x`, `y`, `osr`, `isr` | the same |
| 4 | `pc` (a jump to a calculated address) | `zero` |
| 5 | `pins`: the values of P3 to P0. Pins that were let go stay free. | `pins`: the levels on the wires |
| 6 | `period`: the program changes its own speed | `time`: clocks until the next tick |
| 7 | `crc` | `crc` |

`pc` as a target value means the address of this instruction. If the host writes PERIOD in
the same clock as the program, the host wins.

**`pull`** waits for a word from the host and puts it into `osr`.

**`push`** gives `isr` to the host and sets `isr` to 0. If the queue is full it waits.
**`push drop`** never waits: if the queue is full, the word is lost and the warning LOST
is set.

**`crc on`**, **`crc off`**: while it is on, every `out` and `in` feeds its bit into the
checksum. Rule for one bit: `f = crc[0] XOR bit`, then `crc` shifts right by one, and if
`f` is 1, `crc = crc XOR POLY`. POLY is the polynomial in its mirrored form.
After the last data bit, send the checksum with `mov osr, crc` and `out ..., lsb`. This
is the right order on the wire for every usual CRC, also for the "msb first" ones,
because the register holds their checksum mirrored. POLY = 1 gives a parity bit.

## 5. Traps and watchdog

A **trap** makes the program jump, no matter what it is doing, also when it waits.

| Bits | TRAP0, TRAP1 |
|---|---|
| 15 | 1 = on |
| 14 | edge: 1 = rising, 0 = falling |
| 13:12 | the pin with this edge |
| 11 | 1 = a second pin must have a level |
| 10 | this level |
| 9:8 | the second pin |
| 5:0 | jump address |

The instruction that was waiting or about to run is given up. If two traps happen before
the program could jump, the newer one counts. If both happen in the same clock, TRAP0
counts.

The **watchdog** (WDOG) counts ticks while one `wait` instruction waits for its pin. After
16 x WDOG[9:0] ticks it sets the warning HANG and jumps to WDOG[15:10]. A limit of 0 turns
it off. This is how a test program notices that the other device is dead.

## 6. Faults

Give an instruction a label, for example `t out tx, lsb @DATA`. The label costs no time
and changes nothing by itself. Three labels (numbers 1 to 3) are possible in a program.

An **event** is one labelled instruction that is ready to run. Each lane has two **slots**.
A slot counts the events of one label and makes a fault at the ones that you choose.

| Bits | F0_CTL, F1_CTL |
|---|---|
| 15 | 1 = armed. Every write also sets the count to 0. |
| 13:12 | action: 0 FLIP, 1 DROP, 2 STRETCH, 3 GLITCH |
| 11:10 | mode: 0 ONCE, 1 EVERY, 2 RANDOM, 3 FROM |
| 9:8 | label |

| Mode | Which events are hit |
|---|---|
| ONCE | event number WHEN (the first is 0). Then the slot disarms itself. |
| EVERY | event number WHEN, and again after every WHEN+1 events |
| RANDOM | each event with a chance of WHEN / 65536 |
| FROM | event number WHEN and all later ones: broken for good |

| Action | On `pin` | On `out` | On `in` | On `wait` and SYS |
|---|---|---|---|---|
| FLIP | drives the opposite value | sends the opposite bit | reads the opposite bit | nothing |
| DROP | the pin does not change | the bit is used up, the pin does not change | the bit is not read | nothing |
| STRETCH | the lane freezes for LEN, then the instruction runs | same | same | same |
| GLITCH | a short false pulse on the pin | same | same | `wait`: same, SYS: nothing |

* Faults touch only the main pin of an instruction, never the side action.
* The `crc` sees the bit that should have been sent. So a flipped bit gives a message whose
  checksum is wrong, like a disturbance on a real wire.
* `z` (let go) with FLIP drives the pin low.
* **STRETCH**: LEN[13:0] x 1, 16, 256 or 4096 clocks, chosen by LEN[15:14]. The bit clock
  stops too. LEN[13:0] = 0 freezes the lane until the host writes F0_CTL or F1_CTL.
* **GLITCH**: LEN[15:8] clocks after the pin change, the pin is inverted for LEN[7:0]
  clocks. The program goes on meanwhile. A pin that is let go and not open drain gets no
  glitch, because nothing drives it. A new glitch replaces an old one.
* If both slots stretch (or both glitch) the same event, slot 0 decides the length.
* If a stretch and another fault hit the same event, the other fault comes after the
  freeze.

**Report.** HITS counts the events that were hit. LOG holds the event number of the last
one (in mode EVERY it is always WHEN). The chip pin MARK goes high in the same clock in
which the wrong bit appears on its pin, and stays high for 16 clocks. Use it as a trigger
for an oscilloscope. For a STRETCH it marks the moment when the pin should have changed.

**Random numbers.** Each lane has a generator: `r ^= r << 7; r ^= r >> 9; r ^= r << 8` with
16 bits. An event is hit if r is smaller than WHEN. A new number is made only after an
event of a random slot. So the same SEED gives the same faults every time, at any speed.
Slot 1 looks at the same number with its bits mirrored. SEED 0 is stored as 1.

## 7. Registers

Address bits of the host port: [9] global, [8:7] lane, [6] program memory, [5:0] number.

**Global (address 0x200 + number)**

| Number | Name | Meaning |
|---|---|---|
| 0 | ID | read only: 0x4D, then 4 bits number of lanes, then 4 bits version |
| 1 | RUN | one bit for each lane. Lanes that are set in one write start in the same clock. |
| 2 | LOOP | one bit for each uio pin: 1 = the lanes see the wire inside the chip, with a pull-up |

**Lane (address lane x 0x80 + number)**

| Number | Name | Meaning |
|---|---|---|
| 0 | QUEUE | write: a word for the program. Read: a word from it (0 if there is none). |
| 1 | STATUS | see below |
| 2 | PERIOD | clocks per tick |
| 3 | PINS_A | low byte P0, high byte P1 |
| 4 | PINS_B | low byte P2, high byte P3 |
| 5 | WIDTH | bits per word for `out msb` and `in lsb`, 0 means 16 |
| 6, 7 | TRAP0, TRAP1 | see part 5 |
| 8 | WDOG | see part 5 |
| 9 | POLY | the CRC polynomial, mirrored |
| 10 to 12 | F0_CTL, F0_WHEN, F0_LEN | fault slot 0 |
| 13 to 15 | F1_CTL, F1_WHEN, F1_LEN | fault slot 1 |
| 16 | HITS | number of faults. A write sets HITS and LOG to 0. |
| 17 | LOG | event number of the last fault, read only |
| 18 | PC | read only, 0 while the lane is stopped |
| 19 | SEED | the random number |
| 20 to 24 | X, Y, OSR, ISR, CRC | read only, to look inside a running program |

**Program (address lane x 0x80 + 0x40 + word number).** Write at any time. Read only while
the lane is stopped (a running lane shows its current instruction).

**After a reset** all registers and all program words are 0, except WIDTH = 8 and SEED = 1. All
lanes are stopped and all pins are let go. A program word 0 is the instruction `nop`.

**Pin setting byte:** [3:0] place, [4] open drain, [5] invert.

| Place | Input | Output |
|---|---|---|
| 0 to 7 | uio[0] to uio[7] | uio[0] to uio[7] |
| 8 to 10 | ui[0] to ui[2] (host port) | none |
| 11 to 15 | ui[3] to ui[7] | uo[3] to uo[7] |

Open drain: the value 0 drives the wire low, the value 1 lets it go. "Invert" is not for
open drain pins. If several pins or lanes drive one place, 0 wins. An output pin uo[3] to
uo[7] that nobody drives is high.

**STATUS**

| Bits | Read | Write 1 to |
|---|---|---|
| 3:0 | words waiting for the host | bit 0: empty this queue |
| 7:4 | words waiting for the program | bit 4: empty this queue |
| 8 | RUNNING | |
| 9 | LATE: the program missed a tick | clear it |
| 10 | ILLEGAL: not an instruction | clear it |
| 11 | LOST: `push drop` lost a word | clear it |
| 12 | OVER: the host wrote into a full queue | clear it |
| 13 | HANG: the watchdog ended a `wait` | clear it |
| 15 | FROZEN: a STRETCH is going on | |

The chip pin IRQ is high while a word waits for the host or a warning is set.

## 8. Host port

SPI mode 0, most significant bit first, CS low for one transfer. The SPI clock can be up
to clk / 10 (5 MHz with a 50 MHz clock).

1. First word: bit 15 = 1 for write, 0 for read. Bits 9 to 0 are the address.
2. Then data words of 16 bits. The address goes up by one after each word (only its lower
   6 bits). The register QUEUE stays, so many words can go into or come from one queue in
   one transfer.

A word that is cut off by CS is ignored. A queue word counts as read at the first clock
edge of its transfer. If the queue is empty when the transfer of a word begins, the host gets
0 and nothing is taken away, even if a word arrives a moment later. It comes with the next
read.

## 9. Assembler

`python sw/murphy_asm.py programs/uart_tx.asm -D PERIOD=434 --json uart_tx.json`

| Line | Meaning |
|---|---|
| `; text` | comment |
| `.program NAME` | name for the listing |
| `.def NAME VALUE` | a constant. `-D NAME=VALUE` replaces it. |
| `.period EXPR`, `.width EXPR`, `.poly EXPR` | registers PERIOD, WIDTH, POLY |
| `.pin NAME p0 uio7 [od] [inv]` | a pin name, its number, its place, its options. `inv=EXPR` works too. |
| `.site NAME 1` | a fault label, number 1 to 3 |
| `.trap rise A goto L`, `.trap fall A if B=1 goto L` | the first one is TRAP0, the second TRAP1 |
| `.watchdog EXPR goto L` | the limit in units of 16 ticks |
| `.if EXPR`, `.else`, `.endif` | use the lines between them only if EXPR is not 0 |
| `label:` | an address. `set x, label` puts it into a register. |
| `t INSTRUCTION @LABEL` | T flag in front, fault label at the end. Both are optional. |

EXPR can use numbers, constants and `+ - * / % << >> & | ^ ~ ( )`. Division gives a
whole number.
