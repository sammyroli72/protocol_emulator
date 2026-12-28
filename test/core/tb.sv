// Testbench wrapper. Pins selected by `loop` are wired from output back to
// input; the rest are driven by the test through `ext`.
`default_nettype none
`timescale 1ns / 1ps

module tb;
  logic        clk, rst_n, we, re;
  logic [8:0]  addr;
  logic [15:0] wdata, rdata, pin_out, pin_oe, ext, loop;
  wire  [15:0] pin_in = (pin_out & loop) | (ext & ~loop);

  pe_core dut (.*);

  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
  end
endmodule
