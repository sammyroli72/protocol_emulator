<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

The chip has four small programmable engines. Each one runs a program of up to
32 instructions that moves bits between FIFOs and pins with exact timing. The
programs decide which protocol the chip speaks (UART, SPI, and others), so no
protocol is built into the hardware.

Each engine has its own instruction store, a 4-word TX and RX FIFO, two shift
registers (OSR out, ISR in), two counters (X, Y) and a fractional clock divider.
All four engines share 16 inputs and 16 outputs. Inputs pass through two-stage
synchronizers. Outputs and directions are registered.

A host, normally the RP2350 on the demo board, controls the chip over SPI:

| Pin | Function |
|---|---|
| `ui[0]` | HOST_SCK, at most clk/8 |
| `ui[1]` | HOST_CSn |
| `ui[2]` | HOST_COPI |
| `uo[0]` | HOST_CIPO |

SPI mode 0, MSB first, 16-bit words. While CSn is low, the host sends one command
word and then any number of data words:

```
command = [15] 1=write 0=read | [14] step the address after each word | [8:0] address
```

The full register map and instruction set are in the project README.

Engine pin numbers: inputs 0-7 are `ui[7:0]`, outputs 0-7 are `uo[7:0]`, and
pins 8-15 are `uio[7:0]` in both directions. Output 0 is taken by HOST_CIPO.

## How to test

1. Reset the chip and read register `0x105` (ID). It returns `0x5045`.
2. Write a program, for example `programs/uart_tx.pasm` assembled with
   `tools/pasm.py`, to engine 0 at addresses `0x00-0x1f`, and its settings to
   `0x20-0x26`.
3. Write the TX pin's bit to PIN_OUT (`0x102`) so the line idles high.
4. Write `1` to RESTART (`0x101`), then to ENABLE (`0x100`).
5. Write bytes to TXDATA (`0x28`). They appear as UART on the chosen output pin.

## External hardware

None needed beyond the demo board. Connect any UART, SPI or other device to the
free `ui`, `uo` and `uio` pins.
