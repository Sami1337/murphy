// Copyright (c) 2026 Sami Maitah
// SPDX-License-Identifier: Apache-2.0
//
// For the proofs only: a program memory that may answer with any word in any clock.
// What is proven with this memory is true for every program.
module prog_mem (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        we,
    input  wire [5:0]  waddr,
    input  wire [15:0] wdata,
    input  wire [5:0]  raddr,
    output wire [15:0] rdata
);
  (* anyseq *) wire [15:0] any;
  assign rdata = any;
endmodule
