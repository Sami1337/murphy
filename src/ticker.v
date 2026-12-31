/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// ticker: the bit clock of one lane.
// It counts chip clocks and gives one tick every "period" clocks.
// An instruction with the T flag waits for the next tick, so the time between
// two pin changes does not depend on how many instructions run in between.
module ticker (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire        hold,       // 1 = time stands still (a STRETCH fault)
    input  wire [15:0] period,     // clocks per tick
    input  wire        sync,       // restart, next tick after a full period
    input  wire        sync_half,  // restart, next tick after half a period
    input  wire        use_tick,   // the program has just used the tick
    output wire        tick,       // 1 for one clock on every tick
    output reg         pend,       // 1 = a tick came and nobody used it yet
    output reg         fresh,      // 1 = that tick came only one clock ago
    output reg  [15:0] cnt         // clocks until the next tick
);

  assign tick = run & ~hold & (cnt <= 16'd1);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt   <= 16'd0;
      pend  <= 1'b0;
      fresh <= 1'b0;
    end else if (!run) begin
      cnt   <= period;
      pend  <= 1'b0;
      fresh <= 1'b0;
    end else if (!hold) begin
      if (sync | sync_half) begin
        cnt   <= sync_half ? {1'b0, period[15:1]} : period;
        pend  <= 1'b0;
        fresh <= 1'b0;
      end else begin
        cnt   <= tick ? period : cnt - 16'd1;
        pend  <= tick | (pend & ~use_tick);
        fresh <= tick;
      end
    end
  end

endmodule
