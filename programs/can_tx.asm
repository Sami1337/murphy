; CAN transmitter (classic CAN 2.0, 11-bit and 29-bit identifiers).
; The chip adds the stuff bits and the checksum, watches the bus while it sends, and
; reports if another node said "I got it" (ACK).
;
; Host: the bits from the start bit to the last data bit, most significant bit first,
;   up to 15 bits in every word. After the last bit of a word comes a marker bit 1 and then
;   only zeros. A word 0 ends the message. The function can_words() in
;   sw/murphy_protocols.py does all this.
; Host: read one word for every message:
;   5 = acknowledged (the bits 1, 0, 1 around the ACK slot)
;   7 = nobody acknowledged (1, 1, 1)
;   0 to 4, 6 = another node complained: it pulled the wire low for several bits
;   8 = the wire was not what we sent: another node won, or the bus is broken. After an 8
;       the program stops. Empty the queue and start the lane again.
; 1 tick = a quarter of a bit: 25 clocks = 500 kbit/s at 50 MHz.

.program can_tx
.def  PERIOD  25
.def  MONITOR 1              ; 0 = do not watch the bus. Needed to flip a 1 into a 0,
                             ; or the program sees its own wrong bit and stops.
.period PERIOD
.width  16
.poly   0x4CD1               ; the CAN polynomial 0x4599, mirrored
.pin  tx p0 uio4 od          ; with a transceiver chip: tx goes to TXD
.pin  rx p1 uio4             ; and rx is another pin that comes from RXD

.site BIT   1                ; every bit up to the end of the checksum, without stuff bits
.site STUFF 2                ; every stuff bit

start:  pull
        sync
idle:   set x, 44            ; 44 ticks = 11 bits of silence: the bus is free
quiet:  jmp rx=0, idle
      t djnz x, quiet
        mov crc, zero
        set y, data          ; "send" jumps back to the address in isr
        mov isr, y
        crc on

data:   mov x, osr
        add x, x             ; is only the marker left in this word?
        jmp x==0, refill
        out none, msb        ; the next bit goes into "bit" and into the checksum
        jmp send
refill: pull
        mov x, osr
        jmp x!=0, data

        crc off              ; all bits are sent, now the 15 bits of the checksum
        mov osr, crc
        set x, sum
        mov isr, x
        set x, 15
more:   out none, lsb
        jmp send
sum:    djnz x, more

      t pin tx=1             ; a rest bit, the ACK slot, another rest bit
        mov isr, zero
        set x, 3
        set y, 3             ; look at each of them at 75 %
ack:  t djnz y, ack
        in  rx, msb
        set y, 4
        djnz x, ack
        push
        jmp start

; Send "bit". After five equal bits, send one opposite bit (a stuff bit).
; y counts down from 5 while the bits are equal.
send:   jmp bit, one
        jmp rx=0, zero       ; the wire still shows the last bit. The same again?
        set y, 5
zero: t pin tx=0       @BIT
      t nop
      t nop
      t jmp count
one:    jmp rx=1, high
        set y, 5
high: t pin tx=1       @BIT
      t nop
      t nop
.if MONITOR
      t jmp rx=0, lost       ; we let the wire go, but somebody pulls it low
.else
      t nop
.endif
count:  djnz y, back
        set y, 4
      t pin tx=~       @STUFF
      t nop
      t nop
      t nop
back:   mov pc, isr

lost:   pin tx=1
        set x, 8
        mov isr, x
        push
stop:   jmp stop
