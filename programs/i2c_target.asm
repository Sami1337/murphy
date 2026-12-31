; I2C target (slave): the chip plays a device, for example a sensor.
; Your controller talks to it, and you see how it reacts to the faults.
;
; Host: put the bytes that a read should return in the queue. If the queue is
;   empty during a read, the chip holds the clock low until a byte comes.
; Host: read one word for each byte that arrived:
;   bit 8 = 0: address byte (address x 2, plus 1 for a read)
;   bit 8 = 1: data byte
; 1 tick = the setup time of SDA: 15 clocks = 300 ns at 50 MHz.
; (The I2C standard asks for at least 250 ns at 100 kHz and 100 ns at 400 kHz.)

.program i2c_target
.def  PERIOD 15
.def  ADDR   0x50
.period PERIOD
.width  8
.pin  sda p0 uio7 od
.pin  scl p1 uio6 od

.site DATA 1                 ; every bit that we send in a read
.site ACK  2                 ; every ACK that we give. Event 0 is the address byte
.site CLK  3                 ; every time we let the clock go. Stretch it here

.trap fall sda if scl=1 goto start      ; START
.trap rise sda if scl=1 goto idle       ; STOP

idle:   pin sda=1, scl=1     ; let go of both lines
rest:   jmp rest             ; sleep. A START will wake us up

start:  pin sda=1, scl=1
        mov isr, zero
        set x, 8
addr:   wait scl=0
        wait scl=1
        in  sda, msb
        djnz x, addr
        wait scl=0
        set y, ADDR*2        ; bit 0 = 0: the controller wants to write
        jmp isr==y, mine
        set y, ADDR*2+1      ; bit 0 = 1: the controller wants to read
        jmp isr!=y, rest     ; not our address: stay silent
mine:   push drop            ; tell the host

        pin scl=0            ; hold the clock while SDA changes
        sync
      t pin sda=0      @ACK
      t pin scl=1      @CLK
        wait scl=1
        wait scl=0
        jb  0, load          ; y bit 0 = 1: go to the read part

; The controller writes. Receive one byte.
        sync
      t pin sda=1            ; let go of SDA, the controller talks now
        set x, 1
        mov isr, x           ; this 1 moves up to bit 8: "this is data"
        set x, 8
wbit:   wait scl=1
        in  sda, msb
        wait scl=0
        djnz x, wbit
        jmp mine             ; report the byte and give an ACK

; The controller reads. Send one byte.
load:   pin scl=0            ; no byte yet? Then the clock has to wait
        pull
        set x, 8
rbit:   pin scl=0
        sync
      t out sda, msb   @DATA
      t pin scl=1      @CLK
        wait scl=1
        wait scl=0
        djnz x, rbit
        sync
      t pin sda=1            ; let go: now the controller answers
        wait scl=1
        in  sda, msb
        wait scl=0
        jmp !bit, load       ; ACK: it wants one more byte
        jmp rest             ; NACK: it has enough
