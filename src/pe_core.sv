// Protocol emulator core: N engines, the shared pin block and the host
// register bus. addr[8]=1 selects global registers; otherwise addr[7:6] is the
// engine and addr[5:0] its register.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_core #(
    parameter int N = 4      // 1..4
) (
    input  wire         clk,
    input  wire         rst_n,

    input  wire  [8:0]  addr,
    input  wire         we,
    input  wire         re,
    input  wire  [15:0] wdata,
    output logic [15:0] rdata,   // combinational

    input  wire  [15:0] pin_in,
    output logic [15:0] pin_out,
    output logic [15:0] pin_oe
);

  wire global_we = we && addr[8];

  // One write can start several engines on the same clock
  logic [N-1:0] enable;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n)                                enable <= '0;
    else if (global_we && addr[5:0] == 6'h00)  enable <= wdata[N-1:0];

  wire [N-1:0] restart = (global_we && addr[5:0] == 6'h01) ? wdata[N-1:0] : '0;

  logic [N-1:0][15:0] pin_sync;   // one synchronized copy per engine
  logic [N-1:0][15:0] out_mask, out_val, dir_mask, dir_val, slot_rdata;

  for (genvar i = 0; i < N; i++) begin : g_slot
    wire sel = !addr[8] && (addr[7:6] == 2'(i));
    pe_slot u_slot (
        .clk, .rst_n,
        .enable(enable[i]), .restart(restart[i]),
        .addr(addr[5:0]), .we(we && sel), .re(re && sel), .wdata,
        .rdata(slot_rdata[i]),
        .pin_sync(pin_sync[i]),
        .out_mask(out_mask[i]), .out_val(out_val[i]),
        .dir_mask(dir_mask[i]), .dir_val(dir_val[i])
    );
  end

  pe_pins #(.N(N)) u_pins (
      .clk, .rst_n,
      .pin_in, .pin_out, .pin_oe, .pin_sync,
      .out_mask, .out_val, .dir_mask, .dir_val,
      .host_out_we(global_we && addr[5:0] == 6'h02),
      .host_dir_we(global_we && addr[5:0] == 6'h03),
      .host_wdata(wdata)
  );

  always_comb begin
    rdata = 16'd0;
    if (addr[8]) begin
      case (addr[5:0])
        6'h00:   rdata = 16'(enable);
        6'h04:   rdata = pin_sync[0];
        6'h05:   rdata = 16'h5045;   // "PE", to check the link works
        default: rdata = 16'd0;
      endcase
    end else begin
      for (int i = 0; i < N; i++)
        if (addr[7:6] == 2'(i)) rdata = slot_rdata[i];
    end
  end

endmodule

`default_nettype wire
