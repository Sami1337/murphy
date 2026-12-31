; PS/2 device: the chip plays a keyboard or a mouse.
; Host: put one byte in the queue for every byte to send (for a keyboard: scan codes).
; A frame has 11 bits: start 0, 8 data bits (bit 0 first), odd parity, stop 1. The device
; makes the clock, and the computer reads the data line when the clock falls.
; 1 tick = a quarter of a bit: 1000 clocks = 20 us, so the clock runs at 12.5 kHz.

.program ps2_device
.def  PERIOD 1000
.period PERIOD
.poly   1                    ; a checksum with this polynomial is a parity bit
.pin  data p0 uio4 od
.pin  clk  p1 uio5 od

.site BIT 1                  ; events of one frame: 0 start, 1 to 8 data, 9 parity, 10 stop
.site CLK 2                  ; every falling edge of the clock

        pin data=1, clk=1
next:   pull
        mov x, osr           ; keep a copy of the byte
        set y, 1
        mov crc, y           ; start at 1: this makes the parity odd
        crc on
        set y, 8
count:  out none, lsb        ; the checksum eats the 8 bits, no pin moves
        djnz y, count
        crc off

        swap y, crc          ; build the frame in y. The parity goes to bit 8
        or   y, x            ; the data are in bits 0 to 7
        set  x, 2
        swap x, x
        or   y, x            ; the stop bit in bit 9
        add  y, y            ; move everything up by one: bit 0 is now the start bit 0
        mov  osr, y

        set x, 11
        wait clk=1           ; the computer may hold the clock low. Then we have to wait
        sync
bit:  t out data, lsb  @BIT
      t pin clk=0      @CLK
      t nop
      t pin clk=1
        djnz x, bit
        jmp next
