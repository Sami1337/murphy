; UART receiver: 8 data bits, no parity, 1 stop bit.
; Host: read one word for every character. Bits 0 to 7 are the data.
; Bit 8 is the stop bit: 1 = good, 0 = the character is broken.
; 1 tick = 1 bit.

.program uart_rx
.def  PERIOD 434
.def  BITS   8
.period PERIOD
.width  BITS+1               ; data and stop bit together
.pin  rx p0 ui3              ; the UART input of the demo board

.site DATA 1                 ; event 8 of each character is the stop bit

idle:   wait rx=1            ; the line must rest first
        wait rx=0            ; the start bit begins
        sync half            ; the next tick is in the middle of the start bit
      t jmp rx=1, idle       ; high again? It was only noise
        set x, BITS+1
bit:  t in rx, lsb   @DATA   ; look at every bit in its middle
        djnz x, bit
        push drop            ; never wait here, or we miss the next character
        jmp idle
