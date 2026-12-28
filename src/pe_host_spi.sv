// SPI target (mode 0, MSB first) that lets the host reach the register bus.
//
// While CSn is low: one 16-bit command, then any number of 16-bit data words.
//   command = [15] 1=write 0=read | [14] step the address after each word |
//             [13:9] zero | [8:0] address
//
// SCK is sampled with the chip clock, so it must be at most clk/8. A read word
// takes effect (e.g. pops a FIFO) only once all 16 of its bits have been read.
// SPDX-License-Identifier: Apache-2.0
`default_nettype none

module pe_host_spi (
    input  wire         clk,
    input  wire         rst_n,

    input  wire         sck,      // asynchronous
    input  wire         cs_n,     // asynchronous
    input  wire         copi,     // asynchronous
    output logic        cipo,

    output logic [8:0]  addr,
    output logic        we,
    output logic        re,
    output logic [15:0] wdata,
    input  wire  [15:0] rdata
);

  // Synchronizers; the third SCK stage is for edge detection
  logic [2:0] sck_s;
  logic [1:0] cs_s, copi_s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      sck_s  <= '0;
      cs_s   <= '1;
      copi_s <= '0;
    end else begin
      sck_s  <= {sck_s[1:0], sck};
      cs_s   <= {cs_s[0], cs_n};
      copi_s <= {copi_s[0], copi};
    end

  wire selected = !cs_s[1];
  wire rise     = selected &&  sck_s[1] && !sck_s[2];
  wire fall     = selected && !sck_s[1] &&  sck_s[2];

  logic [3:0]  bit_cnt;
  logic [15:0] rx_sh, tx_sh;
  logic        have_cmd, is_write, step;
  logic        advance, load;       // the two clocks after a finished word

  wire [15:0] word      = {rx_sh[14:0], copi_s[1]};
  wire        word_done = rise && (bit_cnt == 4'd15);

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      bit_cnt  <= '0;
      rx_sh    <= '0;
      tx_sh    <= '0;
      have_cmd <= 1'b0;
      is_write <= 1'b0;
      step     <= 1'b0;
      advance  <= 1'b0;
      load     <= 1'b0;
      addr     <= '0;
      we       <= 1'b0;
      re       <= 1'b0;
      wdata    <= '0;
      cipo     <= 1'b0;
    end else begin
      we      <= 1'b0;
      re      <= 1'b0;
      advance <= word_done;         // clock 1: we/re are high, addr still valid
      load    <= advance;           // clock 2: addr has stepped, rdata is new

      if (rise) begin
        rx_sh   <= word;
        bit_cnt <= bit_cnt + 4'd1;
      end

      if (word_done) begin
        if (!have_cmd) begin
          have_cmd <= 1'b1;
          is_write <= word[15];
          step     <= word[14];
          addr     <= word[8:0];
        end else begin
          we    <= is_write;
          re    <= !is_write;
          wdata <= word;
        end
      end

      if (advance && (we || re) && step) addr <= addr + 9'd1;
      if (load) tx_sh <= is_write ? 16'd0 : rdata;

      if (fall) begin
        cipo  <= tx_sh[15];
        tx_sh <= {tx_sh[14:0], 1'b0};
      end

      if (!selected) begin
        bit_cnt  <= '0;
        have_cmd <= 1'b0;
        tx_sh    <= '0;
        cipo     <= 1'b0;
      end
    end

endmodule

`default_nettype wire
