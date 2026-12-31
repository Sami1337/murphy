// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 2: a STRETCH lasts exactly as long as the order says.
//
//   clocks = LEN[13:0] x 1, 16, 256 or 4096
//
// A freeze with LEN[13:0] = 0 has no end, but one write to a CTL register always ends
// it. Everything else is free: any program, any orders in both slots, any host writes.
module stretch (
    input wire        clk,
    input wire        rst_n,
    input wire        run,
    input wire [5:0]  we,
    input wire        we_seed,
    input wire [15:0] wdata,
    input wire        ready,
    input wire [1:0]  site,
    input wire        has_pin,
    input wire [1:0]  main_pin,
    input wire        clear_hits
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);

  wire hold;
  wire [95:0] settings;
  fault_unit u (
      .clk(clk), .rst_n(rst_n), .run(run), .we(we), .we_seed(we_seed), .wdata(wdata),
      .settings(settings), .rnd(), .ready(ready), .site(site), .has_pin(has_pin),
      .main_pin(main_pin), .moved(ready & ~hold), .hold(hold), .flip(), .drop(),
      .glitch(), .mark(), .hits(), .log(), .clear_hits(clear_hits)
  );

  // Which slot started this freeze? Slot 0 wins when both do.
  (* hierconn *) wire \u.stretch0 ;
  wire [15:0] len = \u.stretch0 ? settings[47:32] : settings[95:80];

  // The length that the order asks for, written down in the first clock.
  reg [25:0] number;
  always @* case (len[15:14])
    2'd0: number = {12'd0, len[13:0]};
    2'd1: number = len[13:0] * 26'd16;
    2'd2: number = len[13:0] * 26'd256;
    2'd3: number = len[13:0] * 26'd4096;
  endcase

  reg [25:0] seen;      // clocks of this freeze so far
  reg [25:0] want;      // the ordered length
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)      begin seen <= 26'd0; want <= 26'd0; end
    else if (!run)   seen <= 26'd0;
    else if (hold) begin
      if (seen != 26'h3FFFFFF) seen <= seen + 26'd1;
      if (seen == 26'd0) want <= number;
    end else         seen <= 26'd0;
  end

  // The statement: when the freeze is over, it was exactly as long as ordered.
  always @* if (rst_n & run & !hold & (seen != 26'd0) & (want != 26'd0)) assert (seen == want);
  // A freeze is never shorter ...
  always @* if (rst_n & run & (seen != 26'd0) & (want != 26'd0) & (seen < want)) assert (hold);
  // ... and a freeze without an end stops in the clock after a CTL write.
  reg ctl_write;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) ctl_write <= 1'b0; else ctl_write <= we[0] | we[3];
  always @* if (rst_n & run & (seen != 26'd0) & (want == 26'd0) & ctl_write) assert (!hold);

  // Help for the proof: how the counter inside belongs to our own counter.
  (* hierconn *) wire [25:0] \u.left ;
  (* hierconn *) wire        \u.stuck ;
  (* hierconn *) wire        \u.after ;
  always @* if (started & rst_n) begin
    if (seen == 26'd0) assert ((\u.left == 26'd0) & !\u.stuck );
    if (seen != 26'd0) assert (\u.after );
    if (seen != 26'd0 & want != 26'd0) assert (!\u.stuck & (seen + \u.left == want + 26'd1) & (seen <= want));
    if (seen != 26'd0 & want == 26'd0) assert (\u.left == 26'd0);
  end
endmodule
