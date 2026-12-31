; UART transmitter: 8 data bits, no parity, 1 stop bit.
; Host: put one byte in the queue for every character.
; 1 tick = 1 bit. PERIOD = clock / baud rate, for example 50 MHz / 115200 = 434.

.program uart_tx
.def  PERIOD 434
.def  BITS   8
.period PERIOD
.width  BITS
.pin  tx p0 uo4              ; the UART output of the demo board

.site DATA  1                ; event 0 is the first bit of the first byte
.site START 2                ; event 0 is the first start bit
.site STOP  3

        pin tx=1             ; the line rests high
next:   pull                 ; wait for a byte
        sync                 ; the bit clock starts now
        pin tx=0     @START
        set x, BITS
bit:  t out tx, lsb  @DATA   ; UART sends bit 0 first
        djnz x, bit
      t pin tx=1     @STOP
      t jmp next             ; give the stop bit its full length
