; SPI controller (master), modes 0 to 3, 8 bits, most significant bit first.
; Host: put one word in the queue for every byte.
;   bits 0 to 7: the byte to send
;   bit 8:       1 = last byte of the transfer, CS goes high after it
; Host: read one word for every byte: the byte that came back on MISO.
; 1 tick = half an SCK period. PERIOD = clock / (2 x SCK), here 1 MHz at 50 MHz.
; Mode 0: CPOL 0 CPHA 0.  Mode 1: 0 1.  Mode 2: 1 0.  Mode 3: 1 1.

.program spi_controller
.def  PERIOD 25
.def  CPOL   0
.def  CPHA   0
.def  BITS   8
.period PERIOD
.width  BITS
.pin  sck  p0 uio3 inv=CPOL  ; the program thinks in CPOL 0, the pin setting swaps it
.pin  mosi p1 uio1
.pin  miso p2 uio2
.pin  cs   p3 uio0

.site DATA 1                 ; every bit on MOSI
.site CLK  2                 ; every second clock edge. Drop it to lose a clock pulse.
                             ; (CPHA 1, last bit of a byte: the pulse gets longer instead,
                             ; because SCK goes back to rest after every byte)
.site IN   3                 ; every bit that we read from MISO

        pin cs=1, sck=0
next:   pull
        mov y, osr           ; y remembers bit 8, osr will be shifted away
        pin cs=0
        set x, BITS
        sync
bit:  t out mosi, msb, sck=CPHA @DATA
      t pin sck=1-CPHA          @CLK
        in  miso, msb           @IN
        djnz x, bit
      t pin sck=0
        push
        jb  !8, next         ; not the last byte: keep CS low
      t pin cs=1
      t jmp next             ; keep CS high for at least one tick
