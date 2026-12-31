/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// lane: one complete protocol machine. It holds the settings that the host
// writes, and connects the engine to its memory, queues, bit clock, traps,
// fault unit and pins.
//
// Register numbers (the host sees 16 bits in each):
//    0 QUEUE    write: a word for the program, read: a word from the program
//    1 STATUS   queue levels and warnings, write 1 to clear
//    2 PERIOD   clocks per tick
//    3 PINS_A   settings of P0 (low byte) and P1 (high byte)
//    4 PINS_B   settings of P2 and P3
//    5 WIDTH    bits per word, 0 means 16
//    6 TRAP0    7 TRAP1     jump on a pin event
//    8 WDOG     jump when a WAIT takes too long
//    9 POLY     the CRC polynomial
//   10 F0_CTL   11 F0_WHEN   12 F0_LEN   first fault order
//   13 F1_CTL   14 F1_WHEN   15 F1_LEN   second fault order
//   16 HITS     how many faults were made, a write sets HITS and LOG to 0
//   17 LOG      the event number of the last fault
//   18 PC       where the program is now
//   19 SEED     start value for random faults
//   20 X   21 Y   22 OSR   23 ISR   24 CRC   a look inside the engine, read only
module lane (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,

    // host side
    input  wire        sel,       // 1 = the host address is in this lane
    input  wire [6:0]  addr,      // [6] 1 = program memory, 0 = registers
    input  wire [15:0] wdata,
    input  wire        we,
    input  wire        taken,
    output reg  [15:0] rdata,
    output wire        full,      // the queue to the host is not empty
    output wire        irq,       // the host should look at this lane
    output wire        mark,      // a fault is made now

    // pin side
    input  wire [15:0] place_in,
    output wire [15:0] place_drv,
    output wire [15:0] place_low
);

  wire       reg_we = sel & we & ~addr[6];
  wire [5:0] num    = addr[5:0];

  // ---- settings ----
  reg [15:0] period;
  reg [31:0] pins;
  reg [3:0]  width;
  reg [15:0] trap0;
  reg [15:0] trap1;
  reg [15:0] wdog;
  reg [15:0] poly;
  wire        set_period;       // the program changes its own speed
  wire [15:0] alu;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      period <= 16'd0;
      pins   <= 32'd0;
      width  <= 4'd8;
      trap0  <= 16'd0;
      trap1  <= 16'd0;
      wdog   <= 16'd0;
      poly   <= 16'd0;
    end else begin
      if (set_period) period <= alu;
      if (reg_we) case (num)
        6'd2:    period      <= wdata;
        6'd3:    pins[15:0]  <= wdata;
        6'd4:    pins[31:16] <= wdata;
        6'd5:    width       <= wdata[3:0];
        6'd6:    trap0       <= wdata;
        6'd7:    trap1       <= wdata;
        6'd8:    wdog        <= wdata;
        6'd9:    poly        <= wdata;
        default: ;
      endcase
    end
  end

  wire we_status = reg_we & (num == 6'd1);
  wire we_hits   = reg_we & (num == 6'd16);
  wire we_seed   = reg_we & (num == 6'd19);
  wire [5:0] we_fault = {reg_we & (num == 6'd15), reg_we & (num == 6'd14), reg_we & (num == 6'd13),
                         reg_we & (num == 6'd12), reg_we & (num == 6'd11), reg_we & (num == 6'd10)};

  // ---- program memory ----
  // While the program is stopped, the host may read the memory. Then pc follows the host
  // address. In all other cases pc waits at 0. (A write to RUN is not a memory address, so
  // every program starts at 0.) This is better than a multiplexer in front of the memory:
  // the way from pc to the instruction is the longest one in the chip.
  wire [5:0]  pc;
  wire [5:0]  start = (sel & addr[6]) ? addr[5:0] : 6'd0;
  wire [15:0] instr;
  prog_mem prog (
      .clk(clk), .rst_n(rst_n),
      .we(sel & we & addr[6]), .waddr(addr[5:0]), .wdata(wdata),
      .raddr(pc), .rdata(instr)
  );

  // ---- queues ----
  wire [15:0] tx_data, rx_in, rx_data;
  wire        tx_empty, tx_full, tx_pop, rx_empty, rx_full, rx_push;
  wire [3:0]  tx_level, rx_level;
  wire        host_push = reg_we & (num == 6'd0);
  wire        host_pop  = sel & taken & (addr == 7'd0);

  fifo tx_queue (
      .clk(clk), .rst_n(rst_n), .flush(we_status & wdata[4]),
      .push(host_push), .din(wdata), .pop(tx_pop), .dout(tx_data),
      .empty(tx_empty), .full(tx_full), .level(tx_level)
  );
  fifo rx_queue (
      .clk(clk), .rst_n(rst_n), .flush(we_status & wdata[0]),
      .push(rx_push), .din(rx_in), .pop(host_pop), .dout(rx_data),
      .empty(rx_empty), .full(rx_full), .level(rx_level)
  );

  // ---- pins ----
  wire [3:0] pin_now, pin_val, pin_drv, glitch;
  pin_map map (
      .cfg(pins), .pin_val(pin_val ^ glitch), .pin_drv(pin_drv), .pin_now(pin_now),
      .place_in(place_in), .place_drv(place_drv), .place_low(place_low)
  );

  // ---- bit clock ----
  wire hold, tick, tick_pend, tick_fresh, tick_use, tick_sync, tick_half;
  wire [15:0] time_left;
  ticker bit_clock (
      .clk(clk), .rst_n(rst_n), .run(run), .hold(hold), .period(period),
      .sync(tick_sync), .sync_half(tick_half), .use_tick(tick_use),
      .tick(tick), .pend(tick_pend), .fresh(tick_fresh), .cnt(time_left)
  );

  // ---- traps and watchdog ----
  wire       trap_pend, trap_take, waiting, hang;
  wire [5:0] trap_addr;
  trap_unit traps (
      .clk(clk), .rst_n(rst_n), .run(run), .pin_now(pin_now),
      .trap0(trap0), .trap1(trap1), .wdog(wdog), .waiting(waiting), .tick(tick),
      .take(trap_take), .pend(trap_pend), .addr(trap_addr), .hang(hang)
  );

  // ---- faults ----
  wire        ready, moved, flip, drop, has_pin;
  wire [1:0]  site, main_pin;
  wire [95:0] fault_settings;
  wire [15:0] hits, log, seed;
  fault_unit faults (
      .clk(clk), .rst_n(rst_n), .run(run),
      .we(we_fault), .we_seed(we_seed), .wdata(wdata), .settings(fault_settings), .rnd(seed),
      .ready(ready), .site(site), .has_pin(has_pin), .main_pin(main_pin), .moved(moved),
      .hold(hold), .flip(flip), .drop(drop), .glitch(glitch),
      .mark(mark), .hits(hits), .log(log), .clear_hits(we_hits)
  );

  // ---- the engine ----
  wire late, illegal, lost;
  wire [79:0] peek;
  engine core (
      .clk(clk), .rst_n(rst_n), .run(run), .start(start),
      .pc(pc), .instr(instr), .width(width), .poly(poly),
      .pin_now(pin_now), .pin_val(pin_val), .pin_drv(pin_drv),
      .tx_data(tx_data), .tx_empty(tx_empty), .tx_pop(tx_pop),
      .rx_data(rx_in), .rx_full(rx_full), .rx_push(rx_push),
      .tick_pend(tick_pend), .tick_fresh(tick_fresh), .time_left(time_left), .period(period),
      .tick_use(tick_use), .tick_sync(tick_sync), .tick_half(tick_half),
      .set_period(set_period), .alu(alu),
      .trap_pend(trap_pend), .trap_addr(trap_addr), .trap_take(trap_take), .waiting(waiting),
      .ready(ready), .site(site), .has_pin(has_pin), .main_pin(main_pin), .moved(moved),
      .hold(hold), .flip(flip), .drop(drop),
      .late(late), .illegal(illegal), .lost(lost), .peek(peek)
  );

  // ---- warnings: they stay 1 until the host writes a 1 to clear them ----
  reg w_late, w_illegal, w_lost, w_over, w_hang;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      w_late    <= 1'b0;
      w_illegal <= 1'b0;
      w_lost    <= 1'b0;
      w_over    <= 1'b0;
      w_hang    <= 1'b0;
    end else begin
      w_late    <= late                  | (w_late    & ~(we_status & wdata[9]));
      w_illegal <= illegal               | (w_illegal & ~(we_status & wdata[10]));
      w_lost    <= lost                  | (w_lost    & ~(we_status & wdata[11]));
      w_over    <= (host_push & tx_full) | (w_over    & ~(we_status & wdata[12]));
      w_hang    <= hang                  | (w_hang    & ~(we_status & wdata[13]));
    end
  end

  assign irq = ~rx_empty | w_late | w_illegal | w_lost | w_over | w_hang;

  // ---- what the host reads ----
  assign full = ~rx_empty;
  always @* begin
    if (addr[6]) rdata = instr;
    else begin
      case (num)
        6'd0:    rdata = rx_data;
        6'd1:    rdata = {hold, 1'b0, w_hang, w_over, w_lost, w_illegal, w_late, run, tx_level, rx_level};
        6'd2:    rdata = period;
        6'd3:    rdata = pins[15:0];
        6'd4:    rdata = pins[31:16];
        6'd5:    rdata = {12'd0, width};
        6'd6:    rdata = trap0;
        6'd7:    rdata = trap1;
        6'd8:    rdata = wdog;
        6'd9:    rdata = poly;
        6'd10:   rdata = fault_settings[15:0];
        6'd11:   rdata = fault_settings[31:16];
        6'd12:   rdata = fault_settings[47:32];
        6'd13:   rdata = fault_settings[63:48];
        6'd14:   rdata = fault_settings[79:64];
        6'd15:   rdata = fault_settings[95:80];
        6'd16:   rdata = hits;
        6'd17:   rdata = log;
        6'd18:   rdata = {10'd0, pc};
        6'd19:   rdata = seed;
        6'd20:   rdata = peek[15:0];
        6'd21:   rdata = peek[31:16];
        6'd22:   rdata = peek[47:32];
        6'd23:   rdata = peek[63:48];
        6'd24:   rdata = peek[79:64];
        default: rdata = 16'd0;
      endcase
    end
  end

endmodule
