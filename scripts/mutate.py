#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Planted-bug check ("mutation testing") for the chip-level tests.

Each mutant changes one piece of text in one source file. The chip tests run on
every mutant, in a copy of src/, so the real sources are never touched. A mutant
the tests miss ("survived") shows a gap in the tests, unless the change makes
no visible difference, which is then noted next to it.

Run inside the IIC-OSIC-TOOLS image:  python3 scripts/mutate.py [-j 4]
"""

import argparse
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (file, original text, mutated text, what the bug does)
MUTANTS = [
    ("pe_host_spi.sv", "word_done = rise && (bit_cnt == 4'd15)",
     "word_done = rise && (bit_cnt == 4'd14)", "words end one bit early"),
    ("pe_host_spi.sv", "addr <= addr + 9'd1", "addr <= addr + 9'd2",
     "burst skips every other address"),
    ("pe_host_spi.sv", "re    <= !is_write;", "re    <= 1'b0;",
     "reads never pop the RX FIFO"),
    ("pe_host_spi.sv", "cipo  <= tx_sh[15];", "cipo  <= tx_sh[14];",
     "read data shifted by one bit"),
    ("pe_host_spi.sv", "        have_cmd <= 1'b0;\n        tx_sh",
     "        tx_sh", "command carries over to the next transaction"),
    ("pe_host_spi.sv", "if (load) tx_sh <= is_write ? 16'd0 : rdata;",
     "if (advance) tx_sh <= is_write ? 16'd0 : rdata;",
     "read data loaded before the address steps"),
    ("pe_host_spi.sv", "wire rise     = selected &&  sck_s[1] && !sck_s[2];",
     "wire rise     = selected && !sck_s[1] &&  sck_s[2];",
     "samples COPI on the wrong SCK edge"),
    ("project.sv", "assign uio_oe  = pin_oe[15:8];", "assign uio_oe  = pin_oe[7:0];",
     "wrong direction bits on uio"),
    ("project.sv", "assign uo_out  = {pin_out[7:1], cipo};",
     "assign uo_out  = {pin_out[6:0], cipo};", "uo_out shifted by one pin"),
    ("project.sv", ".pin_in({uio_in, ui_in})", ".pin_in({ui_in, uio_in})",
     "input pin halves swapped"),
]


def run(i, mutant):
    name, old, new, what = mutant
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        shutil.copytree(ROOT / "src", tmp / "src")
        shutil.copytree(ROOT / "test", tmp / "test",
                        ignore=shutil.ignore_patterns("sim_build", "*.fst", "results.xml"))
        shutil.copytree(ROOT / "tools", tmp / "tools")
        shutil.copytree(ROOT / "programs", tmp / "programs")
        if name:
            path = tmp / "src" / name
            text = path.read_text()
            assert text.count(old) == 1, f"mutant {i}: text not found once in {name}"
            path.write_text(text.replace(old, new))
        # The Makefile finds sources through $(PWD), so it must name the copy
        env = dict(os.environ, PWD=str(tmp / "test"))
        r = subprocess.run(["make", "-s"], cwd=tmp / "test", env=env,
                           capture_output=True, text=True)
        log = r.stdout + r.stderr
        if "TESTS=" not in log:            # did not compile or did not run
            return i, name, what, "BROKEN", log[-400:]
        failing = [ln.split()[1].removeprefix("test.") for ln in log.splitlines()
                   if ln.strip().startswith("** test.") and " FAIL " in ln]
        return i, name, what, "caught" if failing else "SURVIVED", ", ".join(failing)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", type=int, default=4)
    args = ap.parse_args()
    # Entry 0 plants nothing: it must pass, or every "caught" would mean nothing
    jobs = list(enumerate([("", "", "", "no bug (control)")] + MUTANTS))
    with ThreadPoolExecutor(args.j) as pool:
        results = sorted(pool.map(lambda m: run(*m), jobs))
    if results[0][3] == "SURVIVED":        # for the control, no failure is a pass
        results[0] = (*results[0][:3], "passed", results[0][4])
    for i, name, what, verdict, detail in results:
        print(f"{i:2}  {verdict:8}  {name or '-':15} {what:45} {detail}")
    control, bugs = results[0], results[1:]
    if control[3] != "passed":
        raise SystemExit("control run did not pass; results are not meaningful")
    caught = sum(r[3] == "caught" for r in bugs)
    print(f"{caught} of {len(bugs)} planted bugs caught")
    raise SystemExit(0 if caught == len(bugs) else 1)


if __name__ == "__main__":
    main()
