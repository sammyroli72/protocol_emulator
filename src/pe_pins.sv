// Pin block: synchronizes inputs and holds the output value and direction
// registers shared by all engines. If two engines write the same pin on the
// same clock, the higher-numbered engine wins. Host writes win over engines.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_pins #(
    parameter int N = 4
) (
    input  wire                clk,
    input  wire                rst_n,

    input  wire  [15:0]        pin_in,    // raw, asynchronous
    output logic [15:0]        pin_out,
    output logic [15:0]        pin_oe,
    output logic [15:0]        pin_sync,  // safe to use inside the chip

    input  wire  [N-1:0][15:0] out_mask,
    input  wire  [N-1:0][15:0] out_val,
    input  wire  [N-1:0][15:0] dir_mask,
    input  wire  [N-1:0][15:0] dir_val,

    input  wire                host_out_we,
    input  wire                host_dir_we,
    input  wire  [15:0]        host_wdata
);

  logic [15:0] meta;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      meta     <= '0;
      pin_sync <= '0;
    end else begin
      meta     <= pin_in;
      pin_sync <= meta;
    end

  logic [15:0] out_next, oe_next;
  always_comb begin
    out_next = pin_out;
    oe_next  = pin_oe;
    for (int i = 0; i < N; i++) begin
      out_next = (out_next & ~out_mask[i]) | (out_val[i] & out_mask[i]);
      oe_next  = (oe_next  & ~dir_mask[i]) | (dir_val[i] & dir_mask[i]);
    end
    if (host_out_we) out_next = host_wdata;
    if (host_dir_we) oe_next  = host_wdata;
  end

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      pin_out <= '0;
      pin_oe  <= '0;   // every pin starts as an input
    end else begin
      pin_out <= out_next;
      pin_oe  <= oe_next;
    end

endmodule

`default_nettype wire
