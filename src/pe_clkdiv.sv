// Fractional clock divider. Produces a one-clock `tick` on average every
// div_int + div_frac/256 clocks. This is a clock enable, not a new clock.
// div_int = 0 is treated as 1.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_clkdiv (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         enable,
    input  wire         restart,
    input  wire  [15:0] div_int,
    input  wire  [7:0]  div_frac,
    output logic        tick
);

  logic [15:0] cnt;
  logic [7:0]  acc;
  logic [8:0]  acc_next;
  logic [15:0] whole;

  // When the fraction overflows, that period is one clock longer
  assign acc_next = {1'b0, acc} + {1'b0, div_frac};
  assign whole    = (div_int == 16'd0) ? 16'd0 : div_int - 16'd1;
  assign tick     = enable && !restart && (cnt == 16'd0);

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      cnt <= '0;
      acc <= '0;
    end else if (restart) begin
      cnt <= '0;
      acc <= '0;
    end else if (tick) begin
      cnt <= whole + {15'd0, acc_next[8]};
      acc <= acc_next[7:0];
    end else if (enable) begin
      cnt <= cnt - 16'd1;
    end

endmodule

`default_nettype wire
