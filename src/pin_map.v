/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// pin_map: connects the four pins of a program (P0 to P3) to real chip pins.
// The program says "P0". The host decides which chip pin P0 is.
//
// Each program pin has 8 setting bits:
//   [3:0] place:  0 to 7  = uio[0] to uio[7]
//                 8 to 15 = input ui[0] to ui[7], output uo[0] to uo[7]
//   [4]   open drain: 1 = only pull low or let go, never drive high (I2C style)
//   [5]   invert:     1 = swap 0 and 1 between the program and the wire
module pin_map (
    input  wire [31:0] cfg,         // P3, P2, P1, P0
    // program side
    input  wire [3:0]  pin_val,
    input  wire [3:0]  pin_drv,
    output reg  [3:0]  pin_now,
    // chip side, one bit for each of the 16 places
    input  wire [15:0] place_in,
    output reg  [15:0] place_drv,   // 1 = this lane drives the place
    output reg  [15:0] place_low    // 1 = this lane drives it low
);

  integer i;
  reg [3:0] place;
  reg       open_drain;
  reg       invert;
  reg       drive;
  reg       level;

  always @* begin
    place_drv = 16'd0;
    place_low = 16'd0;
    pin_now   = 4'd0;
    for (i = 0; i < 4; i = i + 1) begin
      place      = cfg[8*i +: 4];
      open_drain = cfg[8*i + 4];
      invert     = cfg[8*i + 5];

      pin_now[i] = place_in[place] ^ invert;

      // Open drain: a 0 pulls the wire low, a 1 lets it go.
      drive = open_drain ? ~pin_val[i] : pin_drv[i];
      level = open_drain ? 1'b0 : (pin_val[i] ^ invert);
      if (drive) begin
        place_drv[place] = 1'b1;
        if (!level) place_low[place] = 1'b1;
      end
    end
  end

  wire _unused = &{cfg[31:30], cfg[23:22], cfg[15:14], cfg[7:6], 1'b0};

endmodule
