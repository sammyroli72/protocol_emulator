# SPDX-License-Identifier: Apache-2.0
"""Cycle-accurate reference model of pe_core.

Written from the behaviour described in README.md, one plain step per clock, to
be compared with the RTL. Core.step() takes what the RTL sees just before a
clock edge and moves every register to its value just after it.
"""

M16 = 0xFFFF
FIFO_DEPTH = 4


def ones(n):
    return (1 << n) - 1


def rotate_left(value, n):
    return ((value << n) | (value >> (16 - n))) & M16


def reverse16(value):
    return int(f"{value:016b}"[::-1], 2)


class Engine:
    def __init__(self):
        self.imem = [0] * 32
        self.regs = {r: 0 for r in range(0x20, 0x27)}
        self.tx, self.rx = [], []
        self.pc = self.delay = self.x = self.y = self.osr = self.isr = 0
        self.osr_cnt, self.isr_cnt = 16, 0
        self.div_cnt = self.div_acc = 0

    # Settings, decoded from the raw registers
    def field(self, reg, low, width):
        return self.regs[reg] >> low & ones(width)

    def threshold(self, low):
        return self.field(0x24, low, 4) or 16

    def step(self, enable, restart, sync, write, pop):
        """write: None or (register, value). Returns pin writes (out_mask,
        out_value, dir_mask, dir_value)."""
        tx_before, rx_before = len(self.tx), len(self.rx)
        pins = [0, 0, 0, 0]

        tick = enable and not restart and self.div_cnt == 0
        self._step_divider(enable, restart, tick)

        if restart:
            self.pc, self.delay = self.field(0x20, 0, 5), 0
            self.isr = self.isr_cnt = 0
            self.osr_cnt = 16
        else:
            autopull = self.field(0x24, 2, 1)
            was_empty = self.osr_cnt >= self.threshold(4)
            loaded = False
            executed = None
            if tick and self.delay:
                self.delay -= 1
            elif tick:
                executed, loaded, pins = self._execute(sync, tx_before, rx_before)
            if autopull and enable and not loaded and tx_before:
                drained = executed == "out" and self.osr_cnt >= self.threshold(4)
                if drained or was_empty:
                    self.osr, self.osr_cnt = self.tx.pop(0), 0

        # Host side of the FIFOs, judged on the levels before this clock
        if pop and rx_before:
            self.rx.pop(0)
        if write:
            reg, value = write
            if reg < 0x20:
                self.imem[reg] = value
            elif reg in self.regs:
                self.regs[reg] = value
            elif reg == 0x28 and tx_before < FIFO_DEPTH:
                self.tx.append(value)
        return pins

    def _step_divider(self, enable, restart, tick):
        if restart:
            self.div_cnt = self.div_acc = 0
        elif tick:
            total = self.div_acc + self.field(0x22, 0, 8)
            self.div_acc = total & 0xFF
            self.div_cnt = max(self.regs[0x21], 1) - 1 + (total >> 8)
        elif enable:
            self.div_cnt -= 1

    def _execute(self, sync, tx_level, rx_level):
        """Try one instruction. Returns (name if completed, OSR was loaded, pins)."""
        word = self.imem[self.pc]
        op, field, arg = word >> 13, word >> 8 & 31, word & 0xFF
        loc, count = arg >> 5, (arg & 15) or 16
        out_right, in_right = self.field(0x24, 0, 1), self.field(0x24, 1, 1)
        autopull, autopush = self.field(0x24, 2, 1), self.field(0x24, 3, 1)
        osr_empty = self.osr_cnt >= self.threshold(4)
        in_pins = rotate_left(sync, (16 - self.field(0x25, 12, 4)) % 16)

        side_n = self.field(0x26, 8, 2)
        delay = field & ones(5 - side_n)
        side_mask = rotate_left(ones(side_n), self.field(0x25, 8, 4))
        side_value = rotate_left(field >> (5 - side_n), self.field(0x25, 8, 4))

        main = [0, 0, 0, 0]
        next_pc = self.regs[0x23] & 31 if self.pc == self.field(0x23, 8, 5) else (self.pc + 1) & 31
        loaded = False

        def read(source):
            return {0: in_pins, 1: self.x, 2: self.y, 6: self.isr, 7: self.osr}.get(source, 0)

        def drive(first, value, base, pin_count):
            mask = rotate_left(ones(min(pin_count, 16)), base)
            main[first], main[first + 1] = mask, rotate_left(value, base) & mask

        def finish_pins():
            """Merge in side-set, which wins over the main write."""
            at = 2 if self.field(0x26, 10, 1) else 0
            main[at + 1] = main[at + 1] & ~side_mask | side_value
            main[at] |= side_mask
            return main

        out_base, out_n = self.field(0x25, 0, 4), self.field(0x26, 0, 5)
        set_base, set_n = self.field(0x25, 4, 4), self.field(0x26, 5, 3)
        name = ("jmp", "wait", "in", "out", "fifo", "mov", "irq", "set")[op]

        if name == "jmp":
            taken = (True, self.x == 0, self.x != 0, self.y == 0, self.y != 0, self.x != self.y,
                     sync >> self.field(0x26, 12, 4) & 1, not osr_empty)[loc]
            if loc == 2:
                self.x = (self.x - 1) & M16
            if loc == 4:
                self.y = (self.y - 1) & M16
            if taken:
                next_pc = arg & 31
        elif name == "wait":
            source = arg >> 5 & 3
            if source < 2:
                level = (in_pins if source == 0 else sync) >> (arg & 15) & 1
                if level != arg >> 7:
                    return None, False, finish_pins()
        elif name == "in":
            bits = read(loc) & ones(count)
            if in_right:
                isr = self.isr >> count | bits << (16 - count)
            else:
                isr = (self.isr << count | bits) & M16
            total = min(self.isr_cnt + count, 16)
            if autopush and total >= self.threshold(8):
                if rx_level == FIFO_DEPTH:
                    return None, False, finish_pins()
                self.rx.append(isr)
                isr = total = 0
            self.isr, self.isr_cnt = isr, total
        elif name == "out":
            if autopull and osr_empty:
                return None, False, finish_pins()
            if out_right:
                bits, self.osr = self.osr & ones(count), self.osr >> count
            else:
                bits, self.osr = self.osr >> (16 - count), self.osr << count & M16
            self.osr_cnt = min(self.osr_cnt + count, 16)
            if loc == 0:
                drive(0, bits, out_base, out_n)
            elif loc == 1:
                self.x = bits
            elif loc == 2:
                self.y = bits
            elif loc == 4:
                drive(2, bits, out_base, out_n)
            elif loc == 5:
                next_pc = bits & 31
        elif name == "fifo":
            pull, conditional, block = arg >> 7, arg >> 6 & 1, arg >> 5 & 1
            if pull:
                loaded = True
                if not conditional or osr_empty:
                    if tx_level:
                        self.osr = self.tx.pop(0)
                    elif block:
                        return None, False, finish_pins()
                    else:
                        self.osr = self.x
                    self.osr_cnt = 0
            elif not conditional or self.isr_cnt >= self.threshold(8):
                if rx_level < FIFO_DEPTH:
                    self.rx.append(self.isr)
                elif block:
                    return None, False, finish_pins()
                self.isr = self.isr_cnt = 0
        elif name == "mov":
            value = read(arg & 7)
            mode = arg >> 3 & 3
            value = value ^ M16 if mode == 1 else reverse16(value) if mode == 2 else value
            if loc == 0:
                drive(0, value, out_base, out_n)
            elif loc == 1:
                self.x = value
            elif loc == 2:
                self.y = value
            elif loc == 5:
                next_pc = value & 31
            elif loc == 6:
                self.isr, self.isr_cnt = value, 0
            elif loc == 7:
                self.osr, self.osr_cnt, loaded = value, 0, True
        elif name == "set":
            value = arg & 31
            if loc == 0:
                drive(0, value, set_base, set_n)
            elif loc == 1:
                self.x = value
            elif loc == 2:
                self.y = value
            elif loc == 4:
                drive(2, value, set_base, set_n)

        self.pc, self.delay = next_pc, delay
        return name, loaded, finish_pins()


class Core:
    def __init__(self, n=4):
        self.eng = [Engine() for _ in range(n)]
        self.enable = 0
        self.pin_out = self.pin_oe = self.meta = self.sync = 0
        # Engine pin writes are registered in the pin block, one clock late
        self.pending = [(0, 0, 0, 0)] * n

    def step(self, pin_in, addr=0, we=False, re=False, wdata=0):
        glob, reg = addr >> 8, addr & 0x3F
        restart = wdata if we and glob and reg == 1 else 0
        out, oe = self.pin_out, self.pin_oe
        for om, ov, dm, dv in self.pending:
            out = out & ~om | ov & om
            oe = oe & ~dm | dv & dm
        for i, e in enumerate(self.eng):
            mine = not glob and addr >> 6 & 3 == i
            self.pending[i] = e.step(
                self.enable >> i & 1, restart >> i & 1, self.sync,
                (reg, wdata) if we and mine else None, re and mine and reg == 0x29)
        if we and glob:
            if reg == 0:
                self.enable = wdata & ones(len(self.eng))
            elif reg == 2:
                out = wdata
            elif reg == 3:
                oe = wdata
        self.pin_out, self.pin_oe = out, oe
        self.sync, self.meta = self.meta, pin_in
