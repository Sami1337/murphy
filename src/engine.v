/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// engine: reads one instruction and does it. One instruction takes one clock,
// unless it has to wait for a tick, a pin or a queue.
//
// Instruction word:
//   [15:12] the operation
//   [11]    T flag: wait for the next tick first
//   [10:9]  fault label (only SYS, PIN, OUT, IN and WAIT have one)
//   the rest depends on the operation, see docs/ISA.md
module engine (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,        // 0 = stay at the start, let go of all pins
    input  wire [5:0]  start,      // the value of pc while the lane is stopped

    // program
    output reg  [5:0]  pc,
    input  wire [15:0] instr,
    input  wire [3:0]  width,      // bits per word for OUT msb and IN lsb, 0 means 16
    input  wire [15:0] poly,       // the CRC polynomial

    // pins P3 to P0
    input  wire [3:0]  pin_now,
    output reg  [3:0]  pin_val,    // the value we want on the pin
    output reg  [3:0]  pin_drv,    // 1 = we drive the pin, 0 = we let it go

    // queues to and from the host
    input  wire [15:0] tx_data,
    input  wire        tx_empty,
    output wire        tx_pop,
    output wire [15:0] rx_data,
    input  wire        rx_full,
    output wire        rx_push,

    // bit clock
    input  wire        tick_pend,
    input  wire        tick_fresh,
    input  wire [15:0] time_left,  // clocks until the next tick
    input  wire [15:0] period,
    output wire        tick_use,
    output wire        tick_sync,
    output wire        tick_half,
    output wire        set_period, // MOV period: use alu as the new period
    output wire [15:0] alu,

    // traps
    input  wire        trap_pend,
    input  wire [5:0]  trap_addr,
    output wire        trap_take,
    output wire        waiting,

    // faults
    output wire        ready,
    output wire [1:0]  site,
    output wire        has_pin,
    output wire [1:0]  main_pin,
    output wire        moved,
    input  wire        hold,
    input  wire        flip,
    input  wire        drop,

    // warnings, 1 when they happen
    output wire        late,       // the program missed a tick
    output wire        illegal,    // this word is not an instruction
    output wire        lost,       // PUSH drop found a full queue

    // the inside, for the host to look at
    output wire [79:0] peek
);

  localparam OP_SYS  = 4'd0, OP_PIN  = 4'd1, OP_OUT  = 4'd2, OP_IN   = 4'd3,
             OP_WAIT = 4'd4, OP_JMP  = 4'd5, OP_JB   = 4'd6, OP_SET  = 4'd7,
             OP_MOV  = 4'd8, OP_PULL = 4'd9, OP_PUSH = 4'd10;

  // SYS number 0 is NOP: do nothing.
  localparam SYS_SYNC = 3'd1, SYS_HALF = 3'd2, SYS_CRC_ON = 3'd3, SYS_CRC_OFF = 3'd4;

  // Registers that the program can use.
  reg [15:0] x;
  reg [15:0] y;
  reg [15:0] osr;       // output shift register
  reg [15:0] isr;       // input shift register
  reg [15:0] crc;       // running checksum
  reg        crc_on;    // 1 = OUT and IN feed their bit into the checksum
  reg        last_bit;  // the last bit that OUT sent or IN read
  reg        first;     // 1 in the first clock of every instruction

  assign peek = {crc, isr, osr, y, x};

  // ---- 1. Take the instruction word apart ----
  wire [3:0] op       = instr[15:12];
  wire       t_flag   = instr[11];
  wire       has_side = instr[8];
  wire [1:0] side_pin = instr[7:6];
  wire [1:0] side_act = instr[5:4];
  wire [1:0] main_act = instr[1:0];
  wire       msb      = instr[1];
  wire       no_pin   = instr[0];     // OUT only: shift, but touch no pin

  assign main_pin = instr[3:2];
  assign site     = (op <= OP_WAIT) ? instr[10:9] : 2'd0;
  assign has_pin  = (op == OP_PIN) | (op == OP_IN) | (op == OP_WAIT) | ((op == OP_OUT) & ~no_pin);

  // ---- 2. May it run now? ----
  wire bad = (op > OP_PUSH) | ((op == OP_SYS) & (instr[2:0] > SYS_CRC_OFF));

  wire wait_tick  = t_flag & ~tick_pend;
  wire wait_level = (op == OP_WAIT) & (pin_now[main_pin] != instr[0]);
  wire wait_tx    = (op == OP_PULL) & tx_empty;
  wire wait_rx    = (op == OP_PUSH) & rx_full & ~instr[0];

  assign ready     = run & ~trap_pend & ~bad & ~wait_tick & ~wait_level & ~wait_tx & ~wait_rx;
  assign trap_take = run & trap_pend & ~hold;
  wire   exec      = ready & ~hold;
  assign moved     = exec | trap_take;
  assign waiting   = run & ~trap_pend & ~wait_tick & wait_level;

  assign illegal = run & ~trap_pend & bad;
  assign late    = run & ~trap_pend & first & t_flag & tick_pend & ~tick_fresh;

  assign tick_use  = exec & t_flag;
  assign tick_sync = exec & (op == OP_SYS) & (instr[2:0] == SYS_SYNC);
  assign tick_half = exec & (op == OP_SYS) & (instr[2:0] == SYS_HALF);

  assign tx_pop  = exec & (op == OP_PULL);
  assign rx_push = exec & (op == OP_PUSH) & ~rx_full;
  assign lost    = exec & (op == OP_PUSH) & rx_full;
  assign rx_data = isr;

  // ---- 3. Jumps ----
  reg cond;
  always @* begin
    case (instr[10:7])
      4'd0:    cond = 1'b1;
      4'd1:    cond = last_bit;
      4'd2:    cond = (x != 16'd1);     // DJNZ x: the value after x-1 is not 0
      4'd3:    cond = (y != 16'd1);
      4'd4:    cond = (x == 16'd0);
      4'd5:    cond = (y == 16'd0);
      4'd6:    cond = (isr == y);
      4'd7:    cond = (x == y);
      4'd8:    cond = tx_empty;
      4'd9:    cond = rx_full;
      4'd10:   cond = tick_pend;
      4'd11:   cond = (crc == 16'd0);
      default: cond = pin_now[instr[8:7]];
    endcase
  end

  wire jump = ((op == OP_JMP) & (cond ^ instr[6]))
            | ((op == OP_JB) & (y[instr[10:7]] == instr[6]));

  // ---- 4. Pins ----
  // Actions: 0 = low, 1 = high, 2 = let go, 3 = toggle. A pin that is let go
  // keeps the value 1, like a wire with a pull-up resistor.
  function [1:0] act;           // returns {drive, value}
    input [1:0] what;
    input       old;
    begin
      case (what)
        2'd0:    act = 2'b10;
        2'd1:    act = 2'b11;
        2'd2:    act = 2'b01;
        default: act = {1'b1, ~old};
      endcase
    end
  endfunction

  wire       out_bit  = msb ? osr[width - 4'd1] : osr[0];
  wire       in_bit   = pin_now[main_pin] ^ flip;
  wire [1:0] main_pin_act = act(main_act, pin_val[main_pin]);
  wire [1:0] side_pin_act = act(side_act, pin_val[side_pin]);

  // ---- 5. The calculator for MOV: alu = a OP b ----
  reg [15:0] a;
  reg [15:0] b;
  reg [15:0] result;
  always @* begin
    case (instr[5:3])
      3'd0:    a = x;
      3'd1:    a = y;
      3'd2:    a = osr;
      3'd3:    a = isr;
      3'd4:    a = {10'd0, pc};
      3'd5:    a = {12'd0, pin_val};
      3'd6:    a = period;
      default: a = crc;
    endcase
    case (instr[2:0])
      3'd0:    b = x;
      3'd1:    b = y;
      3'd2:    b = osr;
      3'd3:    b = isr;
      3'd4:    b = 16'd0;
      3'd5:    b = {12'd0, pin_now};
      3'd6:    b = time_left;
      default: b = crc;
    endcase
  end

  // One adder does both + and -. In binary, a - b is the same as a + (not b) + 1.
  wire        minus = (instr[8:6] == 3'd3);
  wire [15:0] sum   = a + (b ^ {16{minus}}) + {15'd0, minus};

  always @* begin
    case (instr[8:6])
      3'd0:    result = b;
      3'd1:    result = ~b;
      3'd2:    result = sum;
      3'd3:    result = sum;
      3'd4:    result = a & b;
      3'd5:    result = a | b;
      3'd6:    result = a ^ b;
      default: result = {b[7:0], b[15:8]};
    endcase
  end
  assign alu        = result;
  assign set_period = exec & (op == OP_MOV) & (instr[5:3] == 3'd6);

  // ---- 6. The checksum: one bit goes in, everything shifts right ----
  wire        crc_bit = (op == OP_OUT) ? out_bit : in_bit;
  wire [15:0] crc_new = {1'b0, crc[15:1]} ^ ((crc[0] ^ crc_bit) ? poly : 16'd0);

  // ---- 7. Do it ----
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pc       <= 6'd0;
      x        <= 16'd0;
      y        <= 16'd0;
      osr      <= 16'd0;
      isr      <= 16'd0;
      crc      <= 16'd0;
      crc_on   <= 1'b0;
      last_bit <= 1'b0;
      first    <= 1'b1;
      pin_val  <= 4'hF;
      pin_drv  <= 4'h0;
    end else if (!run) begin
      pc       <= start;
      x        <= 16'd0;
      y        <= 16'd0;
      osr      <= 16'd0;
      isr      <= 16'd0;
      crc      <= 16'd0;
      crc_on   <= 1'b0;
      last_bit <= 1'b0;
      first    <= 1'b1;
      pin_val  <= 4'hF;
      pin_drv  <= 4'h0;
    end else begin
      first <= moved;
      if (trap_take) begin
        pc <= trap_addr;
      end else if (exec) begin
        pc <= jump ? instr[5:0] : pc + 6'd1;

        case (op)
          OP_SYS: begin
            if (instr[2:0] == SYS_CRC_ON)  crc_on <= 1'b1;
            if (instr[2:0] == SYS_CRC_OFF) crc_on <= 1'b0;
          end
          OP_PIN: begin
            if (!drop) begin
              // A flipped action always drives the opposite value.
              pin_val[main_pin] <= main_pin_act[0] ^ flip;
              pin_drv[main_pin] <= main_pin_act[1] | flip;
            end
          end
          OP_OUT: begin
            osr      <= msb ? {osr[14:0], 1'b0} : {1'b0, osr[15:1]};
            last_bit <= out_bit;
            // The checksum gets the right bit, also when the pin gets a wrong one.
            if (crc_on) crc <= crc_new;
            if (!drop & !no_pin) begin
              pin_val[main_pin] <= out_bit ^ flip;
              pin_drv[main_pin] <= 1'b1;
            end
          end
          OP_IN: begin
            if (!drop) begin
              last_bit <= in_bit;
              if (crc_on) crc <= crc_new;
              if (msb) isr <= {isr[14:0], in_bit};
              else     isr <= {1'b0, isr[15:1]} | ({15'd0, in_bit} << (width - 4'd1));
            end
          end
          OP_JMP: begin
            if (instr[10:7] == 4'd2) x <= x - 16'd1;
            if (instr[10:7] == 4'd3) y <= y - 16'd1;
          end
          OP_SET: begin
            if (instr[8]) y <= {8'd0, instr[7:0]};
            else          x <= {8'd0, instr[7:0]};
          end
          OP_MOV: begin
            case (instr[5:3])
              3'd0:    x       <= result;
              3'd1:    y       <= result;
              3'd2:    osr     <= result;
              3'd3:    isr     <= result;
              3'd4:    pc      <= result[5:0];
              3'd5:    pin_val <= result[3:0] | ~pin_drv;   // a free pin keeps the value 1
              3'd6:    ;                                    // period lives in the lane
              default: crc     <= result;
            endcase
          end
          OP_PULL: osr <= tx_data;
          OP_PUSH: isr <= 16'd0;
          default: ;
        endcase

        // The side action of PIN, OUT and IN. Faults never touch it.
        if (has_side & ((op == OP_PIN) | (op == OP_OUT) | (op == OP_IN))) begin
          pin_val[side_pin] <= side_pin_act[0];
          pin_drv[side_pin] <= side_pin_act[1];
        end
      end
    end
  end

endmodule
