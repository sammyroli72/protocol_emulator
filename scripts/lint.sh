#!/usr/bin/env bash
# Strict Verilator lint of the whole chip. Waivers, each explained, are in lint.vlt.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC=$(sed -n 's/^    - "\(.*\.sv\)"/src\/\1/p' info.yaml | tr '\n' ' ')
verilator --lint-only -Wall --top-module tt_um_sammyroli72_protocol_emulator scripts/lint.vlt $SRC
echo "lint clean"
