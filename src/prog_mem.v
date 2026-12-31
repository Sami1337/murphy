/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// prog_mem: the program of one lane. 64 words of 16 bits, built from flip-flops.
// The host writes the words. The engine reads one word in every clock.
module prog_mem (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        we,      // 1 = store wdata at waddr on this clock edge
    input  wire [5:0]  waddr,
    input  wire [15:0] wdata,
    input  wire [5:0]  raddr,
    output wire [15:0] rdata    // the word at raddr, visible in the same clock
);

  reg [15:0] mem [0:63];
  integer i;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // 0x0000 is the instruction NOP, so an empty memory does nothing.
      for (i = 0; i < 64; i = i + 1) mem[i] <= 16'h0000;
    end else if (we) begin
      mem[waddr] <= wdata;
    end
  end

  assign rdata = mem[raddr];

endmodule
