/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// fault_slot: one order for one kind of mistake.
// In words, an order says: "count the instructions with label SITE. At the events
// that MODE and WHEN choose, do ACTION".
//
// The three words of an order:
//   CTL   [15]    1 = armed. Writing CTL also sets the count back to 0.
//         [13:12] action: 0 flip, 1 drop, 2 stretch, 3 glitch
//         [11:10] mode:   0 once, 1 every, 2 random, 3 from
//         [9:8]   site:   the label to count, 1 to 3
//   WHEN  once:   hit event number WHEN (the first event is number 0)
//         every:  hit event number WHEN, then again after each WHEN+1 events
//         random: hit each event with a chance of WHEN / 65536
//         from:   hit event number WHEN and all events after it
//   LEN   how long, used by stretch and glitch (see fault_unit)
module fault_slot (
    input  wire        clk,
    input  wire        rst_n,
    // settings, written by the host
    input  wire        we_ctl,
    input  wire        we_when,
    input  wire        we_len,
    input  wire [15:0] wdata,
    output wire [15:0] ctl,
    output reg  [15:0] when_n,
    output reg  [15:0] len,
    // the running program
    input  wire        ev,        // 1 = a labelled instruction starts now
    input  wire [1:0]  ev_site,   // its label
    input  wire [15:0] rnd,       // a random number
    output wire        hit,       // 1 = this event must go wrong (use it with ev)
    output wire        use_rnd,   // 1 = this slot looks at the random number now
    output reg  [15:0] count      // events seen since the slot was armed
);

  localparam ONCE = 2'd0, EVERY = 2'd1, RANDOM = 2'd2;

  reg       armed;
  reg [1:0] action;
  reg [1:0] mode;
  reg [1:0] site;

  assign ctl = {armed, 1'b0, action, mode, site, 8'h00};

  wire mine    = armed & (site != 2'd0) & (site == ev_site);
  wire reached = (count == when_n);

  assign hit     = mine & ((mode == RANDOM) ? (rnd < when_n) : reached);
  assign use_rnd = mine & (mode == RANDOM);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      armed  <= 1'b0;
      action <= 2'd0;
      mode   <= 2'd0;
      site   <= 2'd0;
      when_n <= 16'd0;
      len    <= 16'd0;
      count  <= 16'd0;
    end else begin
      if (we_when) when_n <= wdata;
      if (we_len)  len    <= wdata;
      if (we_ctl) begin
        armed  <= wdata[15];
        action <= wdata[13:12];
        mode   <= wdata[11:10];
        site   <= wdata[9:8];
        count  <= 16'd0;
      end else if (ev & mine) begin
        case (mode)
          ONCE: begin
            if (reached) armed <= 1'b0;         // the job is done
            else         count <= count + 16'd1;
          end
          EVERY:   count <= reached ? 16'd0 : count + 16'd1;
          RANDOM:  count <= count + 16'd1;
          default: if (!reached) count <= count + 16'd1;   // from: stay at WHEN
        endcase
      end
    end
  end

endmodule
