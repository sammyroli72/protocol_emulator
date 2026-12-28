SIM = icarus
TOPLEVEL_LANG = verilog
WAVES = 0
SRC = $(PWD)/../../src
VERILOG_SOURCES = $(SRC)/pe_pkg.sv $(SRC)/pe_fifo.sv $(SRC)/pe_clkdiv.sv \
                  $(SRC)/pe_pins.sv $(SRC)/pe_engine.sv $(SRC)/pe_slot.sv \
                  $(SRC)/pe_core.sv $(PWD)/tb.sv
COMPILE_ARGS = -g2012
PLUSARGS = -fst
TOPLEVEL = tb
COCOTB_TEST_MODULES ?= test_core,test_random
export PYTHONPATH := $(PWD)/../../tools:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
