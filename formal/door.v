// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 7: the host gets exactly the words that leave the queue.
//
// The host port, the register behind it and one queue. The tool plays the host and the
// program: it may push words at any moment, choose any address, stop a transfer in the
// middle, and move SCK as it likes (each level of SCK lasts at least 4 clocks, because the
// host may use clk / 10 at most).
//
//   When a word leaves the queue, it is the word that was put on MISO for the host.
//   So no word leaves without being seen, and the host never gets a wrong one.
//
// This statement was false in an earlier version of the chip: a word that arrived just
// after the chip had shown "empty" was thrown away. A directed test found it.
module door (
    input wire        clk,
    input wire        rst_n,
    input wire        cs_n,
    input wire        sck,
    input wire        mosi,
    input wire        push,
    input wire [15:0] din
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);
  always @* if (started) assume (rst_n);

  // SCK keeps each level for at least 4 clocks.
  reg       old_sck = 1'b0;
  reg [1:0] same    = 2'd0;           // clocks since the last change, 3 = long enough
  always @(posedge clk) begin
    old_sck <= sck;
    if (sck != old_sck) same <= 2'd0;
    else if (same != 2'd3) same <= same + 2'd1;
  end
  always @* if (!started) assume (!sck);
  always @* if (sck != old_sck) assume (same == 2'd3);

  wire [9:0]  addr;
  wire        taken, empty;
  wire [15:0] word;
  reg  [15:0] rdata_reg;
  reg         full_reg;
  wire        here = (addr[9] == 1'b0) & (addr[8:0] == 9'd0);    // the queue of lane 0
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin rdata_reg <= 16'd0; full_reg <= 1'b0; end
    else begin
      rdata_reg <= here ? word : 16'hDEAD;                       // any other register
      full_reg  <= !empty;
    end

  host_port port (.clk(clk), .rst_n(rst_n), .cs_n(cs_n), .sck(sck), .mosi(mosi), .miso(),
                  .addr(addr), .wdata(), .we(), .taken(taken), .rdata(rdata_reg), .full(full_reg));
  wire pop = taken & here;
  fifo queue (.clk(clk), .rst_n(rst_n), .flush(1'b0), .push(push), .din(din), .pop(pop),
              .dout(word), .empty(empty), .full(), .level());

  // Write down what the port loads into its output register, and if it is a real word.
  (* hierconn *) wire        \port.fall ;
  (* hierconn *) wire        \port.rise ;
  (* hierconn *) wire        \port.have_addr ;
  (* hierconn *) wire        \port.is_write ;
  (* hierconn *) wire        \port.real_word ;
  (* hierconn *) wire [3:0]  \port.n ;
  (* hierconn *) wire [15:0] \port.out ;
  (* hierconn *) wire        \port.sck_old ;
  (* hierconn *) wire        \port.we ;
  wire asks = \port.have_addr & !\port.is_write & (\port.n == 4'd0);
  wire load = asks & \port.fall & !cs_n;
  reg [15:0] shown;
  reg        shown_real;
  reg        valid;                                              // something was shown
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin shown <= 16'd0; shown_real <= 1'b0; valid <= 1'b0; end
    else if (cs_n) valid <= 1'b0;
    else if (load) begin shown <= rdata_reg; shown_real <= full_reg; valid <= 1'b1; end
    else if (\port.rise ) valid <= 1'b0;                         // the first bit is taken

  // The statement.
  always @* if (started & rst_n & pop) begin
    assert (!empty);                                             // there was a word
    assert (shown_real);                                         // it was shown as a word
    assert (word == shown);                                      // and it was this one
  end

  // Help for the proof: what is true between "shown" and "taken".
  reg [2:0] since;                                               // clocks since the address or n changed
  always @(posedge clk or negedge rst_n)
    if (!rst_n) since <= 3'd0;
    else if (cs_n | \port.rise ) since <= 3'd0;
    else if (since != 3'd7) since <= since + 3'd1;
  (* hierconn *) wire [2:0] \queue.rp ;
  (* hierconn *) wire [2:0] \queue.wp ;
  (* hierconn *) wire [3:0] \queue.level ;
  wire [2:0] between = \queue.wp - \queue.rp ;
  always @* if (started & rst_n) begin
    assert (\queue.level <= 4'd8);                                // see queue.v
    assert (between == \queue.level [2:0]);
    assert (old_sck == \port.sck_old );
    if (\port.we ) assert (\port.is_write );                      // only a write moves the address
    if (asks) assert (valid == !\port.sck_old );                  // shown when SCK went down
    if (valid) assert (asks & (\port.out == shown) & (\port.real_word == shown_real));
    if (valid & here & shown_real) assert (!empty & (word == shown) & !taken);
    if (taken) assert ((\port.n == 4'd1) & \port.have_addr & !\port.is_write & !valid & \port.real_word );
    if (taken & here) assert (!empty & (word == shown) & shown_real);
    if (asks & !valid & !cs_n & here & (since >= 3'd2)) assert ((full_reg == 1'b0) | ((rdata_reg == word) & !empty));
    if (asks & !valid) assert (!taken);
  end
endmodule
