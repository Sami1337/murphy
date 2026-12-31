`default_nettype none
`timescale 1ns / 1ps

// The test bench: the chip, and around it the wires of a small board.
// cocotb (Python) drives the registers below and looks at the wires.
module tb ();

  // Save the waves of the chip pins. Add -DDUMP_ALL to see every wire inside.
  initial begin
    $dumpfile("tb.fst");
`ifdef DUMP_ALL
    $dumpvars(0, tb);
`else
    $dumpvars(1, tb);
`endif
    #1;
  end

  reg clk;
  reg rst_n;
  reg ena;

  // The host port.
  reg  host_cs_n;
  reg  host_sck;
  reg  host_mosi;
  wire host_miso;

  // What the outside world puts on ui[7:3] and uio[7:0].
  reg [4:0] ext_ui;
  reg [7:0] ext_drv;    // 1 = the outside drives this uio pin
  reg [7:0] ext_val;
  reg       ext_soft;   // 1 = the outside pulls through resistors, so the chip is stronger

  wire [7:0] ui_in = {ext_ui, host_mosi, host_sck, host_cs_n};
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // The uio wires with their pull-up resistors. If the chip and the outside drive
  // one wire with different values, it becomes x and the tests see it.
  wire [7:0] pad;
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : wires
      assign pad[i] = uio_oe[i] ? uio_out[i] : 1'bz;
      assign pad[i] = (ext_drv[i] & ~ext_soft) ? ext_val[i] : 1'bz;
      assign (pull1, pull0) pad[i] = (ext_drv[i] & ext_soft) ? ext_val[i] : 1'bz;
      pullup (weak1) (pad[i]);
    end
  endgenerate

  assign host_miso = uo_out[0];
  wire mark = uo_out[1];
  wire irq  = uo_out[2];

`ifndef GL_TEST
  // A look inside each lane, for the comparison with the Python model (test_lockstep.py).
  // "in" is what the lane sees in this clock, "state" is what it knows.
  localparam LANES = `LANES;      // the Makefile takes this number from src/project.v
  wire [32*LANES-1:0]  peek_in;
  wire [256*LANES-1:0] peek_state;
  generate
    for (i = 0; i < LANES; i = i + 1) begin : peek
      assign peek_in[32*i +: 32] = {
          user_project.lanes[i].one.run, user_project.lanes[i].one.sel,
          user_project.we, user_project.taken, user_project.addr[6:0], 5'd0, user_project.place_in};
      assign peek_state[256*i +: 256] = {
          21'd0,
          user_project.lanes[i].one.place_low,
          user_project.lanes[i].one.place_drv,
          user_project.lanes[i].one.seed,
          user_project.lanes[i].one.log,
          user_project.lanes[i].one.hits,
          user_project.lanes[i].one.period,
          user_project.lanes[i].one.time_left,
          user_project.lanes[i].one.rx_level, user_project.lanes[i].one.tx_level,
          user_project.lanes[i].one.w_hang, user_project.lanes[i].one.w_over,
          user_project.lanes[i].one.w_lost, user_project.lanes[i].one.w_illegal,
          user_project.lanes[i].one.w_late,
          user_project.lanes[i].one.mark, user_project.lanes[i].one.trap_pend,
          user_project.lanes[i].one.tick_pend, user_project.lanes[i].one.core.last_bit,
          user_project.lanes[i].one.glitch,
          user_project.lanes[i].one.pin_drv, user_project.lanes[i].one.pin_val,
          user_project.lanes[i].one.peek[79:0],
          // While a lane is stopped, pc follows the host address and means nothing.
          user_project.lanes[i].one.pc & {6{user_project.lanes[i].one.run}}};
    end
  endgenerate
`endif

  tt_um_sami1337_murphy user_project (
      .ui_in  (ui_in),    // Dedicated inputs
      .uo_out (uo_out),   // Dedicated outputs
      .uio_in (pad),      // IOs: Input path
      .uio_out(uio_out),  // IOs: Output path
      .uio_oe (uio_oe),   // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

endmodule
