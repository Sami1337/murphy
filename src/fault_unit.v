/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// fault_unit: the part that makes mistakes on purpose.
//
// It stands between "the instruction is ready" and "the instruction runs".
// The engine shows it the label of the current instruction. Two slots look at the
// label. If a slot says "hit", this unit changes what happens:
//   FLIP     the pin gets the opposite value
//   DROP     the instruction runs, but the pin does not change
//   STRETCH  the whole lane freezes for LEN clocks, then the instruction runs
//   GLITCH   the instruction runs, and its pin gets a short false pulse:
//            wait LEN[15:8] clocks, then invert the pin for LEN[7:0] clocks
//
// With no armed slot, all outputs stay 0 and the program runs as if this unit
// did not exist.
//
// For STRETCH, LEN is a small floating point number, so it can be very long:
//   clocks = LEN[13:0] x 1, 16, 256 or 4096   (chosen by LEN[15:14] = 0, 1, 2, 3)
//   LEN[13:0] = 0 means "freeze until the host writes a CTL register".
module fault_unit (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    // host side
    input  wire [5:0]  we,        // write strobes: CTL, WHEN, LEN of slot 0, then slot 1
    input  wire        we_seed,
    input  wire [15:0] wdata,
    output wire [95:0] settings,  // the six words, for reading back
    output reg  [15:0] rnd,       // the random number, also for reading back
    // engine side
    input  wire        ready,     // the current instruction could run now
    input  wire [1:0]  site,      // its label, 0 = no label
    input  wire        has_pin,   // it works on a pin
    input  wire [1:0]  main_pin,  // this pin
    input  wire        moved,     // the program goes to another instruction
    output wire        hold,      // 1 = freeze the lane
    output wire        flip,
    output wire        drop,
    output wire [3:0]  glitch,    // 1 = invert this pin now
    // report
    output reg         mark,      // 1 for one clock when a fault is made
    output reg  [15:0] hits,      // how many events were hit
    output reg  [15:0] log,       // the event number of the last hit
    input  wire        clear_hits
);

  localparam FLIP = 2'd0, DROP = 2'd1, STRETCH = 2'd2, GLITCH = 2'd3;

  wire [15:0] ctl0, when0, len0, count0;
  wire [15:0] ctl1, when1, len1, count1;
  wire        hit0, hit1, use0, use1;

  reg [25:0] left;    // clocks left in this freeze, this one included
  reg        stuck;   // freeze without an end
  reg        after;   // the event of this instruction was already counted
  reg        kept_flip;
  reg        kept_drop;
  reg        kept_glitch;
  reg        kept_from0;  // the kept glitch belongs to slot 0

  // left = 1 is the clock in which the instruction runs again.
  wire busy = stuck | (left[25:1] != 25'd0);

  // An event is the first clock in which a labelled instruction could run.
  wire ev = ready & (site != 2'd0) & ~after & ~busy;

  // ---- random numbers ----
  // Three shifts and XORs visit all values from 1 to 65535 before they repeat. A new
  // number is made only when a random slot used the old one. So the same seed always
  // gives the same mistakes, no matter how fast the bus is.
  wire [15:0] r1 = rnd ^ {rnd[8:0], 7'd0};
  wire [15:0] r2 = r1 ^ {9'd0, r1[15:9]};
  wire [15:0] r3 = r2 ^ {r2[7:0], 8'd0};
  wire [15:0] rnd_mirror;       // slot 1 sees the bits in the opposite order
  genvar g;
  generate
    for (g = 0; g < 16; g = g + 1) begin : mirror
      assign rnd_mirror[g] = rnd[15 - g];
    end
  endgenerate

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)                   rnd <= 16'd1;
    else if (we_seed)             rnd <= (wdata == 16'd0) ? 16'd1 : wdata;   // 0 would stay 0
    else if (ev & (use0 | use1))  rnd <= r3;
  end

  // ---- the two orders ----
  fault_slot slot0 (
      .clk(clk), .rst_n(rst_n),
      .we_ctl(we[0]), .we_when(we[1]), .we_len(we[2]), .wdata(wdata),
      .ctl(ctl0), .when_n(when0), .len(len0),
      .ev(ev), .ev_site(site), .rnd(rnd), .hit(hit0), .use_rnd(use0), .count(count0)
  );

  fault_slot slot1 (
      .clk(clk), .rst_n(rst_n),
      .we_ctl(we[3]), .we_when(we[4]), .we_len(we[5]), .wdata(wdata),
      .ctl(ctl1), .when_n(when1), .len(len1),
      .ev(ev), .ev_site(site), .rnd(rnd_mirror), .hit(hit1), .use_rnd(use1), .count(count1)
  );

  assign settings = {len1, when1, ctl1, len0, when0, ctl0};

  wire [1:0] act0 = ctl0[13:12];
  wire [1:0] act1 = ctl1[13:12];

  wire new_flip    = ev & ((hit0 & (act0 == FLIP)) | (hit1 & (act1 == FLIP)));
  wire new_drop    = ev & ((hit0 & (act0 == DROP)) | (hit1 & (act1 == DROP)));
  wire stretch0    = ev & hit0 & (act0 == STRETCH);
  wire stretch1    = ev & hit1 & (act1 == STRETCH);
  wire glitch0     = ev & hit0 & (act0 == GLITCH);
  wire glitch1     = ev & hit1 & (act1 == GLITCH);
  wire new_stretch = stretch0 | stretch1;
  wire new_glitch  = glitch0 | glitch1;

  // ---- STRETCH ----
  // Both lengths are ready before the decision comes, because the decision comes late: it
  // needs the instruction first. If both slots stretch the same event, slot 0 decides.
  wire [25:0] clocks0 = {12'd0, len0[13:0]} << {len0[15:14], 2'b00};
  wire [25:0] clocks1 = {12'd0, len1[13:0]} << {len1[15:14], 2'b00};
  wire        endless = stretch0 ? (len0[13:0] == 14'd0) : (len1[13:0] == 14'd0);

  assign hold = busy | new_stretch;

  // After a freeze the instruction runs with the other faults of its own event.
  assign flip = after ? kept_flip : new_flip;
  assign drop = after ? kept_drop : new_drop;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      left        <= 26'd0;
      stuck       <= 1'b0;
      after       <= 1'b0;
      kept_flip   <= 1'b0;
      kept_drop   <= 1'b0;
      kept_glitch <= 1'b0;
      kept_from0  <= 1'b0;
    end else if (!run) begin
      left        <= 26'd0;
      stuck       <= 1'b0;
      after       <= 1'b0;
      kept_flip   <= 1'b0;
      kept_drop   <= 1'b0;
      kept_glitch <= 1'b0;
      kept_from0  <= 1'b0;
    end else begin
      if (new_stretch) begin
        stuck       <= endless & ~(we[0] | we[3]);
        left        <= stretch0 ? clocks0 : clocks1;
        after       <= 1'b1;
        kept_flip   <= new_flip;
        kept_drop   <= new_drop;
        kept_glitch <= new_glitch;
        kept_from0  <= glitch0;
      end else begin
        if (left != 26'd0) left <= left - 26'd1;
        if (we[0] | we[3]) stuck <= 1'b0;
        if (moved) after <= 1'b0;
      end
    end
  end

  // ---- GLITCH ----
  wire go_glitch = ready & ~hold & has_pin & (after ? kept_glitch : new_glitch);
  // If both slots glitch the same event, slot 0 decides the shape.
  wire [15:0] glen = (after ? kept_from0 : glitch0) ? len0 : len1;

  reg [7:0] gl_wait;
  reg [7:0] gl_left;
  reg [1:0] gl_pin;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      gl_wait <= 8'd0;
      gl_left <= 8'd0;
      gl_pin  <= 2'd0;
    end else if (!run) begin
      gl_wait <= 8'd0;
      gl_left <= 8'd0;
    end else if (go_glitch) begin
      gl_wait <= glen[15:8];
      gl_left <= glen[7:0];
      gl_pin  <= main_pin;
    end else if (gl_wait != 8'd0) begin
      gl_wait <= gl_wait - 8'd1;
    end else if (gl_left != 8'd0) begin
      gl_left <= gl_left - 8'd1;
    end
  end
  assign glitch = {3'd0, (gl_wait == 8'd0) & (gl_left != 8'd0)} << gl_pin;

  // ---- report ----
  // One flip-flop here, and MARK reaches its chip pin in the same clock as the
  // wrong bit reaches its own pin.
  wire any_hit = ev & (hit0 | hit1);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) mark <= 1'b0;
    else        mark <= any_hit;
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      hits <= 16'd0;
      log  <= 16'd0;
    end else if (clear_hits) begin
      hits <= 16'd0;
      log  <= 16'd0;
    end else if (any_hit) begin
      if (hits != 16'hFFFF) hits <= hits + 16'd1;
      log <= hit0 ? count0 : count1;
    end
  end

endmodule
