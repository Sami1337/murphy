/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// fifo: a queue of 8 words. First in, first out.
// It lets the host and the engine work at different speeds.
module fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        flush,   // 1 = throw all words away
    input  wire        push,    // 1 = add din at the end (ignored when full)
    input  wire [15:0] din,
    input  wire        pop,     // 1 = remove the first word (ignored when empty)
    output wire [15:0] dout,    // the first word, or 0 when the queue is empty
    output wire        empty,
    output wire        full,
    output reg  [3:0]  level    // how many words wait in the queue, 0 to 8
);

  reg [15:0] mem [0:7];
  reg [2:0]  rp;                // where the next word is read
  reg [2:0]  wp;                // where the next word is written
  integer i;

  assign empty = (level == 4'd0);
  assign full  = level[3];      // level 8 is binary 1000
  assign dout  = empty ? 16'h0000 : mem[rp];

  wire do_push = push & ~full;
  wire do_pop  = pop & ~empty;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (i = 0; i < 8; i = i + 1) mem[i] <= 16'h0000;
      rp    <= 3'd0;
      wp    <= 3'd0;
      level <= 4'd0;
    end else if (flush) begin
      rp    <= 3'd0;
      wp    <= 3'd0;
      level <= 4'd0;
    end else begin
      if (do_push) begin
        mem[wp] <= din;
        wp      <= wp + 3'd1;
      end
      if (do_pop) rp <= rp + 3'd1;
      // A push and a pop in the same clock cancel out.
      level <= level + {3'd0, do_push} - {3'd0, do_pop};
    end
  end

endmodule
