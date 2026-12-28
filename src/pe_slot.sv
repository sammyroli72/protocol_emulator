// One engine plus everything private to it: instruction store, settings,
// clock divider and FIFOs. Register map is in README.md.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_slot (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         enable,
    input  wire         restart,

    // Host register bus
    input  wire  [5:0]  addr,
    input  wire         we,
    input  wire         re,
    input  wire  [15:0] wdata,
    output logic [15:0] rdata,

    input  wire  [15:0] pin_sync,
    output logic [15:0] out_mask,
    output logic [15:0] out_val,
    output logic [15:0] dir_mask,
    output logic [15:0] dir_val
);

  // ---- instruction store: 32 x 16 flip-flops, not reset ------------------
  logic [15:0] imem [0:31];
  logic [4:0]  pc;
  wire  [15:0] instr = imem[pc];

  always_ff @(posedge clk)
    if (we && !addr[5]) imem[addr[4:0]] <= wdata;

  // ---- settings ----------------------------------------------------------
  pe_pkg::engine_cfg_t cfg;

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      cfg <= '0;
    end else if (we) begin
      case (addr)
        6'h20: cfg.start_pc <= wdata[4:0];
        6'h21: cfg.div_int  <= wdata;
        6'h22: cfg.div_frac <= wdata[7:0];
        6'h23: begin
          cfg.wrap_bottom <= wdata[4:0];
          cfg.wrap_top    <= wdata[12:8];
        end
        6'h24: begin
          cfg.out_right   <= wdata[0];
          cfg.in_right    <= wdata[1];
          cfg.autopull    <= wdata[2];
          cfg.autopush    <= wdata[3];
          cfg.pull_thresh <= wdata[7:4];
          cfg.push_thresh <= wdata[11:8];
        end
        6'h25: begin
          cfg.out_base  <= wdata[3:0];
          cfg.set_base  <= wdata[7:4];
          cfg.side_base <= wdata[11:8];
          cfg.in_base   <= wdata[15:12];
        end
        6'h26: begin
          cfg.out_count   <= wdata[4:0];
          cfg.set_count   <= wdata[7:5];
          cfg.side_count  <= wdata[9:8];
          cfg.side_pindir <= wdata[10];
          cfg.jmp_pin     <= wdata[15:12];
        end
        default: ;
      endcase
    end

  // ---- clock divider, FIFOs, engine --------------------------------------
  logic        tick, stalled;
  logic        tx_empty, tx_full, tx_pop;
  logic        rx_empty, rx_full, rx_push;
  logic [15:0] tx_data, rx_data, rx_rdata;

  pe_clkdiv u_div (
      .clk, .rst_n, .enable, .restart,
      .div_int(cfg.div_int), .div_frac(cfg.div_frac), .tick
  );

  pe_fifo u_tx (
      .clk, .rst_n,
      .push(we && addr == 6'h28), .wdata(wdata), .full(tx_full),
      .pop(tx_pop), .rdata(tx_data), .empty(tx_empty)
  );

  pe_fifo u_rx (
      .clk, .rst_n,
      .push(rx_push), .wdata(rx_data), .full(rx_full),
      .pop(re && addr == 6'h29), .rdata(rx_rdata), .empty(rx_empty)
  );

  pe_engine u_engine (
      .clk, .rst_n, .enable, .restart, .tick, .cfg,
      .pc, .instr,
      .tx_data, .tx_empty, .tx_pop,
      .rx_data, .rx_full, .rx_push,
      .pin_sync, .out_mask, .out_val, .dir_mask, .dir_val,
      .stalled
  );

  always_comb
    case (addr)
      6'h29:   rdata = rx_rdata;
      6'h2a:   rdata = {3'd0, pc, 3'd0, stalled, rx_full, rx_empty, tx_full, tx_empty};
      default: rdata = 16'd0;
    endcase

endmodule

`default_nettype wire
