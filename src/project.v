/*
 * Copyright (c) 2026 Sami Maitah
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// Murphy: a small programmable engine for pin protocols (UART, SPI, I2C and more).
// Its special job: make mistakes on purpose, at the exact bit that you choose.
//
// Fixed pins:
//   ui[0] host CS (low = active)   ui[1] host SCK   ui[2] host MOSI   uo[0] host MISO
//   uo[1] MARK: goes high when a fault is made, a trigger for an oscilloscope
//   uo[2] IRQ:  the host should read a queue or a warning
// Free pins for programs: uio[0] to uio[7], inputs ui[3] to ui[7], outputs uo[3] to uo[7].
module tt_um_sami1337_murphy (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  localparam LANES   = 4;       // 1, 2, 3 or 4. Fewer lanes make a smaller chip.
  localparam VERSION = 4'd1;

  // Reset starts at once, but ends in step with the clock.
  reg [1:0] rst_sync;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) rst_sync <= 2'b00;
    else        rst_sync <= {rst_sync[0], 1'b1};
  end
  wire rst_ok = rst_sync[1];

  // ---- pins ----
  wire [16*LANES-1:0] lane_drv, lane_low;
  wire [15:0]         place_in;
  wire [4:0]          uo_top;
  reg  [7:0]          loop;
  pads #(.LANES(LANES)) io (
      .clk(clk), .rst_n(rst_ok),
      .lane_drv(lane_drv), .lane_low(lane_low), .loop(loop),
      .ui_in(ui_in), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
      .uo_top(uo_top), .place_in(place_in)
  );

  // ---- host ----
  wire [9:0]  addr;
  wire [15:0] wdata;
  wire        we, taken, miso;
  reg  [15:0] rdata;
  reg         full;
  // The answer for the host passes one more register. It can come from every register of
  // every lane, so this is a long way through the chip, and the register cuts it in two.
  // The host does not notice: SCK leaves at least 4 clocks between address and answer.
  reg  [15:0] rdata_reg;
  reg         full_reg;
  always @(posedge clk or negedge rst_ok) begin
    if (!rst_ok) begin
      rdata_reg <= 16'd0;
      full_reg  <= 1'b0;
    end else begin
      rdata_reg <= rdata;
      full_reg  <= full;
    end
  end
  host_port host (
      .clk(clk), .rst_n(rst_ok),
      .cs_n(place_in[8]), .sck(place_in[9]), .mosi(place_in[10]), .miso(miso),
      .addr(addr), .wdata(wdata), .we(we), .taken(taken), .rdata(rdata_reg), .full(full_reg)
  );

  // Address: [9] 1 = global registers. Otherwise [8:7] lane, [6] program, [5:0] number.
  // Global registers: 0 ID, 1 RUN (one bit for each lane), 2 LOOP (one bit for each uio pin).
  reg [LANES-1:0] run;
  always @(posedge clk or negedge rst_ok) begin
    if (!rst_ok) begin
      run  <= {LANES{1'b0}};
      loop <= 8'h00;
    end else if (we & addr[9]) begin
      if (addr[5:0] == 6'd1) run  <= wdata[LANES-1:0];
      if (addr[5:0] == 6'd2) loop <= wdata[7:0];
    end
  end

  // ---- lanes ----
  wire [16*LANES-1:0] lane_rdata;
  wire [LANES-1:0]    lane_irq, lane_mark, lane_full;
  genvar g;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : lanes
      lane one (
          .clk(clk), .rst_n(rst_ok), .run(run[g]),
          .sel(~addr[9] & (addr[8:7] == g[1:0])), .addr(addr[6:0]), .wdata(wdata),
          .we(we), .taken(taken), .rdata(lane_rdata[16*g +: 16]), .full(lane_full[g]),
          .irq(lane_irq[g]), .mark(lane_mark[g]),
          .place_in(place_in),
          .place_drv(lane_drv[16*g +: 16]), .place_low(lane_low[16*g +: 16])
      );
    end
  endgenerate

  integer k;
  always @* begin
    rdata = 16'd0;
    full  = 1'b0;
    if (addr[9]) begin
      case (addr[5:0])
        6'd0:    rdata = {8'h4D, LANES[3:0], VERSION};   // 0x4D is the letter M
        6'd1:    rdata = {{(16 - LANES){1'b0}}, run};
        6'd2:    rdata = {8'd0, loop};
        default: rdata = 16'd0;
      endcase
    end else begin
      for (k = 0; k < LANES; k = k + 1)
        if (addr[8:7] == k[1:0]) begin
          rdata = lane_rdata[16*k +: 16];
          full  = lane_full[k];
        end
    end
  end

  // ---- MARK and IRQ ----
  // A fault lasts one clock (20 ns at 50 MHz). MARK stays high for 16 clocks,
  // so even a slow logic analyser sees it.
  reg [3:0] mark_left;
  reg       mark;
  reg       irq;
  always @(posedge clk or negedge rst_ok) begin
    if (!rst_ok) begin
      mark_left <= 4'd0;
      mark      <= 1'b0;
      irq       <= 1'b0;
    end else begin
      irq <= |lane_irq;
      if (|lane_mark) begin
        mark      <= 1'b1;
        mark_left <= 4'd15;
      end else if (mark_left != 4'd0) begin
        mark_left <= mark_left - 4'd1;
      end else begin
        mark <= 1'b0;
      end
    end
  end

  assign uo_out = {uo_top, irq, mark, miso};

  // List all unused inputs to prevent warnings
  wire _unused = &{ena, 1'b0};

endmodule
