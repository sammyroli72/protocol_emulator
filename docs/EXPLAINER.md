# What's going on in this project

A plain-language tour: what the chip does, how it's built, and how we check it
before it becomes real silicon. The README is the reference; this is the story.

## 1. The idea

Most chips that talk UART or SPI have that protocol built in as fixed hardware.
This chip has none built in. Instead it has four tiny processors, called
**engines**, made only for wiggling and reading pins with exact timing. A program
of a few instructions turns an engine into a UART transmitter, an SPI controller
or something new that nobody had planned when the chip was made.

The SPI controller is two instructions:

```
out pins, 1  side 0 [1]   ; put the next data bit on a pin, clock pin low, wait 1
in  pins, 1  side 1 [1]   ; read a bit from a pin, clock pin high, wait 1
```

This is the same idea as the RP2040's PIO block, made smaller (16-bit instead of
32-bit) to fit a Tiny Tapeout slot.

## 2. How a byte travels through the chip

Take UART: the host wants to send the letter `H` out of pin 4.

```
 RP2350 ──SPI──► host link ──► register bus ──► engine 0's TX FIFO
                                                     │
                                  OSR (shift register) ◄── pull
                                                     │ out pins, 1  (one bit per baud)
                                               pin block ──► uo_out[4] ──► wire
```

1. **Host link** (`pe_host_spi.sv`). The RP2350 sends 16-bit SPI words. The first
   one is a command ("write, address 0x28"), and the rest are data. The link turns
   them into simple register writes and reads inside the chip.
2. **FIFO** (`pe_fifo.sv`). A 4-word queue. The host can drop data in and leave,
   while the engine takes it out at the protocol's speed.
3. **Engine** (`pe_engine.sv`). The program pulls the word into its output shift
   register and shifts it out one bit at a time.
4. **Clock divider** (`pe_clkdiv.sv`). The chip runs at 60 MHz, but 115200 baud
   needs one bit every 520.8 clocks. The divider gives the engine a *tick* at
   exactly that average rate, fractions included, and the engine only steps on
   ticks.
5. **Pin block** (`pe_pins.sv`). Holds what each pin outputs and whether it is an
   output at all. Incoming signals pass through two flip-flops first (a
   *synchronizer*), because an outside signal can change at any moment, even in
   the middle of a clock edge.

Receiving is the same in reverse: pins, then the input shift register, then the
RX FIFO, which the host reads over SPI.

## 3. From code to chip: the steps

Hardware code (RTL, here SystemVerilog) describes circuits, not steps for a
processor. To become a chip it goes through these steps:

| Step | Tool | What happens | Where |
|---|---|---|---|
| Simulation | Icarus + cocotb | Run the RTL in software and check behavior with Python tests | `test/` |
| Reference model | Python | An independent second implementation, compared every clock | `tools/pe_model.py` |
| Lint | Verilator | Strict checks for suspicious code | `scripts/lint.sh` |
| Synthesis | Yosys | Turn RTL into real logic gates and flip-flops from the IHP library | `scripts/synth.sh` |
| Timing (STA) | OpenSTA | Check every path between flip-flops is fast enough | `scripts/synth.sh` |
| Gate-level sim | Icarus | Run the *same* chip tests on the gates from synthesis | `make GATES=yes` |
| Place and route | LibreLane, on GitHub | Place the gates on silicon, wire them, build the clock tree | `.github/workflows/gds.yaml` |

### Synthesis
Yosys reads the RTL and maps it onto the cells IHP actually makes (AND gates,
flip-flops, multiplexers). Our chip comes out at about 22,000 cells. Nearly half
the area is flip-flops, mostly the four 32-instruction program stores.

### Timing: setup and hold
Every flip-flop captures its input on the clock edge. Two things must hold:

- **Setup:** the signal must arrive *before* the next edge, with some margin. The
  slowest path takes 10.7 ns out of the 16.7 ns between edges (60 MHz) in
  synthesis, so there is 5.6 ns to spare at the worst corner (hot, low voltage).
  Real wires add a lot to that, as the next section shows.
- **Hold:** the signal must not change *too soon* after an edge. Synthesis shows
  small hold problems (-0.1 ns) where one flip-flop feeds the next directly, as in
  the synchronizers. That is normal at this stage: the estimate assumes a perfect
  clock and wires with no delay. During place and route the tools build the real
  clock tree and add small delay buffers where needed.

We check three **corners** (slow, typical, fast) because a chip's speed changes
with manufacturing, temperature and voltage. Setup is worst when the chip is slow,
and hold is worst when it is fast.

### What the first layouts taught us
Synthesis has no wires, so its timing is only an estimate. In the first layout,
one path went from engine 1's program counter, through reading and decoding the
instruction, across the 1.7 mm die to the shared pin registers. Real wires added
about 8 ns, and at the slow corner it arrived 2 ns late. Changing the layout
tool's settings didn't fix it, because the path was simply too long for one clock.

The fix is a common one: put a flip-flop where the long wire starts. Each
engine's pin writes are now registered before they cross the chip. The cost is
one extra clock before a pin changes, the same for every pin, so a protocol's
timing between pins is unchanged. Each engine also gets its own copy of the
input synchronizer's second stage, so one input signal no longer has to reach
all four engines.

### Constraints
`src/project.sdc` tells the timing tools what "fast enough" means: the clock
period, how much timing uncertainty to allow, and which inputs to ignore. All the
pins are *asynchronous* (unrelated to our clock) and go only into synchronizers,
so timing checks on them would mean nothing. That's why STA reports 17
"unconstrained endpoints": they are the first synchronizer stages, on purpose.

### Reset
Reset turns on immediately when `rst_n` goes low, but turns off only in step with
the clock, through two flip-flops in `project.sv`. Otherwise some flip-flops could
leave reset one clock before others, and the chip would start in a random state.

## 4. How do we know the tests are any good?

Passing tests only prove something if they would fail on a broken chip. So we
**plant bugs on purpose** (`scripts/mutate.py`): change one small thing, such as
reading the wrong bit or skipping an address, and confirm a test fails. That
script first runs once with no bug planted. If that clean run fails, the rest of
the results mean nothing, and this check caught a real problem in the script
itself.

| Check | Result |
|---|---|
| Core tests (engines, FIFOs, timing to the clock) | 10 of 10 pass |
| Random programs against the Python model, every clock | match on all ~7,900 clocks |
| Chip tests through the real pins (RTL) | 5 of 5 pass |
| Same chip tests on synthesized gates | 5 of 5 pass |
| Planted bugs in the host link and top level | 10 of 10 caught |
| Planted bugs in the core (earlier) | 9 of 9 caught |
| Strict lint | clean, with 6 explained waivers |
