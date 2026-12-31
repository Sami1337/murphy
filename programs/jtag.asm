; JTAG controller (IEEE 1149.1): it moves bits through the test port of a chip.
; Host: each word in the queue holds 8 clock pulses, two bits for each pulse:
;   bit 0: TMS of pulse 1, bit 1: TDI of pulse 1, bit 2: TMS of pulse 2, and so on.
; Host: read one word for every word: bits 0 to 7 are TDO of the 8 pulses.
; 1 tick = half a TCK period, here 1 MHz at 50 MHz.

.program jtag
.def  PERIOD 25
.period PERIOD
.width  8
.pin  tck p0 uio0
.pin  tms p1 uio1
.pin  tdi p2 uio2
.pin  tdo p3 uio3

.site DATA 1                 ; every TDI bit
.site MODE 2                 ; every TMS bit. A flip here sends the chip into a wrong state
.site IN   3                 ; every TDO bit

        pin tck=0, tms=1
next:   pull
        sync
        set x, 8
bit:  t out tms, lsb, tck=0  @MODE
        out tdi, lsb         @DATA
      t in  tdo, lsb, tck=1  @IN
        djnz x, bit
      t pin tck=0
        push
        jmp next
