// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 5: a fault changes the wire and nothing else.
//
// Two complete lanes stand side by side. They get the same program, the same host writes
// and the same inputs in every clock. Lane A may get any FLIP, DROP and GLITCH orders,
// lane B gets none. Then:
//
//   a) All registers inside are the same for ever: program counter, x, y, shift
//      registers, checksum, bit clock, traps, queues, warnings. So the program cannot
//      see the fault, and its timing does not change by a single clock.
//   b) Before the first fault, the wires are the same too.
//   c) A FLIP changes exactly one pin: the pin of the labelled instruction.
//   d) The next normal write to this pin makes it right again.
//
// Two rules for the tool:
//   * The labelled instructions are not IN. A fault on IN gives the program a wrong bit
//     on purpose, so there the registers must become different.
//   * Lane A gets no STRETCH. A STRETCH moves everything later. Its exact length is
//     proof 2, and that nothing moves during it is proof 6.
module same (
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

  // The registers of the fault unit: orders (10 to 15), HITS, LOG and SEED.
  wire fault_reg = !addr[6] & (((addr[5:0] >= 6'd10) & (addr[5:0] <= 6'd17)) | (addr[5:0] == 6'd19));

  // Lane A gets no STRETCH order.
  wire is_ctl = !addr[6] & ((addr[5:0] == 6'd10) | (addr[5:0] == 6'd13));
  always @* if (is_ctl & we) assume (wdata[13:12] != 2'd2);

  wire [15:0] a_rdata, b_rdata, a_drv, b_drv, a_low, b_low;
  wire        a_irq, b_irq, a_mark, b_mark;

  lane a (.clk(clk), .rst_n(rst_n), .run(run), .sel(sel), .addr(addr), .wdata(wdata),
          .we(we), .taken(taken), .rdata(a_rdata), .irq(a_irq), .mark(a_mark),
          .place_in(place_in), .place_drv(a_drv), .place_low(a_low));

  lane b (.clk(clk), .rst_n(rst_n), .run(run), .sel(sel), .addr(addr), .wdata(wdata),
          .we(we & !fault_reg), .taken(taken), .rdata(b_rdata), .irq(b_irq), .mark(b_mark),
          .place_in(place_in), .place_drv(b_drv), .place_low(b_low));

  // Both read the same program, and it has no label on an IN.
  (* hierconn *) wire [15:0] \a.instr ;
  (* hierconn *) wire [15:0] \b.instr ;
  wire [15:0] instr = \a.instr ;
  always @* assume (\a.instr == \b.instr );
  always @* assume (!((instr[15:12] == 4'd3) & (instr[10:9] != 2'd0)));

  // ---- a) the inside is the same, register by register ----
  (* hierconn *) wire [15:0] \a.period ;
  (* hierconn *) wire [15:0] \b.period ;
  (* hierconn *) wire [31:0] \a.pins ;
  (* hierconn *) wire [31:0] \b.pins ;
  (* hierconn *) wire [3:0] \a.width ;
  (* hierconn *) wire [3:0] \b.width ;
  (* hierconn *) wire [15:0] \a.trap0 ;
  (* hierconn *) wire [15:0] \b.trap0 ;
  (* hierconn *) wire [15:0] \a.trap1 ;
  (* hierconn *) wire [15:0] \b.trap1 ;
  (* hierconn *) wire [15:0] \a.wdog ;
  (* hierconn *) wire [15:0] \b.wdog ;
  (* hierconn *) wire [15:0] \a.poly ;
  (* hierconn *) wire [15:0] \b.poly ;
  (* hierconn *) wire \a.w_late ;
  (* hierconn *) wire \b.w_late ;
  (* hierconn *) wire \a.w_illegal ;
  (* hierconn *) wire \b.w_illegal ;
  (* hierconn *) wire \a.w_lost ;
  (* hierconn *) wire \b.w_lost ;
  (* hierconn *) wire \a.w_over ;
  (* hierconn *) wire \b.w_over ;
  (* hierconn *) wire \a.w_hang ;
  (* hierconn *) wire \b.w_hang ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[0] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[0] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[1] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[1] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[2] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[2] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[3] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[3] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[4] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[4] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[5] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[5] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[6] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[6] ;
  (* hierconn *) wire [15:0] \a.tx_queue.mem[7] ;
  (* hierconn *) wire [15:0] \b.tx_queue.mem[7] ;
  (* hierconn *) wire [2:0] \a.tx_queue.rp ;
  (* hierconn *) wire [2:0] \b.tx_queue.rp ;
  (* hierconn *) wire [2:0] \a.tx_queue.wp ;
  (* hierconn *) wire [2:0] \b.tx_queue.wp ;
  (* hierconn *) wire [3:0] \a.tx_queue.level ;
  (* hierconn *) wire [3:0] \b.tx_queue.level ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[0] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[0] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[1] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[1] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[2] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[2] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[3] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[3] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[4] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[4] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[5] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[5] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[6] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[6] ;
  (* hierconn *) wire [15:0] \a.rx_queue.mem[7] ;
  (* hierconn *) wire [15:0] \b.rx_queue.mem[7] ;
  (* hierconn *) wire [2:0] \a.rx_queue.rp ;
  (* hierconn *) wire [2:0] \b.rx_queue.rp ;
  (* hierconn *) wire [2:0] \a.rx_queue.wp ;
  (* hierconn *) wire [2:0] \b.rx_queue.wp ;
  (* hierconn *) wire [3:0] \a.rx_queue.level ;
  (* hierconn *) wire [3:0] \b.rx_queue.level ;
  (* hierconn *) wire [15:0] \a.bit_clock.cnt ;
  (* hierconn *) wire [15:0] \b.bit_clock.cnt ;
  (* hierconn *) wire \a.bit_clock.pend ;
  (* hierconn *) wire \b.bit_clock.pend ;
  (* hierconn *) wire \a.bit_clock.fresh ;
  (* hierconn *) wire \b.bit_clock.fresh ;
  (* hierconn *) wire [3:0] \a.traps.p1 ;
  (* hierconn *) wire [3:0] \b.traps.p1 ;
  (* hierconn *) wire [3:0] \a.traps.p2 ;
  (* hierconn *) wire [3:0] \b.traps.p2 ;
  (* hierconn *) wire [13:0] \a.traps.waited ;
  (* hierconn *) wire [13:0] \b.traps.waited ;
  (* hierconn *) wire \a.traps.pend ;
  (* hierconn *) wire \b.traps.pend ;
  (* hierconn *) wire [5:0] \a.traps.addr ;
  (* hierconn *) wire [5:0] \b.traps.addr ;
  (* hierconn *) wire [5:0] \a.core.pc ;
  (* hierconn *) wire [5:0] \b.core.pc ;
  (* hierconn *) wire [15:0] \a.core.x ;
  (* hierconn *) wire [15:0] \b.core.x ;
  (* hierconn *) wire [15:0] \a.core.y ;
  (* hierconn *) wire [15:0] \b.core.y ;
  (* hierconn *) wire [15:0] \a.core.osr ;
  (* hierconn *) wire [15:0] \b.core.osr ;
  (* hierconn *) wire [15:0] \a.core.isr ;
  (* hierconn *) wire [15:0] \b.core.isr ;
  (* hierconn *) wire [15:0] \a.core.crc ;
  (* hierconn *) wire [15:0] \b.core.crc ;
  (* hierconn *) wire \a.core.crc_on ;
  (* hierconn *) wire \b.core.crc_on ;
  (* hierconn *) wire \a.core.last_bit ;
  (* hierconn *) wire \b.core.last_bit ;
  (* hierconn *) wire \a.core.first ;
  (* hierconn *) wire \b.core.first ;
  always @* if (started) begin
    assert (\a.period == \b.period );
    assert (\a.pins == \b.pins );
    assert (\a.width == \b.width );
    assert (\a.trap0 == \b.trap0 );
    assert (\a.trap1 == \b.trap1 );
    assert (\a.wdog == \b.wdog );
    assert (\a.poly == \b.poly );
    assert (\a.w_late == \b.w_late );
    assert (\a.w_illegal == \b.w_illegal );
    assert (\a.w_lost == \b.w_lost );
    assert (\a.w_over == \b.w_over );
    assert (\a.w_hang == \b.w_hang );
    assert (\a.tx_queue.mem[0] == \b.tx_queue.mem[0] );
    assert (\a.tx_queue.mem[1] == \b.tx_queue.mem[1] );
    assert (\a.tx_queue.mem[2] == \b.tx_queue.mem[2] );
    assert (\a.tx_queue.mem[3] == \b.tx_queue.mem[3] );
    assert (\a.tx_queue.mem[4] == \b.tx_queue.mem[4] );
    assert (\a.tx_queue.mem[5] == \b.tx_queue.mem[5] );
    assert (\a.tx_queue.mem[6] == \b.tx_queue.mem[6] );
    assert (\a.tx_queue.mem[7] == \b.tx_queue.mem[7] );
    assert (\a.tx_queue.rp == \b.tx_queue.rp );
    assert (\a.tx_queue.wp == \b.tx_queue.wp );
    assert (\a.tx_queue.level == \b.tx_queue.level );
    assert (\a.rx_queue.mem[0] == \b.rx_queue.mem[0] );
    assert (\a.rx_queue.mem[1] == \b.rx_queue.mem[1] );
    assert (\a.rx_queue.mem[2] == \b.rx_queue.mem[2] );
    assert (\a.rx_queue.mem[3] == \b.rx_queue.mem[3] );
    assert (\a.rx_queue.mem[4] == \b.rx_queue.mem[4] );
    assert (\a.rx_queue.mem[5] == \b.rx_queue.mem[5] );
    assert (\a.rx_queue.mem[6] == \b.rx_queue.mem[6] );
    assert (\a.rx_queue.mem[7] == \b.rx_queue.mem[7] );
    assert (\a.rx_queue.rp == \b.rx_queue.rp );
    assert (\a.rx_queue.wp == \b.rx_queue.wp );
    assert (\a.rx_queue.level == \b.rx_queue.level );
    assert (\a.bit_clock.cnt == \b.bit_clock.cnt );
    assert (\a.bit_clock.pend == \b.bit_clock.pend );
    assert (\a.bit_clock.fresh == \b.bit_clock.fresh );
    assert (\a.traps.p1 == \b.traps.p1 );
    assert (\a.traps.p2 == \b.traps.p2 );
    assert (\a.traps.waited == \b.traps.waited );
    assert (\a.traps.pend == \b.traps.pend );
    assert (\a.traps.addr == \b.traps.addr );
    assert (\a.core.pc == \b.core.pc );
    assert (\a.core.x == \b.core.x );
    assert (\a.core.y == \b.core.y );
    assert (\a.core.osr == \b.core.osr );
    assert (\a.core.isr == \b.core.isr );
    assert (\a.core.crc == \b.core.crc );
    assert (\a.core.crc_on == \b.core.crc_on );
    assert (\a.core.last_bit == \b.core.last_bit );
    assert (\a.core.first == \b.core.first );
    // The host sees the same too, except in the fault registers.
    assert (a_irq == b_irq);
    if (!fault_reg) assert (a_rdata == b_rdata);
  end

  // ---- the pins ----
  (* hierconn *) wire [3:0] \a.pin_val ;
  (* hierconn *) wire [3:0] \b.pin_val ;
  (* hierconn *) wire [3:0] \a.pin_drv ;
  (* hierconn *) wire [3:0] \b.pin_drv ;
  (* hierconn *) wire       \a.flip ;
  (* hierconn *) wire       \a.drop ;
  (* hierconn *) wire       \a.moved ;
  (* hierconn *) wire       \a.trap_take ;
  (* hierconn *) wire [3:0] \a.glitch ;
  wire same_pins = (\a.pin_val == \b.pin_val ) & (\a.pin_drv == \b.pin_drv );

  // b) Before the first fault, the wires are the same.
  reg fault_yet;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) fault_yet <= 1'b0;
    else if (\a.flip | \a.drop | (\a.glitch != 4'd0)) fault_yet <= 1'b1;
  always @* if (started & rst_n & !fault_yet) assert (same_pins);
  always @* if (started & rst_n & !fault_yet & !a_mark & (\a.glitch == 4'd0))
    assert ((a_drv == b_drv) & (a_low == b_low));

  // What the instruction does in this clock.
  wire       runs     = \a.moved & !\a.trap_take ;
  wire       is_pin   = (instr[15:12] == 4'd1);
  wire       is_out   = (instr[15:12] == 4'd2) & !instr[0];
  wire [1:0] p        = instr[3:2];
  wire       side_too = instr[8] & (instr[7:6] == p);     // the side action uses the same pin
  wire       toggle   = is_pin & (instr[1:0] == 2'd3);

  // c) A FLIP changes exactly one pin.
  reg       flipped;
  reg [1:0] flipped_pin;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) flipped <= 1'b0;
    else begin
      flipped     <= run & runs & (is_pin | is_out) & \a.flip & !\a.drop & same_pins & !side_too;
      flipped_pin <= p;
    end
  always @* if (started & rst_n & flipped)
    assert ((\a.pin_val ^ \b.pin_val ) == (4'd1 << flipped_pin));

  // d) The next normal write makes the pin right again. (A toggle of a wrong pin stays
  //    wrong, because it means "the opposite of what is there".)
  reg       repaired;
  reg [1:0] repaired_pin;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) repaired <= 1'b0;
    else begin
      repaired     <= run & runs & (is_pin | is_out) & !toggle & !side_too & !\a.flip & !\a.drop ;
      repaired_pin <= p;
    end
  always @* if (started & rst_n & repaired)
    assert ((\a.pin_val [repaired_pin] == \b.pin_val [repaired_pin])
          & (\a.pin_drv [repaired_pin] == \b.pin_drv [repaired_pin]));

  // ---- help for the proof: the state of the two fault units ----
  (* hierconn *) wire \a.faults.slot0.armed ;
  (* hierconn *) wire \a.faults.slot1.armed ;
  (* hierconn *) wire [1:0] \a.faults.slot0.action ;
  (* hierconn *) wire [1:0] \a.faults.slot1.action ;
  (* hierconn *) wire [25:0] \a.faults.left ;
  (* hierconn *) wire \a.faults.stuck ;
  (* hierconn *) wire \a.faults.after ;
  (* hierconn *) wire [7:0] \a.faults.gl_wait ;
  (* hierconn *) wire [7:0] \a.faults.gl_left ;
  (* hierconn *) wire \b.faults.slot0.armed ;
  (* hierconn *) wire \b.faults.slot1.armed ;
  (* hierconn *) wire [1:0] \b.faults.slot0.action ;
  (* hierconn *) wire [1:0] \b.faults.slot1.action ;
  (* hierconn *) wire [25:0] \b.faults.left ;
  (* hierconn *) wire \b.faults.stuck ;
  (* hierconn *) wire \b.faults.after ;
  (* hierconn *) wire [7:0] \b.faults.gl_wait ;
  (* hierconn *) wire [7:0] \b.faults.gl_left ;
  always @* if (started) begin
    assert (!\b.faults.slot0.armed & !\b.faults.slot1.armed );
    assert ((\b.faults.left == 26'd0) & !\b.faults.stuck & !\b.faults.after );
    assert ((\b.faults.gl_wait == 8'd0) & (\b.faults.gl_left == 8'd0));
    assert ((\a.faults.slot0.action != 2'd2) & (\a.faults.slot1.action != 2'd2));
    assert ((\a.faults.left == 26'd0) & !\a.faults.stuck & !\a.faults.after );
  end
endmodule
