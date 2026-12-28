// Small synchronous FIFO. The oldest word is always visible on rdata.
// Pushes when full and pops when empty are ignored.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_fifo #(
    parameter int WIDTH = 16,
    parameter int LOG2_DEPTH = 2
) (
    input  wire              clk,
    input  wire              rst_n,
    input  wire              push,
    input  wire  [WIDTH-1:0] wdata,
    input  wire              pop,
    output logic [WIDTH-1:0] rdata,
    output logic             full,
    output logic             empty
);

  // Pointers carry one extra bit, which tells full apart from empty
  logic [WIDTH-1:0]    mem [0:(1<<LOG2_DEPTH)-1];
  logic [LOG2_DEPTH:0] wptr, rptr;

  assign empty = (wptr == rptr);
  assign full  = (wptr == {~rptr[LOG2_DEPTH], rptr[LOG2_DEPTH-1:0]});
  assign rdata = mem[rptr[LOG2_DEPTH-1:0]];

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      wptr <= '0;
      rptr <= '0;
    end else begin
      if (push && !full)  wptr <= wptr + 1'b1;
      if (pop  && !empty) rptr <= rptr + 1'b1;
    end

  // Storage needs no reset: it is never read before being written
  always_ff @(posedge clk)
    if (push && !full) mem[wptr[LOG2_DEPTH-1:0]] <= wdata;

endmodule

`default_nettype wire
