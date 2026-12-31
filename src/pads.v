/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// pads: joins the pin wishes of all lanes and connects them to the chip pins.
//
// If two lanes drive the same pin, 0 wins. This is how wires with open drain
// outputs (I2C) behave, and it means two lanes can never fight inside the chip.
// All outputs come straight from flip-flops, so they change cleanly.
module pads #(
    parameter LANES = 1
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire [16*LANES-1:0]  lane_drv,
    input  wire [16*LANES-1:0]  lane_low,
    input  wire [7:0]           loop,        // 1 = this uio wire stays inside the chip

    input  wire [7:0]  ui_in,
    input  wire [7:0]  uio_in,
    output reg  [7:0]  uio_out,
    output reg  [7:0]  uio_oe,
    output reg  [4:0]  uo_top,     // uo[7] to uo[3]
    output wire [15:0] place_in    // the 16 input places, synchronised to clk
);

  reg [15:0] any_drv;
  reg [15:0] any_low;
  integer k;

  always @* begin
    any_drv = 16'd0;
    any_low = 16'd0;
    for (k = 0; k < LANES; k = k + 1) begin
      any_drv = any_drv | lane_drv[16*k +: 16];
      any_low = any_low | lane_low[16*k +: 16];
    end
  end

  // A pin has two wires: the value (uio_out) and the enable (uio_oe). In a real chip
  // they never change in exactly the same moment. Two rules avoid short false pulses:
  //   1. When we let a pin go, only the enable changes. The value stays as it was.
  //      So an open drain pin always has the value 0 and can never push the wire high.
  //   2. When we start to drive a pin and its value is still the wrong one, the value
  //      changes first and the enable follows one clock later.
  integer b;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      uio_out <= 8'h00;
      uio_oe  <= 8'h00;
      uo_top  <= 5'h1F;
    end else begin
      for (b = 0; b < 8; b = b + 1) begin
        if (any_drv[b]) uio_out[b] <= ~any_low[b];
        uio_oe[b] <= any_drv[b] & (uio_oe[b] | (uio_out[b] == ~any_low[b]));
      end
      uo_top <= ~any_low[15:11];
    end
  end

  // Loopback: lanes can talk to each other without any part on the board. The wire
  // then has its own pull-up inside: when nobody drives it, it reads as 1.
  wire [7:0] own_wire = uio_out | ~uio_oe;
  wire [7:0] uio_now = (loop & own_wire) | (~loop & uio_in);

  // The outside world does not know our clock. Two flip-flops in a row give a
  // signal time to settle before the engine looks at it.
  reg [15:0] meta;
  reg [15:0] safe;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      meta <= 16'hFFFF;
      safe <= 16'hFFFF;
    end else begin
      meta <= {ui_in, uio_now};
      safe <= meta;
    end
  end
  assign place_in = safe;

  wire _unused = &{any_drv[15:8], any_low[10:8], 1'b0};

endmodule
