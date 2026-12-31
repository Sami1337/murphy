; SPI target (slave), mode 0, 8 bits, most significant bit first.
; The chip plays a device, for example a sensor or a memory. Your controller talks to it.
; Host: put the bytes that the controller should read in the queue. If the queue is empty,
;   the chip sends 0x00.
; Host: read one word for every byte that came in on MOSI.
; The program follows the edges of the controller, so it needs no speed setting.
; At 50 MHz: SCK up to 2.9 MHz, and CS must be low 240 ns before the first SCK edge.

.program spi_target
.width 8
.pin  sck  p0 uio3
.pin  mosi p1 uio1
.pin  miso p2 uio2
.pin  cs   p3 uio0

.site DATA 1                 ; every bit on MISO
.site IN   2                 ; every bit that we read from MOSI

.trap fall cs goto byte      ; CS low: a transfer begins
.trap rise cs goto idle      ; CS high: stop at once, also in the middle of a byte

idle:   pin miso=z           ; let go of MISO, another device may use it
        mov isr, zero        ; forget a byte that was cut off
        mov osr, zero
rest:   jmp rest

byte:   jmp txempty, first   ; nothing in the queue: osr is 0 here, so we send 0x00
        pull
first:  set x, 8
bit:    wait sck=0           ; mode 0: MISO changes while SCK is low
        out miso, msb  @DATA
        wait sck=1           ; and both sides read when SCK goes high
        in  mosi, msb  @IN
        djnz x, bit
        push drop            ; the byte is complete
        jmp byte             ; get the next one ready while SCK is still high
