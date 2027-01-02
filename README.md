# Protocol emulator

A reprogrammable chip that speaks hardware protocols (UART, SPI, I2C, ...) by
running small programs, for the
[Jane Street ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).
Nothing in the hardware is specific to one protocol.

**Status (2027-01-02):** a complete Tiny Tapeout chip. The four engines run
UART TX, UART RX and SPI programs, and a host controls them over SPI. All tests
pass on the RTL and on the synthesized gates. The third and fourth layouts missed
timing at the slow corner by only 0.08 ns. The fifth, which makes timing repair
look at the slow corner, is in progress; see [Layout](#layout).

New to this? Start with [docs/EXPLAINER.md](docs/EXPLAINER.md). The project plan
is in [PLAN.md](PLAN.md), and the datasheet page is [docs/info.md](docs/info.md).

## How it works

```
 RP2350 ─SPI─► host link
                  │
 host register bus ─┬─► engine 0 ─┐
                    ├─► engine 1 ─┤   pin block:          16 pins in
                    ├─► engine 2 ─┼─► output registers ─► 16 pins out
                    └─► engine 3 ─┘   input synchronizers 16 directions

 each engine:  32-instruction store ─► decode + execute ─► pins
               TX FIFO ─► OSR (output shift register)
               RX FIFO ◄─ ISR (input shift register)
               X, Y counters, clock divider
```

The host loads a program and settings, starts the engine, then exchanges data
through the FIFOs. An engine runs one instruction per *tick*; the clock divider
sets the tick rate.

## Files

| Path | Contents |
|---|---|
| `src/pe_pkg.sv` | Shared constants, engine settings |
| `src/pe_engine.sv` | The engine: decode, execute, shift registers, stalls |
| `src/pe_fifo.sv` | 4-word FIFO |
| `src/pe_clkdiv.sv` | Fractional clock divider |
| `src/pe_pins.sv` | Input synchronizers and shared output registers |
| `src/pe_slot.sv` | One engine with its instruction store, settings and FIFOs |
| `src/pe_core.sv` | Four slots, pin block, global registers |
| `src/pe_host_spi.sv` | SPI target that turns host words into register reads and writes |
| `src/project.sv` | Tiny Tapeout top level: pins and reset synchronizer |
| `src/project.sdc` | Timing constraints for synthesis, place and route, and sign-off |
| `tools/pasm.py` | Assembler |
| `tools/pe_model.py` | Python reference model of the core, cycle by cycle |
| `tools/pe_host.py` | Register names and settings encoding, shared by tests and drivers |
| `programs/*.pasm` | Protocol programs |
| `test/test.py` | Chip tests through the real pins; also run on the gate netlist |
| `test/core/` | Deeper core tests and the random-program comparison |
| `scripts/` | Lint, synthesis and timing, planted-bug check |
| `docs/` | Datasheet page and explainer |

## Pins and host link

| Pin | Function |
|---|---|
| `ui[0]`, `ui[1]`, `ui[2]` | HOST_SCK, HOST_CSn, HOST_COPI |
| `uo[0]` | HOST_CIPO |
| `ui[7:0]` | Engine inputs 0-7 (the host pins can be read too) |
| `uo[7:1]` | Engine outputs 1-7 |
| `uio[7:0]` | Engine pins 8-15, either direction |

SPI mode 0, MSB first, 16-bit words, SCK at most clk/8. While CSn is low the host
sends one command and then any number of data words:
`[15]` 1=write 0=read, `[14]` step the address after each word, `[8:0]` address.
A word counts only once all 16 bits have arrived, so a cut-short transfer
changes nothing.

## Instructions

16 bits: `[15:13] opcode | [12:8] side-set + delay | [7:0] operands`.
Each takes one tick, plus its delay `[n]`, plus any time spent stalled.

| Instruction | What it does |
|---|---|
| `jmp [cond,] label` | Conditions: `!x`, `x--`, `!y`, `y--`, `x!=y`, `pin`, `!osre` |
| `wait <0\|1> <pin\|gpio> <n>` | Stall until a pin has this level (`pin` counts from `in_base`) |
| `in <src>, <count>` | Shift bits into ISR |
| `out <dst>, <count>` | Shift bits out of OSR |
| `push [iffull] [block\|noblock]` | ISR to RX FIFO |
| `pull [ifempty] [block\|noblock]` | TX FIFO to OSR |
| `mov <dst>, [!\|::]<src>` | Copy, optionally inverted (`!`) or bit-reversed (`::`) |
| `set <dst>, <0..31>` | Set pins, pin directions, X or Y |
| `nop` | Does nothing (`mov y, y`) |

- `side <v>` changes up to 2 extra pins on an instruction's first tick, even if
  it stalls. Each side-set pin takes one bit from the delay field.
- Directives: `.program`, `.side_set <n> [pindirs]`, `.wrap_target`, `.wrap`.
- Opcode 6 (IRQ) and `wait` sources 2 and 3 are reserved.
- With autopull on, avoid explicit `pull`: it discards the word already loaded.

## Registers

16-bit registers, 9-bit address. `addr[8]=1` is global; otherwise `addr[7:6]`
is the engine.

| Global | Name | Contents |
|---|---|---|
| `0x100` | ENABLE | One bit per engine; one write can start several together |
| `0x101` | RESTART | Write 1s to restart engines (go to START, clear shift registers; keeps X, Y and FIFOs) |
| `0x102` | PIN_OUT | Write all output values |
| `0x103` | PIN_DIR | Write all directions, 1 = output |
| `0x104` | PIN_IN | Read synchronized inputs |
| `0x105` | ID | Reads `0x5045` |

| Per engine | Name | Contents |
|---|---|---|
| `0x00-0x1f` | IMEM | Program (write only) |
| `0x20` | START | First instruction |
| `0x21`, `0x22` | DIV_INT, DIV_FRAC | Clocks per tick = INT + FRAC/256 |
| `0x23` | WRAP | `[4:0]` bottom, `[12:8]` top |
| `0x24` | SHIFT | `[0]` out right, `[1]` in right, `[2]` autopull, `[3]` autopush, `[7:4]` pull and `[11:8]` push threshold (0 = 16) |
| `0x25` | BASES | First pin for `[3:0]` out, `[7:4]` set, `[11:8]` side, `[15:12]` in |
| `0x26` | COUNTS | `[4:0]` out, `[7:5]` set, `[9:8]` side pin count, `[10]` side drives directions, `[15:12]` jmp pin |
| `0x28` | TXDATA | Write to the TX FIFO |
| `0x29` | RXDATA | Read from the RX FIFO |
| `0x2a` | STATUS | `[0]` TX empty, `[1]` TX full, `[2]` RX empty, `[3]` RX full, `[4]` stalled, `[12:8]` PC |

## Design choices

- **SystemVerilog**, limited to what Yosys and Icarus support.
- **16-bit data** instead of the RP2040's 32, to save area.
- **One cycle per instruction, no pipeline**, so timing is easy to predict.
- **Flip-flop instruction store per engine**, so engines never compete for memory.
- **One clock.** The divider makes clock enables, not new clocks.
- A pin changes **two clocks** after its instruction: engine writes are registered
  as they enter the pin block, then again in the pin registers. Every pin has the
  same delay, so pins stay aligned with each other. Host writes to PIN_OUT and
  PIN_DIR take one clock. Inputs arrive two clocks late because of the
  synchronizers, whose second stage is copied once per engine.

## Running the checks

Everything runs in the IIC-OSIC-TOOLS image. From this folder:

```sh
run() { docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -e PDK=ihp-sg13cmos5l --entrypoint bash \
  -v "$PWD":/proj -w /proj hpretl/iic-osic-tools:latest -lc "$1"; }
run 'cd test/core && make'          # core tests and random programs vs the model
run 'cd test && make'               # chip tests on the RTL
run 'bash scripts/synth.sh'         # synthesis + timing at 3 corners, into build/
run 'cd test && make GATES=yes'     # chip tests on the synthesized gates
run 'bash scripts/lint.sh'          # strict Verilator lint
run 'python3 scripts/mutate.py'     # planted-bug check, about 4 minutes
```

| Test | Checks |
|---|---|
| `test_exact_cycles` | Delays, taken jumps and wrap take exactly the written ticks |
| `test_registers_and_branches` | MOV, IN, OUT, PUSH, PULL and most jump conditions |
| `test_fifo_backpressure` | No data lost or repeated when a FIFO fills or empties |
| `test_no_gap_between_words` | One bit per clock across queued words |
| `test_side_set_priority` | Side-set wins on a shared pin |
| `test_uart_tx_timing` | Every edge within 1 clock of ideal at 115200 baud |
| `test_uart_loopback` (core) | One engine sends 24 bytes to another at 1 Mbaud |
| `test_spi_with_target` | 12 bytes each way with an independent SPI target model |
| `test_random_lockstep` | Random programs; RTL and Python model agree on every clock |
| `test_mov_osr_beats_autopull` | MOV into OSR wins over a word autopulled on the same clock |
| `test_reset_and_id` (chip) | Safe pins after reset; the host link answers |
| `test_host_pins_and_abort` | Direct pin control, address stepping, cut-short writes |
| `test_uart_loopback` (chip) | UART between two engines, all through the host link |
| `test_reading_pops_once` | Burst reads return each word once; an aborted read loses nothing |
| `test_four_engines_at_once` | Two UARTs at different speeds, a receiver and SPI together |

Results: 10 of 10 core tests, and 5 of 5 chip tests on both the RTL and the gates.
Bugs planted on purpose are all caught: 9 of 9 in the core, and 10 of 10 in the
host link and top level (`scripts/mutate.py`).

## Size and speed

Whole chip, from Yosys and OpenSTA before place and route:

| | |
|---|---|
| Size | 21,882 cells, 0.382 mm², of which 3,732 flip-flops (2,048 are program memory) |
| Share of the 8x4 slot | about 31% by area; about 68% of the "1K cells per tile" guideline |
| Setup slack (slow / typical / fast corner) | +5.6 / +9.5 / +11.8 ns at 60 MHz; slowest path 10.7 ns |
| Hold slack | -0.04 ns typical, -0.11 ns fast. Expected before the clock tree exists; place and route adds buffers |

The timing reports 17 unconstrained endpoints. They are the first synchronizer
flip-flops behind the asynchronous input pins, which have no timing to check.

## Layout

Place and route runs on GitHub (`gds` workflow, about 3 hours). The layout checks
(DRC, LVS, antenna) passed on the first try. Timing at the slow corner (1.08 V,
125 °C), measured on the routed wires:

| Run | Change | Slow-corner setup | Result |
|---|---|---|---|
| 1 | Tiny Tapeout defaults | -2.0 ns, 12 paths | failed |
| 2 | Repair after global routing, timing-driven placement (`src/config.json`) | -2.5 ns, 5 paths | failed |
| 3 | Engine pin writes registered; synchronizer copied per engine | -0.08 ns, 3 paths (fastest clock 59.7 MHz) | failed |
| 4 | Setup repair margin 0.5 ns instead of 0.05 / 0.025 (`src/config.json`) | -0.08 ns, same 3 paths | failed |
| 5 | Timing repair works on all three corners (`RSZ_CORNERS` in `src/config.json`) | pending | |

Before routing, the tools estimated +7.6 ns of spare time. The late paths all ran
from an engine's program counter, through instruction fetch and decode, across
the 1.7 mm die to the shared pin registers, all in one clock. Registering the
pin writes splits that into a short path inside each engine and a wire that
starts at a flip-flop.

In runs 2 to 4, the repair step after global routing reported no setup problems.
In run 4 its corner settings were unset, so it used only the default, typical
corner, where it saw about 8.4 ns to spare. The 0.5 ns margin therefore changed
nothing: runs 3 and 4 gave the same layout results. Run 5 gives repair all three
corners. If 60 MHz still can't be met,
the fallback is a lower clock: all four layouts would have passed at 50 MHz.

## Next

1. Get place and route (`gds`), precheck and the post-layout gate test passing
2. I2C program (needs open-drain: drive low or release, through pin directions)
3. IRQ flags, so engines can synchronize with each other
4. Bit pipeline: CRC, bit stuffing, line coding, clock recovery
5. Host driver for the RP2350 on the demo board
