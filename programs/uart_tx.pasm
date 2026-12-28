; UART transmitter, 8N1. 8 ticks per bit: divider = clk / (8 * baud).
; TX is both the OUT pin and the SET pin. Shift right (LSB first).
; The host sets TX high before starting, so the line idles high.
.program uart_tx
.wrap_target
    pull block              ; wait for a byte, line stays high
    set x, 7                ; 8 data bits
    set pins, 0 [7]         ; start bit
bitloop:
    out pins, 1 [6]         ; data bit
    jmp x--, bitloop
    set pins, 1 [5]         ; stop bit; pull + set x fill its last 2 ticks
.wrap
