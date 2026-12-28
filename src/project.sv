// Tiny Tapeout top level: protocol emulator core plus its SPI host link.
//
//   ui_in[0] HOST_SCK   ui_in[1] HOST_CSn   ui_in[2] HOST_COPI   uo_out[0] HOST_CIPO
//
// Engine pin numbers: input 0-7 = ui_in, output 0-7 = uo_out, 8-15 = uio (both
// ways). Output 0 is taken by HOST_CIPO.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module tt_um_sammyroli72_protocol_emulator (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  // Reset takes effect at once but is released in step with the clock, so all
  // flip-flops leave reset on the same edge
  /* verilator lint_off SYNCASYNCNET */  // intended: this is a reset synchronizer
  logic [1:0] rst_sync;
  /* verilator lint_on SYNCASYNCNET */
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) rst_sync <= 2'b00;
    else        rst_sync <= {rst_sync[0], 1'b1};
  wire rst_n_i = rst_sync[1];

  logic [8:0]  addr;
  logic        we, re, cipo;
  logic [15:0] wdata, rdata, pin_out, pin_oe;

  pe_host_spi u_host (
      .clk, .rst_n(rst_n_i),
      .sck(ui_in[0]), .cs_n(ui_in[1]), .copi(ui_in[2]), .cipo,
      .addr, .we, .re, .wdata, .rdata
  );

  pe_core #(.N(4)) u_core (
      .clk, .rst_n(rst_n_i),
      .addr, .we, .re, .wdata, .rdata,
      .pin_in({uio_in, ui_in}), .pin_out, .pin_oe
  );

  assign uo_out  = {pin_out[7:1], cipo};
  assign uio_out = pin_out[15:8];
  assign uio_oe  = pin_oe[15:8];

  wire _unused = &{ena, pin_out[0], pin_oe[7:0], 1'b0};

endmodule

`default_nettype wire
