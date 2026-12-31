// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 6: during a STRETCH nothing moves, and a stopped lane lets go.
//
//   a) While the fault unit holds the lane, the program counter, all registers, the pins
//      and the bit clock keep their values. So after the STRETCH the program goes on
//      exactly where it was, only later.
//   b) One clock after the host stops a lane, it drives no pin any more.
module frozen (
    input wire        clk,
    input wire        rst_n,
    input wire        run,
    input wire        sel,
    input wire [6:0]  addr,
    input wire [15:0] wdata,
    input wire        we,
    input wire        taken,
    input wire [15:0] place_in
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);
  always @* if (started) assume (rst_n);

  wire [15:0] drv, low;
  lane a (.clk(clk), .rst_n(rst_n), .run(run), .sel(sel), .addr(addr), .wdata(wdata),
          .we(we), .taken(taken), .rdata(), .irq(), .mark(),
          .place_in(place_in), .place_drv(drv), .place_low(low));

  (* hierconn *) wire        \a.hold ;
  (* hierconn *) wire [5:0]  \a.core.pc ;
  (* hierconn *) wire [15:0] \a.core.x ;
  (* hierconn *) wire [15:0] \a.core.y ;
  (* hierconn *) wire [15:0] \a.core.osr ;
  (* hierconn *) wire [15:0] \a.core.isr ;
  (* hierconn *) wire [15:0] \a.core.crc ;
  (* hierconn *) wire        \a.core.crc_on ;
  (* hierconn *) wire        \a.core.last_bit ;
  (* hierconn *) wire [3:0]  \a.core.pin_val ;
  (* hierconn *) wire [3:0]  \a.core.pin_drv ;
  (* hierconn *) wire [15:0] \a.bit_clock.cnt ;
  (* hierconn *) wire        \a.bit_clock.pend ;
  (* hierconn *) wire        \a.bit_clock.fresh ;
  wire [113:0] all = {\a.core.pc , \a.core.x , \a.core.y , \a.core.osr , \a.core.isr ,
                      \a.core.crc , \a.core.crc_on , \a.core.last_bit , \a.core.pin_val ,
                      \a.core.pin_drv , \a.bit_clock.cnt , \a.bit_clock.pend , \a.bit_clock.fresh };

  // a)
  always @(posedge clk) if (started)
    if ($past(started) & $past(run) & $past(\a.hold )) assert (all == $past(all));

  // b)
  (* hierconn *) wire [7:0]  \a.faults.gl_left ;
  always @(posedge clk) if (started)
    if ($past(started) & !$past(run) & !run) assert ((drv == 16'd0) & (low == 16'd0));
endmodule
