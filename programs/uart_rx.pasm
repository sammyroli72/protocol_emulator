; UART receiver, 8N1. 8 ticks per bit: divider = clk / (8 * baud).
; RX is IN pin 0. Shift right (LSB first), so the byte lands in bits 15:8.
.program uart_rx
.wrap_target
    wait 0 pin 0            ; falling edge of the start bit
    set x, 7 [10]           ; skip to the middle of the first data bit
bitloop:
    in pins, 1              ; sample mid-bit
    jmp x--, bitloop [6]
    wait 1 pin 0            ; stop bit (also waits out a break)
    push block
.wrap
