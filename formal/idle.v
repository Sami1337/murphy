// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 1: without an order, the fault unit cannot touch anything.
//
// The tool may choose every input in every clock: any program, any host write, any
// moment. There is only one rule: the host never arms a slot (bit 15 of CTL stays 0).
// Then hold, flip, drop, glitch and mark must be 0 for ever.
module idle (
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
    input wire        moved,
    input wire        clear_hits
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);             // begin with a reset

  always @* if (we[0] | we[3]) assume (!wdata[15]);    // the only rule

  wire hold, flip, drop, mark;
  wire [3:0] glitch;
  fault_unit u (
      .clk(clk), .rst_n(rst_n), .run(run), .we(we), .we_seed(we_seed), .wdata(wdata),
      .settings(), .rnd(), .ready(ready), .site(site), .has_pin(has_pin),
      .main_pin(main_pin), .moved(moved), .hold(hold), .flip(flip), .drop(drop),
      .glitch(glitch), .mark(mark), .hits(), .log(), .clear_hits(clear_hits)
  );

  // The statement.
  always @* if (rst_n) assert ({hold, flip, drop, glitch, mark} == 8'd0);

  // Help for the proof: the registers inside that must stay 0 for this to be true.
  (* hierconn *) wire        \u.slot0.armed ;
  (* hierconn *) wire        \u.slot1.armed ;
  (* hierconn *) wire [25:0] \u.left ;
  (* hierconn *) wire        \u.stuck ;
  (* hierconn *) wire        \u.after ;
  (* hierconn *) wire [7:0]  \u.gl_left ;
  always @* if (started) begin
    assert (!\u.slot0.armed );
    assert (!\u.slot1.armed );
    assert (\u.left == 26'd0);
    assert (!\u.stuck );
    assert (!\u.after );
    assert (\u.gl_left == 8'd0);
  end
endmodule
