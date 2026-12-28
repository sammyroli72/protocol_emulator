# SPDX-License-Identifier: Apache-2.0
"""Host-side view of the chip: register names and how to encode settings.

Has no simulator or hardware dependency, so the tests and a future driver for
the demo board can share it."""

ENABLE, RESTART, PIN_OUT, PIN_DIR, PIN_IN, ID = range(0x100, 0x106)
START, DIV_INT, DIV_FRAC, WRAP, SHIFT, BASES, COUNTS = range(0x20, 0x27)
TXDATA, RXDATA, STATUS = 0x28, 0x29, 0x2A
TX_EMPTY, TX_FULL, RX_EMPTY, RX_FULL, STALLED = (1 << i for i in range(5))
ID_VALUE = 0x5045

WRITE, STEP = 1 << 15, 1 << 14      # SPI command flags


def settings(prog, div=1.0, out=0, out_n=1, set_=0, set_n=1, side=0, in_=0, jmp=0,
             out_right=True, in_right=True, autopull=0, autopush=0):
    """Register values START..COUNTS, in address order, for an assembled program.
    autopull and autopush are thresholds in bits; 0 turns them off."""
    fixed = round(div * 256)
    return [
        0,
        fixed >> 8,
        fixed & 0xFF,
        prog.wrap_top << 8 | prog.wrap_bottom,
        (out_right | in_right << 1 | (autopull > 0) << 2 | (autopush > 0) << 3
         | (autopull & 15) << 4 | (autopush & 15) << 8),
        out | set_ << 4 | side << 8 | in_ << 12,
        out_n | set_n << 5 | prog.side_count << 8 | prog.side_pindir << 10 | jmp << 12,
    ]
