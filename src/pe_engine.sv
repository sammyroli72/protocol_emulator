// One protocol engine: fetch, decode and execute in a single cycle.
//
// An instruction runs on a `tick` when the delay counter is zero. It either
// completes, or stalls and retries on the next tick. After completing, the
// engine waits for the instruction's delay. Side-set pins change on the first
// tick of an instruction, even if it stalls.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_engine (
    input  wire                         clk,
    input  wire                         rst_n,
    input  wire                         enable,
    input  wire                         restart,
    input  wire                         tick,
    input  wire pe_pkg::engine_cfg_t    cfg,

    output logic [4:0]                  pc,
    input  wire  [15:0]                 instr,

    input  wire  [15:0]                 tx_data,
    input  wire                         tx_empty,
    output logic                        tx_pop,
    output logic [15:0]                 rx_data,
    input  wire                         rx_full,
    output logic                        rx_push,

    input  wire  [15:0]                 pin_sync,
    output logic [15:0]                 out_mask,
    output logic [15:0]                 out_val,
    output logic [15:0]                 dir_mask,
    output logic [15:0]                 dir_val,

    output logic                        stalled
);

  // ---- helpers ----------------------------------------------------------
  function automatic logic [15:0] low_mask(input logic [4:0] n);
    low_mask = ~(16'hffff << n);              // n ones; n may be 16
  endfunction

  function automatic logic [15:0] rotl(input logic [15:0] v, input logic [3:0] n);
    logic [31:0] t;
    t    = {v, v} << n;
    rotl = t[31:16];
  endfunction

  function automatic logic [15:0] rotr(input logic [15:0] v, input logic [3:0] n);
    logic [31:0] t;
    t    = {v, v} >> n;
    rotr = t[15:0];
  endfunction

  function automatic logic [15:0] reverse(input logic [15:0] v);
    for (int i = 0; i < 16; i++) reverse[i] = v[15-i];
  endfunction

  // ---- state ------------------------------------------------------------
  logic [15:0] x, y, osr, isr;
  logic [4:0]  osr_cnt;    // bits already shifted out of OSR (16 = empty)
  logic [4:0]  isr_cnt;    // bits shifted into ISR so far
  logic [4:0]  delay_cnt;

  // ---- decode -----------------------------------------------------------
  wire [2:0] op    = instr[15:13];
  wire [4:0] dss   = instr[12:8];
  wire [2:0] loc   = instr[7:5];
  wire [4:0] n     = {instr[3:0] == 4'd0, instr[3:0]};   // bit count, 0 = 16

  logic [1:0] side_bits;
  logic [4:0] delay;
  always_comb
    case (cfg.side_count)
      2'd0:    begin side_bits = 2'b00;           delay = dss;                end
      2'd1:    begin side_bits = {1'b0, dss[4]};  delay = {1'b0, dss[3:0]};   end
      default: begin side_bits = dss[4:3];        delay = {2'b00, dss[2:0]};  end
    endcase

  wire [4:0] pull_thresh = {cfg.pull_thresh == 4'd0, cfg.pull_thresh};
  wire [4:0] push_thresh = {cfg.push_thresh == 4'd0, cfg.push_thresh};
  wire       osr_empty   = (osr_cnt >= pull_thresh);

  wire [15:0] pins_in = rotr(pin_sync, cfg.in_base);     // in_base becomes bit 0

  // ---- shift paths ------------------------------------------------------
  wire [4:0]  inv_n   = 5'd16 - n;
  wire [15:0] n_mask  = low_mask(n);

  logic [15:0] in_src;
  always_comb
    case (loc)
      pe_pkg::LOC_PINS: in_src = pins_in;
      pe_pkg::LOC_X:    in_src = x;
      pe_pkg::LOC_Y:    in_src = y;
      pe_pkg::LOC_ISR:  in_src = isr;
      pe_pkg::LOC_OSR:  in_src = osr;
      default:          in_src = 16'd0;
    endcase

  wire [15:0] in_bits   = in_src & n_mask;
  wire [15:0] isr_shift = cfg.in_right ? ((isr >> n) | (in_bits << inv_n))
                                       : ((isr << n) | in_bits);
  wire [5:0]  isr_sum   = {1'b0, isr_cnt} + {1'b0, n};
  wire [4:0]  isr_cnt_n = (isr_sum > 6'd16) ? 5'd16 : isr_sum[4:0];

  wire [15:0] out_bits  = cfg.out_right ? (osr & n_mask) : (osr >> inv_n);
  wire [15:0] osr_shift = cfg.out_right ? (osr >> n)     : (osr << n);
  wire [5:0]  osr_sum   = {1'b0, osr_cnt} + {1'b0, n};
  wire [4:0]  osr_cnt_n = (osr_sum > 6'd16) ? 5'd16 : osr_sum[4:0];

  // ---- MOV source -------------------------------------------------------
  logic [15:0] mov_raw, mov_val;
  always_comb begin
    case (instr[2:0])
      pe_pkg::LOC_PINS: mov_raw = pins_in;
      pe_pkg::LOC_X:    mov_raw = x;
      pe_pkg::LOC_Y:    mov_raw = y;
      pe_pkg::LOC_ISR:  mov_raw = isr;
      pe_pkg::LOC_OSR:  mov_raw = osr;
      default:          mov_raw = 16'd0;
    endcase
    case (instr[4:3])
      2'd1:    mov_val = ~mov_raw;
      2'd2:    mov_val = reverse(mov_raw);
      default: mov_val = mov_raw;
    endcase
  end

  // ---- conditions -------------------------------------------------------
  logic jmp_taken;
  always_comb
    case (loc)
      3'd0: jmp_taken = 1'b1;
      3'd1: jmp_taken = (x == 16'd0);
      3'd2: jmp_taken = (x != 16'd0);            // x--
      3'd3: jmp_taken = (y == 16'd0);
      3'd4: jmp_taken = (y != 16'd0);            // y--
      3'd5: jmp_taken = (x != y);
      3'd6: jmp_taken = pin_sync[cfg.jmp_pin];
      3'd7: jmp_taken = !osr_empty;
    endcase

  logic wait_met;
  always_comb
    case (instr[6:5])
      2'd0:    wait_met = (pins_in[instr[3:0]]  == instr[7]);   // relative to in_base
      2'd1:    wait_met = (pin_sync[instr[3:0]] == instr[7]);   // absolute pin number
      default: wait_met = 1'b1;                                 // reserved
    endcase

  // PUSH/PULL operands: [7] 1=PULL, [6] only if full/empty, [5] block
  wire is_pull   = instr[7];
  wire cond_only = instr[6];
  wire block     = instr[5];
  wire pull_act  = is_pull  && (!cond_only || osr_empty);
  wire push_act  = !is_pull && (!cond_only || isr_cnt >= push_thresh);
  wire in_pushes = cfg.autopush && (isr_cnt_n >= push_thresh);

  // ---- stall and issue --------------------------------------------------
  logic stall;
  always_comb
    case (op)
      pe_pkg::OP_WAIT: stall = !wait_met;
      pe_pkg::OP_IN:   stall = in_pushes && rx_full;
      pe_pkg::OP_OUT:  stall = cfg.autopull && osr_empty;
      pe_pkg::OP_FIFO: stall = block && ((pull_act && tx_empty) || (push_act && rx_full));
      default:         stall = 1'b0;
    endcase

  wire issue = tick && (delay_cnt == 5'd0) && !restart;
  wire done  = issue && !stall;

  assign stalled = enable && (delay_cnt == 5'd0) && stall;

  // ---- autopull ---------------------------------------------------------
  // Refill either on the tick that empties OSR, so back-to-back words have no
  // gap, or as soon as data arrives if the FIFO was empty at that moment.
  wire out_drains = done && op == pe_pkg::OP_OUT && (osr_cnt_n >= pull_thresh);
  wire osr_busy   = done && ((op == pe_pkg::OP_FIFO && is_pull) ||
                             (op == pe_pkg::OP_MOV && loc == pe_pkg::LOC_OSR));
  wire refill     = cfg.autopull && enable && !restart && !tx_empty &&
                    (out_drains || (osr_empty && !osr_busy));
  wire do_pull    = done && op == pe_pkg::OP_FIFO && pull_act;

  assign tx_pop = refill || (do_pull && !tx_empty);

  // ---- RX FIFO ----------------------------------------------------------
  assign rx_push = done && ((op == pe_pkg::OP_IN && in_pushes) ||
                            (op == pe_pkg::OP_FIFO && push_act && !rx_full));
  assign rx_data = (op == pe_pkg::OP_IN) ? isr_shift : isr;

  // ---- pin writes -------------------------------------------------------
  logic        wr_out, wr_dir;       // main write to pin values / directions
  logic [15:0] wr_data, wr_mask;
  always_comb begin
    wr_out  = 1'b0;
    wr_dir  = 1'b0;
    wr_data = rotl(out_bits, cfg.out_base);
    wr_mask = rotl(low_mask(cfg.out_count), cfg.out_base);
    case (op)
      pe_pkg::OP_OUT: begin
        wr_out = done && loc == pe_pkg::LOC_PINS;
        wr_dir = done && loc == pe_pkg::LOC_PINDIRS;
      end
      pe_pkg::OP_MOV: begin
        wr_out  = done && loc == pe_pkg::LOC_PINS;
        wr_data = rotl(mov_val, cfg.out_base);
      end
      pe_pkg::OP_SET: begin
        wr_out  = done && loc == pe_pkg::LOC_PINS;
        wr_dir  = done && loc == pe_pkg::LOC_PINDIRS;
        wr_data = rotl({11'd0, instr[4:0]}, cfg.set_base);
        wr_mask = rotl(low_mask({2'b00, cfg.set_count}), cfg.set_base);
      end
      default: ;
    endcase
  end

  wire [15:0] side_mask = issue ? rotl(low_mask({3'b000, cfg.side_count}), cfg.side_base) : 16'd0;
  wire [15:0] side_val  = rotl({14'd0, side_bits}, cfg.side_base);
  wire [15:0] side_out  = cfg.side_pindir ? 16'd0 : side_mask;
  wire [15:0] side_dir  = cfg.side_pindir ? side_mask : 16'd0;

  // Side-set wins if it targets the same pin as the main write
  assign out_mask = (wr_out ? wr_mask : 16'd0) | side_out;
  assign dir_mask = (wr_dir ? wr_mask : 16'd0) | side_dir;
  assign out_val  = (wr_data & ~side_out) | (side_val & side_out);
  assign dir_val  = (wr_data & ~side_dir) | (side_val & side_dir);

  // ---- next PC ----------------------------------------------------------
  logic [4:0] pc_next;
  always_comb begin
    pc_next = (pc == cfg.wrap_top) ? cfg.wrap_bottom : pc + 5'd1;
    if (op == pe_pkg::OP_JMP && jmp_taken)                 pc_next = instr[4:0];
    if (op == pe_pkg::OP_OUT && loc == pe_pkg::LOC_PC)     pc_next = out_bits[4:0];
    if (op == pe_pkg::OP_MOV && loc == pe_pkg::LOC_PC)     pc_next = mov_val[4:0];
  end

  // ---- registers --------------------------------------------------------
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      pc        <= '0;
      delay_cnt <= '0;
      x         <= '0;
      y         <= '0;
      osr       <= '0;
      isr       <= '0;
      osr_cnt   <= 5'd16;
      isr_cnt   <= '0;
    end else if (restart) begin
      pc        <= cfg.start_pc;
      delay_cnt <= '0;
      isr       <= '0;
      osr_cnt   <= 5'd16;
      isr_cnt   <= '0;
    end else begin
      if (tick && delay_cnt != 5'd0) delay_cnt <= delay_cnt - 5'd1;

      if (done) begin
        pc        <= pc_next;
        delay_cnt <= delay;

        case (op)
          pe_pkg::OP_JMP: begin
            if (loc == 3'd2) x <= x - 16'd1;
            if (loc == 3'd4) y <= y - 16'd1;
          end
          pe_pkg::OP_IN: begin
            isr     <= in_pushes ? 16'd0 : isr_shift;
            isr_cnt <= in_pushes ? 5'd0  : isr_cnt_n;
          end
          pe_pkg::OP_OUT: begin
            osr     <= osr_shift;
            osr_cnt <= osr_cnt_n;
            if (loc == pe_pkg::LOC_X) x <= out_bits;
            if (loc == pe_pkg::LOC_Y) y <= out_bits;
          end
          pe_pkg::OP_FIFO: begin
            if (push_act) begin
              isr     <= '0;
              isr_cnt <= '0;
            end
            if (pull_act) begin
              osr     <= tx_empty ? x : tx_data;   // non-blocking PULL falls back to X
              osr_cnt <= '0;
            end
          end
          pe_pkg::OP_MOV: begin
            if (loc == pe_pkg::LOC_X) x <= mov_val;
            if (loc == pe_pkg::LOC_Y) y <= mov_val;
            if (loc == pe_pkg::LOC_ISR) begin
              isr     <= mov_val;
              isr_cnt <= '0;
            end
            if (loc == pe_pkg::LOC_OSR) begin
              osr     <= mov_val;
              osr_cnt <= '0;
            end
          end
          pe_pkg::OP_SET: begin
            if (loc == pe_pkg::LOC_X) x <= {11'd0, instr[4:0]};
            if (loc == pe_pkg::LOC_Y) y <= {11'd0, instr[4:0]};
          end
          default: ;
        endcase
      end

      if (refill) begin
        osr     <= tx_data;
        osr_cnt <= '0;
      end
    end

endmodule

`default_nettype wire
