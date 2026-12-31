// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 3: the pins never do something that nobody ordered.
//
//   a) Value and enable of a pin never change in the same clock.
//   b) If all lanes use a pin as open drain, the chip never drives it high.
//   c) If one lane pulls a pin low, the pin is low, whatever the other lanes want.
module pins (
    input wire        clk,
    input wire        rst_n,
    input wire [63:0] lane_drv,
    input wire [63:0] lane_low,
    input wire [7:0]  loop,
    input wire [7:0]  ui_in,
    input wire [7:0]  uio_in
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);
  always @* if (started) assume (rst_n);

  // lane.v never asks for "low" without "drive".
  always @* assume ((lane_low & ~lane_drv) == 64'd0);

  wire [7:0] uio_out, uio_oe;
  pads #(.LANES(4)) io (
      .clk(clk), .rst_n(rst_n), .lane_drv(lane_drv), .lane_low(lane_low), .loop(loop),
      .ui_in(ui_in), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .uo_top(), .place_in()
  );

  // One pin that the tool may choose. What is true for any pin is true for all.
  (* anyconst *) reg [2:0] p;
  wire drv = lane_drv[p] | lane_drv[16 + p] | lane_drv[32 + p] | lane_drv[48 + p];
  wire low = lane_low[p] | lane_low[16 + p] | lane_low[32 + p] | lane_low[48 + p];

  // a)
  always @(posedge clk) if (started)
    assert ((uio_oe[p] == $past(uio_oe[p])) | (uio_out[p] == $past(uio_out[p])));

  // b)
  (* anyconst *) reg open_drain;
  always @* if (open_drain) assume (drv == low);
  always @* if (started & open_drain) assert (!(uio_oe[p] & uio_out[p]));

  // c) after two clocks, because the value may go first and the enable second
  always @(posedge clk) if (started)
    if ($past(low) & $past(started) & $past(low, 2) & $past(started, 2))
      assert (uio_oe[p] & !uio_out[p]);
endmodule
