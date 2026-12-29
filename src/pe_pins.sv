// Pin block: synchronizes inputs and holds the output value and direction
// registers shared by all engines. If two engines write the same pin on the
// same clock, the higher-numbered engine wins. Host writes win over engines.
//
// Engine pin writes are registered on the way in, so they reach the pins one
// clock after leaving the engine. The engines and the pin registers are spread
// across the die; this keeps the long wires between them starting at a
// flip-flop rather than at the end of an engine's logic.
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
    output logic [N-1:0][15:0] pin_sync,  // safe to use; one copy per engine

    input  wire  [N-1:0][15:0] out_mask,
    input  wire  [N-1:0][15:0] out_val,
    input  wire  [N-1:0][15:0] dir_mask,
    input  wire  [N-1:0][15:0] dir_val,

    input  wire                host_out_we,
    input  wire                host_dir_we,
    input  wire  [15:0]        host_wdata
);

  // Two-stage synchronizer. The second stage is copied for each engine so each
  // copy can sit near its engine. keep on the process stops synthesis merging
  // the identical copies back into one.
  logic [15:0] meta;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) meta <= '0;
    else        meta <= pin_in;

  for (genvar i = 0; i < N; i++) begin : g_sync
    (* keep *) always_ff @(posedge clk or negedge rst_n)
      if (!rst_n) pin_sync[i] <= '0;
      else        pin_sync[i] <= meta;
  end

  logic [N-1:0][15:0] om_q, ov_q, dm_q, dv_q;   // engine writes, one clock late
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      om_q <= '0;
      ov_q <= '0;
      dm_q <= '0;
      dv_q <= '0;
    end else begin
      om_q <= out_mask;
      ov_q <= out_val;
      dm_q <= dir_mask;
      dv_q <= dir_val;
    end

  logic [15:0] out_next, oe_next;
  always_comb begin
    out_next = pin_out;
    oe_next  = pin_oe;
    for (int i = 0; i < N; i++) begin
      out_next = (out_next & ~om_q[i]) | (ov_q[i] & om_q[i]);
      oe_next  = (oe_next  & ~dm_q[i]) | (dv_q[i] & dm_q[i]);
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
