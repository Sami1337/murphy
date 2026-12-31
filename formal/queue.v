// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// PROOF 4: a queue loses no word, invents no word and keeps the order.
//
// The tool chooses one word: the word number k that goes in. We write down its value.
// When the word number k comes out, it must be the same. k is free, so this is true
// for every word.
module queue (
    input wire        clk,
    input wire        rst_n,
    input wire        flush,
    input wire        push,
    input wire [15:0] din,
    input wire        pop
);
  reg started = 1'b0;
  always @(posedge clk) started <= 1'b1;
  always @* if (!started) assume (!rst_n);

  wire [15:0] dout;
  wire        empty, full;
  wire [3:0]  level;
  fifo q (.clk(clk), .rst_n(rst_n), .flush(flush), .push(push), .din(din), .pop(pop),
          .dout(dout), .empty(empty), .full(full), .level(level));

  reg [7:0] ins;                       // words that went in since the last flush
  reg [7:0] outs;                      // words that came out
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)     begin ins <= 8'd0; outs <= 8'd0; end
    else if (flush) begin ins <= 8'd0; outs <= 8'd0; end
    else begin
      if (push & !full) ins  <= ins + 8'd1;
      if (pop & !empty) outs <= outs + 8'd1;
    end
  end

  (* anyconst *) reg [7:0] k;
  reg [15:0] saved;
  always @(posedge clk) if (push & !full & (ins == k)) saved <= din;
  wire [7:0] ahead  = k - outs;        // how many words are in front of word k
  wire       inside = (ahead < level); // word k waits in the queue

  // The statement.
  always @* if (started & rst_n) begin
    assert (level <= 4'd8);
    assert (level == ins - outs);
    assert (empty == (level == 4'd0));
    assert (full == (level == 4'd8));
    if (!empty & (outs == k)) assert (dout == saved);
  end

  // Help for the proof: where word k is stored.
  (* hierconn *) wire [2:0]  \q.rp ;
  (* hierconn *) wire [2:0]  \q.wp ;
  (* hierconn *) wire [15:0] \q.mem[0] ;
  (* hierconn *) wire [15:0] \q.mem[1] ;
  (* hierconn *) wire [15:0] \q.mem[2] ;
  (* hierconn *) wire [15:0] \q.mem[3] ;
  (* hierconn *) wire [15:0] \q.mem[4] ;
  (* hierconn *) wire [15:0] \q.mem[5] ;
  (* hierconn *) wire [15:0] \q.mem[6] ;
  (* hierconn *) wire [15:0] \q.mem[7] ;
  wire [127:0] all = {\q.mem[7] , \q.mem[6] , \q.mem[5] , \q.mem[4] ,
                      \q.mem[3] , \q.mem[2] , \q.mem[1] , \q.mem[0] };
  always @* if (started & rst_n) begin
    assert (\q.rp == outs[2:0]);
    assert (\q.wp == ins[2:0]);
    if (inside) assert (all[{k[2:0], 4'd0} +: 16] == saved);
  end
endmodule
