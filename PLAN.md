# Protocol Emulator ASIC: Project Plan

Jane Street / Tiny Tapeout competition. Deadline: **Jan 18, 2027, 11:59pm AoE**.
Target: IHP 130nm CMOS5L, 8x4 tiles (~1 mm², ~32K cells), 24 I/O pins, ~60 MHz clock.

**Pitch:** PIO-style engines for cycle-exact timing, plus a programmable
bit-processing pipeline (CRC, bit stuffing, line coding, clock recovery) so the
chip does the protocol work itself, not just the wiggling.

---

## 1. Hardware (RTL)

| # | Block | What it does | Needed for |
|---|---|---|---|
| H1 | `tt_um_*` top | Tiny Tapeout wrapper: pins, clock, reset | Everything |
| H2 | Host interface | SPI target to the RP2350: load programs, read/write FIFOs, config | Everything |
| H3 | Config / register file | Clock dividers, pin mappings, enables, pipeline settings | Everything |
| H4 | Engine (x4) | PC, decoder, delay counter, X/Y, OSR/ISR, side-set, wrap, autopull/autopush | Everything |
| H5 | Instruction store | 32 x 16-bit per engine (flops), or shared with multiple read ports | Everything |
| H6 | TX/RX FIFOs | 4-deep per engine per direction, joinable | Everything |
| H7 | Clock divider | Per-engine tick enable, integer + fraction | UART baud rates, I2C |
| H8 | Pin block | 2-FF synchronizers (bypassable), output enable, open-drain mode, pin mapping | I2C, all inputs |
| H9 | IRQ flags | Engines signal and wait on each other | Multi-engine protocols |
| H10 | CRC unit | Configurable polynomial, width, init, reflect | USB, Ethernet, CAN |
| H11 | Bit stuffer / unstuffer | Insert or remove a bit after N equal bits | USB, CAN |
| H12 | Line coder / decoder | NRZ, NRZI, Manchester | USB, Ethernet |
| H13 | Clock recovery | Edge-tracking sampler (digital PLL) on input | USB RX, Ethernet RX |
| H14 | SRAM (optional) | IHP macro for deeper FIFOs or a program library | Stretch |

**Pin budget:** the host interface takes ~4 pins (SCLK, CS, MOSI, MISO),
leaving ~20 for protocols. Decide the exact map in stage 0.

**Rough area guess** (replace with synthesis numbers in stage 1):

| Part | Cells (guess) |
|---|---|
| 4 engines incl. instruction stores and FIFOs | 12–16K |
| Bit pipeline (H10–H13) | 2–3K |
| Host, config, pins, misc | 2–3K |
| **Total** | **~16–22K of ~32K** (keep ≥30% for routing and clock tree) |

---

## 2. Software

| # | Item | What it does |
|---|---|---|
| S1 | ISA spec | Instruction encoding, cycle timing, every config register |
| S2 | Assembler (Python) | `.pio`-like source to binary/hex; labels, `.side_set`, `.wrap`, delays |
| S3 | Golden model (Python) | Cycle-accurate simulator of the engines; the reference for verification |
| S4 | Host driver (RP2350) | MicroPython/C library: reset, load program, configure, push/pull FIFOs |
| S5 | Example programs | One per protocol, controller and target roles where possible |
| S6 | Demo scripts | Run a real protocol against a real device on the demo board |

**Example programs, by priority:**

1. Must: UART TX/RX; SPI modes 0–3 (controller, then target); I2C 100/400 kHz controller
2. Should: I2C target, JTAG, SWD, PS/2, WS2812 LEDs
3. Stretch: low-speed USB (1.5 Mbit/s), CAN, 10BASE-T TX (then RX)

---

## 3. Verification

| # | Item | Tool |
|---|---|---|
| V1 | Unit tests per block (FIFO, divider, CRC, stuffer, coder) | cocotb + Icarus/Verilator |
| V2 | ISA tests: one per instruction, check exact cycle counts | cocotb |
| V3 | Random programs, RTL vs golden model in lockstep | cocotb + S3 |
| V4 | Formal properties: FIFO safety, no lost data, delay timing | SymbiYosys |
| V5 | End-to-end protocol tests against independent bus models | cocotb (cocotbext packages where available) |
| V6 | "New protocol after freeze" test: a protocol written after RTL freeze | cocotb |
| V7 | Gate-level simulation of the hardened netlist | Icarus + post-PnR netlist |
| V8 | FPGA prototype (optional) | Any FPGA board |

---

## 4. Physical design

1. Harden a trivial design end to end in stage 0 to prove the flow works.
2. Synthesize each block early and record cell counts.
3. Decide flops vs SRAM for instruction stores based on real numbers.
4. Full place-and-route at 8x4; close timing at 60 MHz with margin.
5. Tiny Tapeout precheck clean; GDS from the GitHub Action (or local hardening).

---

## 5. Documentation and submission

- `docs/info.md` (Tiny Tapeout datasheet page): pinout, how to use
- Architecture document with block diagrams
- ISA reference
- Verification write-up, including how AI tools were used
- Per-protocol example walkthroughs
- External parts needed (pull-ups, transceivers on a Pmod)
- Optional: demo video
- Public repo link submitted via Jane Street's form

---

## 6. Stages and schedule

| Stage | Dates | Goals | Done when |
|---|---|---|---|
| 0. Setup | Dec 21–23 | Template repo, tools, sign-up form, pin map, ISA spec v0, harden a dummy design | Dummy design passes precheck |
| 1. One engine | Dec 24–31 | H4, H5, H7, basic H8; S2 + S3; UART TX/RX | UART loopback passes in sim; area measured |
| 2. Full system | Jan 1–6 | 4 engines, H6, H2, H3, H9, open-drain; host driver; SPI, I2C | Host loads a program over SPI and runs I2C in sim |
| 3. Bit pipeline | Jan 7–12 | H10–H13; USB low-speed; extra protocols; V3, V4 | USB packet TX/RX passes in sim |
| 4. Freeze and harden | Jan 13–16 | RTL freeze, timing closure, gate-level sim, precheck | Clean GDS + precheck, GLS passes |
| 5. Write-up | Jan 16–18 | Docs, cleanup, submission | Submitted with ≥1 day buffer |

Verification (V1–V3) runs continuously from stage 1, not just at the end.

---

## 7. Decisions to make early

1. Register width: 32-bit like PIO, or 16-bit to save area?
2. Instruction store: per-engine flops, or shared with multiple read ports?
3. Host interface: SPI or a parallel bus? (Pin count vs. speed)
4. HDL: Verilog, SystemVerilog subset, Amaranth, or Hardcaml?
5. Number of engines: 4, or fewer with a richer bit pipeline?

## 8. Risks

| Risk | Mitigation |
|---|---|
| Doesn't fit 8x4 or fails routing | Synthesize in week 1; keep blocks parameterized (engine count, depths) |
| Misses timing at 60 MHz | Single-cycle path is short; check after every big change |
| USB/Ethernet take too long | Stretch only; core protocols are complete by stage 2 |
| Holiday time crunch | Stage 5 has buffer; cut stretch goals before cutting verification |
| RTL/model mismatch found late | Lockstep random testing from stage 1 |
