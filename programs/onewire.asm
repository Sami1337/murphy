; 1-Wire controller, for example for the temperature sensor DS18B20.
; One open drain wire carries everything. The controller starts every bit by pulling low.
; Host: one word for every byte. To read a byte, send 0xFF. Bit 8 = 1 means: no byte, but
;   a reset pulse.
; Host: read one word for every word: the byte as seen on the wire. After a reset:
;   0x00 = a device answered, 0x80 = nobody is there.
; 1 tick = 5 us: 250 clocks at 50 MHz.

.program onewire
.def  PERIOD 250
.period PERIOD
.width  8
.pin  d p0 uio5 od

.site DATA  1                ; every bit that we write
.site SLOT  2                ; the beginning of every bit
.site RESET 3                ; every reset pulse

next:   pull
        mov y, osr
        jb  8, reset

        set x, 8
bit:    sync
        pin d=0        @SLOT
      t out d, lsb     @DATA ; after 5 us: a 1 lets the wire go, a 0 keeps it low
      t nop
        in  d, lsb           ; after 10 us: what does the device say?
        set y, 11
hold: t djnz y, hold         ; until 65 us
        pin d=1
      t djnz x, bit          ; 5 us rest between two bits
        push
        jmp next

reset:  sync
        pin d=0        @RESET
        set y, 100
low:  t djnz y, low          ; 500 us low
        pin d=1
        set y, 14
look: t djnz y, look         ; 70 us later a device must pull the wire low
        in  d, lsb
        set y, 90
rest: t djnz y, rest         ; and 450 us later the wire is free again
        push
        jmp next
