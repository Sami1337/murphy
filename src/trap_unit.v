/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// trap_unit: makes the program jump when something happens, no matter which
// instruction is running at that moment. There are two pin traps and a watchdog.
//
// Example, I2C START: "SDA falls while SCL is high, jump to label start".
//
// A pin trap setting is 16 bits:
//   [15]    1 = the trap is on
//   [14]    the edge to look for: 1 = rising, 0 = falling
//   [13:12] the pin that must have this edge (P0 to P3)
//   [11]    1 = also check a second pin
//   [10]    the level that the second pin must have
//   [9:8]   the second pin
//   [5:0]   the program address to jump to
//
// The watchdog looks at WAIT instructions. If one of them waits for too long, the
// other device is probably dead, and the program must not hang with it:
//   [15:10] the program address to jump to
//   [9:0]   the limit in units of 16 ticks, 0 = watchdog off
module trap_unit (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire [3:0]  pin_now,   // the pins P3 to P0 in this clock
    input  wire [15:0] trap0,
    input  wire [15:0] trap1,
    input  wire [15:0] wdog,
    input  wire        waiting,   // a WAIT instruction waits for its pin
    input  wire        tick,
    input  wire        take,      // the engine has jumped
    output reg         pend,      // 1 = please jump
    output reg  [5:0]  addr,      // where to jump
    output wire        hang       // 1 for one clock when the watchdog gives up
);

  // The same pins one clock ago and two clocks ago.
  reg [3:0] p1;
  reg [3:0] p2;

  // The edge is looked for between p2 and p1. The second pin must have its level
  // in p1 and also now. This one extra clock protects us when two pins change at
  // almost the same time and the synchronisers see one of them a clock early.
  function hit;
    input [15:8] cfg;
    input [3:0]  now, one, two;
    begin
      hit = cfg[15]
          & (two[cfg[13:12]] != cfg[14])
          & (one[cfg[13:12]] == cfg[14])
          & (~cfg[11] | ((one[cfg[9:8]] == cfg[10]) & (now[cfg[9:8]] == cfg[10])));
    end
  endfunction

  wire hit0 = hit(trap0[15:8], pin_now, p1, p2);
  wire hit1 = hit(trap1[15:8], pin_now, p1, p2);

  // The watchdog counts ticks, but only while one WAIT is waiting.
  reg [13:0] waited;
  assign hang = run & waiting & (wdog[9:0] != 10'd0) & (waited[13:4] == wdog[9:0]);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)              waited <= 14'd0;
    else if (!run | hang)    waited <= 14'd0;
    else if (!waiting)       waited <= 14'd0;
    else if (tick)           waited <= waited + 14'd1;
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      p1   <= 4'hF;
      p2   <= 4'hF;
      pend <= 1'b0;
      addr <= 6'd0;
    end else begin
      p1 <= pin_now;
      p2 <= p1;
      if (!run) begin
        pend <= 1'b0;
      end else if (hit0 | hit1 | hang) begin
        pend <= 1'b1;
        addr <= hit0 ? trap0[5:0] : hit1 ? trap1[5:0] : wdog[15:10];
      end else if (take) begin
        pend <= 1'b0;
      end
    end
  end

  wire _unused = &{trap0[7:6], trap1[7:6], 1'b0};

endmodule
