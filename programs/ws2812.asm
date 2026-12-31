; WS2812 LEDs ("NeoPixel"): one wire, and the length of each pulse is the data.
; Host: put the colour bytes in the queue, in the order green, red, blue for every LED.
; Leave the queue empty for more than 50 us (newer LEDs: 280 us) to show the colours.
; 1 tick = a third of a bit: 21 clocks = 420 ns. A 0 is high for 1 tick, a 1 for 2 ticks.

.program ws2812
.def  PERIOD 21
.period PERIOD
.width  8
.pin  led p0 uo5

.site DATA 1                 ; every data bit

        pin led=0
next:   pull
        set x, 8
        sync
bit:  t pin led=1
      t out led, msb   @DATA ; a 1 stays high, a 0 goes low already
      t pin led=0
        djnz x, bit
        jmp next
