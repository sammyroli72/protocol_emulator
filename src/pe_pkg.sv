// Shared constants and types for the protocol emulator.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

package pe_pkg;

  // Instruction layout: [15:13] opcode | [12:8] side-set + delay | [7:0] operands
  localparam logic [2:0] OP_JMP  = 3'd0;
  localparam logic [2:0] OP_WAIT = 3'd1;
  localparam logic [2:0] OP_IN   = 3'd2;
  localparam logic [2:0] OP_OUT  = 3'd3;
  localparam logic [2:0] OP_FIFO = 3'd4;  // PUSH and PULL
  localparam logic [2:0] OP_MOV  = 3'd5;
  localparam logic [2:0] OP_IRQ  = 3'd6;  // reserved, currently does nothing
  localparam logic [2:0] OP_SET  = 3'd7;

  // Sources and destinations (operand bits [7:5], or [2:0] for a MOV source)
  localparam logic [2:0] LOC_PINS    = 3'd0;
  localparam logic [2:0] LOC_X       = 3'd1;
  localparam logic [2:0] LOC_Y       = 3'd2;
  localparam logic [2:0] LOC_NULL    = 3'd3;
  localparam logic [2:0] LOC_PINDIRS = 3'd4;
  localparam logic [2:0] LOC_PC      = 3'd5;
  localparam logic [2:0] LOC_ISR     = 3'd6;
  localparam logic [2:0] LOC_OSR     = 3'd7;

  // Per-engine settings, written by the host before starting a program
  typedef struct packed {
    logic [15:0] div_int;      // clock divider, whole part
    logic [7:0]  div_frac;     // clock divider, 1/256ths
    logic [4:0]  start_pc;
    logic [4:0]  wrap_top;     // after this instruction...
    logic [4:0]  wrap_bottom;  // ...continue here
    logic        out_right;    // OSR shifts right (LSB first)
    logic        in_right;     // ISR shifts right (LSB first)
    logic        autopull;
    logic        autopush;
    logic [3:0]  pull_thresh;  // 0 means 16
    logic [3:0]  push_thresh;  // 0 means 16
    logic [3:0]  out_base;
    logic [3:0]  set_base;
    logic [3:0]  side_base;
    logic [3:0]  in_base;
    logic [4:0]  out_count;    // 0..16
    logic [2:0]  set_count;    // 0..5
    logic [1:0]  side_count;   // 0..2
    logic        side_pindir;  // side-set drives directions, not values
    logic [3:0]  jmp_pin;
  } engine_cfg_t;

endpackage

`default_nettype wire
