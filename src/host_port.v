/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// host_port: the door for the host (for example the RP2350 of the demo board).
// It is a small SPI target. SPI mode 0, most significant bit first.
//
// One transfer, while CS is low:
//   word 1:  [15] 1 = write, 0 = read    [9:0] address
//   word 2 and later: the data, 16 bits each. The address goes up by one after
//   each word. Only the queue register (number 0 of a lane) stays, so many words
//   can go into one queue in one transfer.
//
// The three inputs are already synchronised to clk. The host clock must be at
// most clk / 10.
module host_port (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cs_n,
    input  wire        sck,
    input  wire        mosi,
    output wire        miso,

    output reg  [9:0]  addr,
    output reg  [15:0] wdata,
    output reg         we,      // 1 for one clock: write wdata to addr
    output reg         taken,   // 1 for one clock: the host has read the queue word at addr
    input  wire [15:0] rdata,   // the word at addr
    input  wire        full     // 1 = the queue of this lane is not empty
);

  reg        sck_old;
  reg [3:0]  n;                 // which bit of the word comes next
  reg [14:0] sh;                // the bits that came in so far
  reg [15:0] out;               // the bits that go out
  reg        have_addr;
  reg        is_write;
  reg        real_word;         // the word in "out" came from a queue that was not empty

  wire rise = sck & ~sck_old;
  wire fall = ~sck & sck_old;
  wire last = (n == 4'd15);

  // Global bit 0, program bit 0, number 0: the queue register of a lane.
  wire       is_queue  = (addr[9] == 1'b0) & (addr[6:0] == 7'd0);
  wire [5:0] next_addr = is_queue ? 6'd0 : addr[5:0] + 6'd1;

  assign miso = out[15];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sck_old   <= 1'b0;
      n         <= 4'd0;
      sh        <= 15'd0;
      out       <= 16'd0;
      have_addr <= 1'b0;
      is_write  <= 1'b0;
      real_word <= 1'b0;
      addr      <= 10'd0;
      wdata     <= 16'd0;
      we        <= 1'b0;
      taken     <= 1'b0;
    end else begin
      sck_old <= sck;
      we      <= 1'b0;
      taken   <= 1'b0;
      if (we) addr[5:0] <= next_addr;

      if (cs_n) begin
        n         <= 4'd0;
        have_addr <= 1'b0;
        out       <= 16'd0;
      end else if (rise) begin
        n  <= n + 4'd1;
        sh <= {sh[13:0], mosi};
        // The host takes the first bit of a word: now the word counts as read.
        // Before this moment it was only shown, so nothing is lost if CS goes up.
        // If the queue was empty when we had to show something, the host gets a 0. A word
        // that comes a moment later must stay in the queue, because the host did not see it.
        if (have_addr & ~is_write & (n == 4'd0)) taken <= real_word;
        if (last) begin
          if (!have_addr) begin
            have_addr <= 1'b1;
            is_write  <= sh[14];
            addr      <= {sh[8:0], mosi};
          end else if (is_write) begin
            wdata <= {sh, mosi};
            we    <= 1'b1;
          end else begin
            addr[5:0] <= next_addr;
          end
        end
      end else if (fall) begin
        if (have_addr & ~is_write & (n == 4'd0)) begin
          out       <= rdata;
          real_word <= full;
        end else begin
          out <= {out[14:0], 1'b0};
        end
      end
    end
  end

endmodule
