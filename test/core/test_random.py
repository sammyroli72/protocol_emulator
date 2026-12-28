# SPDX-License-Identifier: Apache-2.0
"""Random programs, settings, pins and host traffic on all four engines, with
every engine register compared to the Python model on every clock.

SEED picks the first seed and ROUNDS how many random set-ups to run."""

import os
import random

import cocotb
from cocotb.triggers import FallingEdge, Timer

from pasm import assemble
from pe_host import TXDATA, settings
from pe_model import Core
from test_core import Host

SEED = int(os.environ.get("SEED", "1"))
ROUNDS = int(os.environ.get("ROUNDS", "12"))
CLOCKS = 500


def random_instruction(rng):
    word = rng.getrandbits(16)
    if rng.random() < 0.7:
        word &= ~0x0700                      # mostly short delays, so more runs
    if word >> 13 == 1 and rng.random() < 0.5:
        word = word & 0x1FFF | rng.choice((2, 3, 5, 7)) << 13   # fewer WAITs
    return word


def random_settings(rng):
    return {
        0x20: rng.getrandbits(5),
        0x21: rng.choice((0, 1, 1, 1, 2, 3)),
        0x22: rng.choice((0, 0, rng.getrandbits(8))),
        0x23: rng.getrandbits(5) << 8 | rng.getrandbits(5),
        0x24: rng.getrandbits(12),
        0x25: rng.getrandbits(16),
        0x26: rng.getrandbits(4) << 12 | rng.getrandbits(1) << 10
              | rng.randrange(3) << 8 | rng.getrandbits(3) << 5 | rng.randrange(17),
    }


class Lockstep:
    def __init__(self, dut):
        self.dut, self.model, self.clock = dut, Core(), 0
        self.seen, self.stalls = set(), 0
        self.rtl = [dut.dut.g_slot[i].u_slot for i in range(4)]

    async def cycle(self, addr=0, we=0, re=0, wdata=0, pins=0):
        """One clock: drive after a falling edge, compare after the next one."""
        d = self.dut
        d.addr.value, d.we.value, d.re.value = addr, we, re
        d.wdata.value, d.ext.value = wdata, pins
        for i, e in enumerate(self.model.eng):
            if self.model.enable >> i & 1 and not e.delay and not e.div_cnt:
                self.seen.add(e.imem[e.pc] & 0xE0E0)
        if re:
            await Timer(1, unit="ns")
            self.check_read(addr)
        self.model.step(pins, addr, we, re, wdata)
        await FallingEdge(d.clk)
        self.clock += 1
        self.compare()

    def check_read(self, addr):
        e = self.model.eng[addr >> 6 & 3]
        got = int(self.dut.rdata.value) if self.dut.rdata.value.is_resolvable else None
        if addr & 63 == 0x29 and e.rx:
            assert got == e.rx[0], f"clock {self.clock}: RXDATA {got} != {e.rx[0]}"
        if addr & 63 == 0x2A:
            level = (not e.tx) | (len(e.tx) == 4) << 1 | (not e.rx) << 2 | (len(e.rx) == 4) << 3
            assert got & 0x1F0F == e.pc << 8 | level, f"clock {self.clock}: STATUS {got:04x}"

    def compare(self):
        m, d = self.model, self.dut
        assert int(d.pin_out.value) == m.pin_out, f"clock {self.clock}: pin_out"
        assert int(d.pin_oe.value) == m.pin_oe, f"clock {self.clock}: pin_oe"
        for i, (e, s) in enumerate(zip(m.eng, self.rtl)):
            r = s.u_engine
            got = [int(v.value) for v in (r.pc, r.delay_cnt, r.x, r.y, r.osr, r.osr_cnt,
                                          r.isr, r.isr_cnt, s.u_div.cnt, s.u_div.acc)]
            want = [e.pc, e.delay, e.x, e.y, e.osr, e.osr_cnt,
                    e.isr, e.isr_cnt, e.div_cnt, e.div_acc]
            assert got == want, (
                f"clock {self.clock} engine {i}: [pc delay x y osr osr_cnt isr isr_cnt "
                f"div acc]\n rtl   {got}\n model {want}")


@cocotb.test()
async def test_random_lockstep(dut):
    await Host(dut).start()
    await FallingEdge(dut.clk)
    ls = Lockstep(dut)
    ls.model.sync = ls.model.meta = 0
    for seed in range(SEED, SEED + ROUNDS):
        rng = random.Random(seed)
        await ls.cycle(0x100, we=1, wdata=0)
        for eng in range(4):
            for a in range(32):
                await ls.cycle(eng << 6 | a, we=1, wdata=random_instruction(rng))
            for reg, value in random_settings(rng).items():
                await ls.cycle(eng << 6 | reg, we=1, wdata=value)
        await ls.cycle(0x101, we=1, wdata=15)
        await ls.cycle(0x100, we=1, wdata=15)
        pins, busy = 0, rng.choice((0.1, 0.5, 0.9))
        for _ in range(CLOCKS):
            if rng.random() < 0.3:
                pins = rng.getrandbits(16)
            eng, r = rng.randrange(4) << 6, rng.random()
            if r > busy:
                await ls.cycle(pins=pins)
            elif r < busy * 0.45:
                await ls.cycle(eng | 0x28, we=1, wdata=rng.getrandbits(16), pins=pins)
            elif r < busy * 0.9:
                await ls.cycle(eng | 0x29, re=1, pins=pins)
            elif r < busy * 0.96:
                await ls.cycle(eng | 0x2A, re=1, pins=pins)
            else:
                await ls.cycle(rng.choice((0x100, 0x101, 0x102, 0x103)), we=1,
                               wdata=rng.getrandbits(16) | rng.choice((0, 15)), pins=pins)
    dut._log.info(f"{ls.clock} clocks matched, {len(ls.seen)} of 64 opcode/operand groups ran")
    if ROUNDS >= 10:
        assert len(ls.seen) == 64


@cocotb.test()
async def test_mov_osr_beats_autopull(dut):
    """A word can arrive on the very clock that MOV writes OSR. MOV must win and
    the word must stay queued. Tries every arrival time around the MOV."""
    await Host(dut).start()
    await FallingEdge(dut.clk)
    ls = Lockstep(dut)
    prog = assemble("nop\n nop\n nop\n nop\n mov osr, ~null\n in osr, 16\n halt: jmp halt")
    for wait in range(10):
        await ls.cycle(0x100, we=1, wdata=0)
        for a, word in enumerate(prog.code):
            await ls.cycle(a, we=1, wdata=word)
        for a, value in enumerate(settings(prog, autopull=16)):
            await ls.cycle(0x20 + a, we=1, wdata=value)
        await ls.cycle(0x101, we=1, wdata=1)
        await ls.cycle(0x100, we=1, wdata=1)
        for _ in range(wait):
            await ls.cycle()
        await ls.cycle(TXDATA, we=1, wdata=0x1234)
        for _ in range(12):
            await ls.cycle()
        while ls.model.eng[0].tx:            # empty the FIFO for the next round
            ls.model.eng[0].tx.clear()
            dut.rst_n.value = 0
            await FallingEdge(dut.clk)
            dut.rst_n.value = 1
            ls.model = Core()
