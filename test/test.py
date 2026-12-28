# SPDX-License-Identifier: Apache-2.0
"""Whole-chip tests through the Tiny Tapeout pins only, so they run unchanged on
the RTL and on the gate-level netlist. The core has deeper tests in test/core."""

import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

from pasm import assemble
from pe_host import *

PROGRAMS = Path(__file__).resolve().parent.parent / "programs"
CLK_PS = 16_666
SCK, CSN, COPI = 1, 2, 4        # ui_in bits; uo_out[0] is CIPO


class Chip:
    def __init__(self, dut, sck_clocks=8):
        self.dut = dut
        self.half = sck_clocks * CLK_PS // 2
        self.host_pins = CSN
        self.pins = 0           # ui_in[7:3], driven by the outside world

    def drive(self):
        self.dut.ui_in.value = self.host_pins | self.pins

    async def start(self):
        d = self.dut
        d.ena.value, d.uio_in.value, d.rst_n.value = 1, 0, 0
        self.drive()
        cocotb.start_soon(Clock(d.clk, CLK_PS, unit="ps").start())
        await ClockCycles(d.clk, 5)
        await Timer(5_000, unit="ps")        # release reset off the clock edge
        d.rst_n.value = 1
        await ClockCycles(d.clk, 5)

    async def transfer(self, words, last_bits=16):
        """One CSn-low SPI transaction. Returns the words read back."""
        await Timer(3_333, unit="ps")        # no fixed relation to the chip clock
        self.host_pins = 0
        self.drive()
        await Timer(self.half, unit="ps")
        reply = []
        for n, word in enumerate(words):
            got = 0
            for bit in range(15, 15 - (last_bits if n == len(words) - 1 else 16), -1):
                self.host_pins = COPI if word >> bit & 1 else 0
                self.drive()
                await Timer(self.half, unit="ps")
                cipo = self.dut.uo_out.value[0]
                got = got << 1 | (int(cipo) if cipo.is_resolvable else 0)
                self.host_pins |= SCK
                self.drive()
                await Timer(self.half, unit="ps")
                self.host_pins &= ~SCK
            reply.append(got)
        self.drive()
        await Timer(self.half, unit="ps")
        self.host_pins = CSN
        self.drive()
        await Timer(self.half * 2, unit="ps")
        return reply[1:]

    async def write(self, addr, *values):
        await self.transfer([WRITE | STEP | addr, *values])

    async def read(self, addr):
        return (await self.transfer([addr, 0]))[0]

    async def setup(self, eng, program, **options):
        prog = assemble((PROGRAMS / f"{program}.pasm").read_text())
        code = prog.code + [0] * (32 - len(prog.code))
        await self.write(eng << 6, *code, *settings(prog, **options))

    async def run(self, mask):
        await self.write(RESTART, mask)
        await self.write(ENABLE, mask)

    async def push(self, eng, *values):
        """Write several words to one FIFO in a single transaction."""
        await self.transfer([WRITE | eng << 6 | TXDATA, *values])

    async def pop(self, eng, count):
        for _ in range(2000):
            if not await self.read(eng << 6 | STATUS) & RX_EMPTY:
                count -= 1
                yield await self.read(eng << 6 | RXDATA)
                if not count:
                    return
        raise AssertionError("RX FIFO stayed empty")


async def wire(dut, chip, source, to):
    """Connect uo_out[source] to ui_in[to] on the outside."""
    while True:
        await FallingEdge(dut.clk)
        level = int(dut.uo_out.value[source])
        chip.pins = chip.pins & ~(1 << to) | level << to
        chip.drive()


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_reset_and_id(dut):
    """Safe state after reset, and the host link answers."""
    chip = Chip(dut)
    await chip.start()
    assert dut.uio_oe.value == 0 and dut.uo_out.value == 0
    assert await chip.read(ID) == ID_VALUE
    for eng in range(4):
        assert await chip.read(eng << 6 | STATUS) == TX_EMPTY | RX_EMPTY


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_host_pins_and_abort(dut):
    """Direct pin control, stepping addresses, and a cut-short write."""
    chip = Chip(dut)
    await chip.start()
    await chip.write(PIN_OUT, 0xA5FE, 0x3C00)       # PIN_OUT, then PIN_DIR
    assert dut.uo_out.value == 0xFE and dut.uio_out.value == 0xA5
    assert dut.uio_oe.value == 0x3C
    dut.uio_in.value = 0x96
    await ClockCycles(dut.clk, 4)
    assert await chip.read(PIN_IN) >> 8 == 0x96
    await chip.transfer([WRITE | PIN_OUT, 0], last_bits=15)
    assert dut.uio_out.value == 0xA5, "an incomplete word must be ignored"


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_uart_loopback(dut):
    """Engine 0 sends on uo_out[4], engine 1 receives on ui_in[3], 1 Mbaud."""
    chip = Chip(dut)
    await chip.start()
    cocotb.start_soon(wire(dut, chip, 4, 3))
    await chip.write(PIN_OUT, 1 << 4)
    await chip.setup(0, "uart_tx", div=7.5, out=4, set_=4)
    await chip.setup(1, "uart_rx", div=7.5, in_=3)
    await chip.run(0b11)
    for text in (b"Hell", b"o!\x00\xff"):
        await chip.push(0, *text)
        assert bytes([v >> 8 async for v in chip.pop(1, 4)]) == text


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_reading_pops_once(dut):
    """Burst reads return each word once; an aborted read loses nothing."""
    chip = Chip(dut)
    await chip.start()
    cocotb.start_soon(wire(dut, chip, 1, 4))         # MOSI back to MISO
    await chip.setup(3, "spi_mode0", div=2, out=1, side=2, in_=4,
                     out_right=False, in_right=False, autopull=8, autopush=8)
    await chip.run(0b1000)
    data = [0x81, 0x42, 0x3C, 0xE7]
    await chip.push(3, *(b << 8 for b in data))
    await ClockCycles(dut.clk, 400)
    await chip.transfer([3 << 6 | RXDATA, 0], last_bits=15)
    assert await chip.transfer([3 << 6 | RXDATA, 0, 0]) == data[:2]
    assert await chip.transfer([3 << 6 | RXDATA, 0, 0]) == data[2:]
    assert await chip.read(3 << 6 | STATUS) & RX_EMPTY


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_four_engines_at_once(dut):
    """Two UART transmitters at different speeds, a receiver, and SPI together."""
    chip = Chip(dut, sck_clocks=9)
    await chip.start()
    cocotb.start_soon(wire(dut, chip, 4, 3))
    cocotb.start_soon(wire(dut, chip, 5, 5))
    await chip.write(PIN_OUT, 1 << 4 | 1 << 9)
    await chip.write(PIN_DIR, 1 << 9)
    await chip.setup(0, "uart_tx", div=7.5, out=4, set_=4)
    await chip.setup(1, "uart_rx", div=7.5, in_=3)
    await chip.setup(2, "uart_tx", div=5, out=9, set_=9)
    await chip.setup(3, "spi_mode0", div=3, out=5, side=6, in_=5,
                     out_right=False, in_right=False, autopull=8, autopush=8)
    await chip.run(0b1111)
    rng = random.Random(4)
    a, b, c = (bytes(rng.getrandbits(8) for _ in range(4)) for _ in range(3))

    async def listen():
        got = []
        for _ in b:
            while dut.uio_out.value[1] == 1:
                await FallingEdge(dut.clk)
            await ClockCycles(dut.clk, 20)
            value = 0
            for i in range(8):
                await ClockCycles(dut.clk, 40)
                value |= int(dut.uio_out.value[1]) << i
            await ClockCycles(dut.clk, 40)
            assert dut.uio_out.value[1] == 1, "missing stop bit"
            got.append(value)
        return bytes(got)

    listener = cocotb.start_soon(listen())
    await chip.push(0, *a)
    await chip.push(2, *b)
    await chip.push(3, *(v << 8 for v in c))
    assert bytes([v >> 8 async for v in chip.pop(1, 4)]) == a
    assert bytes([v async for v in chip.pop(3, 4)]) == c
    assert await listener == b
