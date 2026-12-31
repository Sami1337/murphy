; I2C controller (master). It talks to your device and can make mistakes while it does.
;
; On I2C a byte is 9 clock pulses: 8 data bits and the ACK. Both sides can only pull
; the line low. So this program sends 9 bits and listens to the line at the same time.
; To read a byte, it sends 1s (that is: it lets the line go) and the device pulls.
;
; Host: one word in the queue for every byte:
;   bits 8 to 1: the byte to send, or 0xFF to read
;   bit 0:       1 to listen for the ACK (write, or the last byte of a read), 0 to give one
;   bit 9:       1 = START before this byte
;   bit 10:      1 = STOP after this byte
; Host: read one word for every byte: bits 8 to 1 as seen on the wire, bit 0 = 0 for ACK.
; Bit 9 = 1 means: the device held the clock too long and the watchdog gave up.
; 1 tick = a quarter of a bit. At 50 MHz: 125 clocks = 99 kHz, 33 clocks = 362 kHz.
; (33 is the smallest value that keeps the clock low for 1.3 us, as fast mode wants.)

.program i2c_controller
.def  PERIOD 125
.def  PATIENCE 63            ; x 16 ticks: how long the device may hold the clock
.period PERIOD
.width  9
.pin  sda p0 uio7 od
.pin  scl p1 uio6 od

.site DATA  1                ; every bit that we send. Event 8, 17, 26... are the ACK bits
.site CLK   2                ; every time the clock goes up. Stretch it or lose a pulse
.site START 3                ; every START

.watchdog PATIENCE goto dead

next:   pull
        mov y, osr           ; y keeps bits 9 and 10
        sync
        jb  !9, byte         ; no START wanted
      t pin sda=1            ; START: both lines high, then SDA falls first
      t pin scl=1
        wait scl=1
        sync
      t nop                  ; the standard wants 4.7 us here at 100 kHz: 2 ticks
      t pin sda=0      @START
      t nop                  ; and 4.0 us here
      t pin scl=0
byte:   set x, 9
bit:  t out sda, msb   @DATA ; SCL is low: SDA may change
      t pin scl=1      @CLK
        wait scl=1           ; the device may still hold the clock low
        sync
      t in  sda, msb         ; the middle of the high phase
      t pin scl=0
        djnz x, bit
        push
        jb  !10, next        ; no STOP wanted
      t pin sda=0            ; STOP: SDA rises while SCL is high
      t pin scl=1
        wait scl=1
        sync
      t nop
      t pin sda=1
      t nop                  ; leave the bus free for a moment (4.7 us)
      t jmp next

dead:   set y, 2             ; the device does not let the clock go
        swap y, y            ; 2 becomes 0x0200: bit 9
        mov isr, y
        push
        pin sda=1, scl=1     ; let go of the bus and wait for the next word
        jmp next
