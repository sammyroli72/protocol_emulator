# SPDX-License-Identifier: Apache-2.0
"""Tests for pe_core: load real programs through the host bus, watch the pins."""

import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

from pasm import assemble
from pe_host import *

PROGRAMS = Path(__file__).resolve().parents[2] / "programs"

def load_program(name):
    return assemble((PROGRAMS / f"{name}.pasm").read_text())


class Host:
    """Drives the register bus. Signals change on falling edges, so every
    access is stable around exactly one rising edge."""

    def __init__(self, dut):
        self.dut = dut

    async def start(self, loop=0, ext=0):
        d = self.dut
        d.rst_n.value = 0
        d.we.value = d.re.value = d.addr.value = d.wdata.value = 0
        d.loop.value, d.ext.value = loop, ext
        cocotb.start_soon(Clock(d.clk, 16_666, unit="ps").start())
        await ClockCycles(d.clk, 5)
        await FallingEdge(d.clk)
        d.rst_n.value = 1
        assert await self.read(ID) == 0x5045

    async def write(self, addr, value):
        d = self.dut
        await FallingEdge(d.clk)
        d.addr.value, d.wdata.value, d.we.value = addr, value, 1
        await FallingEdge(d.clk)
        d.we.value = 0

    async def read(self, addr):
        d = self.dut
        await FallingEdge(d.clk)
        d.addr.value, d.re.value = addr, 1
        await cocotb.triggers.Timer(1, unit="ns")
        value = int(d.rdata.value)
        await FallingEdge(d.clk)
        d.re.value = 0
        return value

    async def setup(self, eng, prog, **options):
        for i, word in enumerate(prog.code):
            await self.write(eng << 6 | i, word)
        for i, value in enumerate(settings(prog, **options)):
            await self.write(eng << 6 | START + i, value)

    async def run(self, mask):
        await self.write(RESTART, mask)
        await self.write(ENABLE, mask)

    async def push(self, eng, value):
        while await self.read((eng << 6) + STATUS) & TX_FULL:
            pass
        await self.write((eng << 6) + TXDATA, value)

    async def pop(self, eng, timeout=20_000):
        for _ in range(timeout):
            if not await self.read((eng << 6) + STATUS) & RX_EMPTY:
                return await self.read((eng << 6) + RXDATA)
        raise AssertionError("RX FIFO stayed empty")


def out_pin(dut, pin):
    return int(dut.pin_out.value) >> pin & 1


async def record_edges(dut, pin, count):
    """Clock numbers of the next `count` changes on an output pin."""
    edges, last, cycle = [], out_pin(dut, pin), 0
    while len(edges) < count:
        await FallingEdge(dut.clk)
        cycle += 1
        if out_pin(dut, pin) != last:
            last ^= 1
            edges.append(cycle)
    return edges


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_exact_cycles(dut):
    """Delays, SET, taken JMPs and wrap each take exactly the written ticks."""
    host = Host(dut)
    await host.start()
    prog = assemble("""
        .wrap_target
            set pins, 1 [4]
            set pins, 0
            jmp next [2]
            nop
        next:
            nop
        .wrap
    """)
    await host.setup(0, prog, set_=3)
    task = cocotb.start_soon(record_edges(dut, 3, 9))
    await host.run(1)
    e = await task
    gaps = [b - a for a, b in zip(e, e[1:])]
    assert gaps == [5, 5] * 4, gaps      # high 5; low 1 + 3 + 1


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_registers_and_branches(dut):
    """MOV, IN, OUT, PUSH, PULL and each JMP condition, checked via the FIFOs."""
    host = Host(dut)
    await host.start(ext=0xA5C3)
    prog = assemble("""
            pull block
            mov x, osr
            mov isr, !x
            push block          ; ~a
            mov isr, ::x
            push block          ; bits of a reversed
            out y, 4
            in y, 4
            in osr, 12
            push block          ; a: low nibble in first, then the rest
            mov isr, pins
            push block          ; pins rotated by in_base
            set x, 3
            set y, 0
        loop:
            jmp x--, loop       ; leaves x = 0xffff
            jmp !y, y_zero
            jmp bad
        y_zero:
            jmp x!=y, differ
            jmp bad
        differ:
            jmp pin, pin_high
            jmp bad
        pin_high:
            mov isr, x
            push block
        halt:
            jmp halt
        bad:
            set x, 21
            jmp pin_high
    """)
    await host.setup(0, prog, in_=4, jmp=15)
    await host.run(1)
    a = 0x1234
    await host.push(0, a)
    assert await host.pop(0) == a ^ 0xFFFF
    assert await host.pop(0) == int(f"{a:016b}"[::-1], 2)
    assert await host.pop(0) == a
    assert await host.pop(0) == 0x3A5C
    assert await host.pop(0) == 0xFFFF


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_fifo_backpressure(dut):
    """Autopull/autopush lose and duplicate nothing while either side stalls."""
    host = Host(dut)
    await host.start()
    prog = assemble("out x, 16\n in x, 16")
    await host.setup(0, prog, autopull=16, autopush=16)
    await host.run(1)
    rng = random.Random(1)
    data = [rng.getrandbits(16) for _ in range(60)]

    # 6 words exceed one FIFO, so words are always queued on both sides
    for start in range(0, len(data), 6):
        chunk = data[start:start + 6]
        for word in chunk:
            await host.push(0, word)
        await ClockCycles(dut.clk, rng.randrange(40))
        got = [await host.pop(0) for _ in chunk]
        assert got == chunk
    assert await host.read(STATUS) & RX_EMPTY


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_uart_tx_timing(dut):
    """0x55 toggles every bit. At 115200 baud from 60 MHz each bit averages
    520.8 clocks; the fractional divider keeps every edge within 1 clock."""
    host = Host(dut)
    await host.start()
    await host.write(PIN_OUT, 1 << 4)
    div = round(60e6 / 115200 / 8 * 256) / 256
    await host.setup(0, load_program("uart_tx"), div=div, out=4, set_=4)
    await host.run(1)
    task = cocotb.start_soon(record_edges(dut, 4, 10))
    await host.push(0, 0x55)
    e = await task
    for i, edge in enumerate(e):
        assert abs((edge - e[0]) - i * 8 * div) <= 1, (i, e)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_uart_loopback(dut):
    """Engine 0 sends, engine 1 receives, over one pin at 1 Mbaud."""
    host = Host(dut)
    await host.start(loop=1 << 4)
    await host.write(PIN_OUT, 1 << 4)
    await host.setup(0, load_program("uart_tx"), div=7.5, out=4, set_=4)
    await host.setup(1, load_program("uart_rx"), div=7.5, in_=4)
    await host.run(0b11)
    rng = random.Random(2)
    data = [0x00, 0xFF, 0x55, 0xAA] + [rng.getrandbits(8) for _ in range(20)]
    for start in range(0, len(data), 4):
        chunk = data[start:start + 4]
        for byte in chunk:
            await host.push(0, byte)
        assert [await host.pop(1) >> 8 for _ in chunk] == chunk


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_spi_with_target(dut):
    """Mode 0 controller against an independent model of an SPI target."""
    MOSI, MISO, SCK = 1, 2, 0
    host = Host(dut)
    await host.start()
    await host.setup(2, load_program("spi_mode0"), div=2, out=MOSI, in_=MISO, side=SCK,
                     out_right=False, in_right=False, autopull=8, autopush=8)
    rng = random.Random(3)
    sent = [rng.getrandbits(8) for _ in range(12)]
    replies = [rng.getrandbits(8) for _ in range(12)]
    seen = []

    async def target():
        for reply in replies:
            value = 0
            for bit in range(7, -1, -1):
                dut.ext.value = (reply >> bit & 1) << MISO
                while not out_pin(dut, SCK):
                    await FallingEdge(dut.clk)
                value = value << 1 | out_pin(dut, MOSI)
                while out_pin(dut, SCK):
                    await FallingEdge(dut.clk)
            seen.append(value)

    cocotb.start_soon(target())
    await host.run(0b100)
    for start in range(0, len(sent), 4):
        for byte in sent[start:start + 4]:
            await host.push(2, byte << 8)
        got = [await host.pop(2) for _ in range(4)]
        assert got == replies[start:start + 4]
    await ClockCycles(dut.clk, 20)
    assert seen == sent
    assert out_pin(dut, SCK) == 0        # idles with the clock low


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_no_gap_between_words(dut):
    """One bit per clock across queued words: refilling OSR costs no cycles."""
    host = Host(dut)
    await host.start()
    await host.setup(0, assemble("out pins, 1"), out=1, autopull=16)
    for _ in range(3):
        await host.push(0, 0x5555)          # 1,0,1,0,... toggles on every bit
    task = cocotb.start_soon(record_edges(dut, 1, 48))
    await host.run(1)
    e = await task
    gaps = [b - a for a, b in zip(e, e[1:])]
    assert gaps == [1] * 47, gaps


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def test_side_set_priority(dut):
    """Side-set wins over SET on the same pin; SET still drives its other pin."""
    host = Host(dut)
    await host.start()
    prog = assemble(".side_set 1\n set pins, 2 side 1\n halt: jmp halt side 1")
    await host.setup(0, prog, set_=5, set_n=2, side=5)
    await host.run(1)
    await FallingEdge(dut.clk)
    await FallingEdge(dut.clk)      # engine pin writes reach the pins a clock later
    assert int(dut.pin_out.value) == 0b11 << 5
