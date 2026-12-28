#!/usr/bin/env bash
# Synthesize the chip on IHP CMOS5L cells and check timing before layout.
# Run inside the IIC-OSIC-TOOLS image. Results go to build/:
#   netlist.v   gate-level netlist (also copied to test/ for `make GATES=yes`)
#   area.txt    cells and area
#   timing.txt  slowest paths at the slow, typical and fast corners
# Wires have no delay yet and the clock tree is ideal, so this is optimistic.
set -euo pipefail
cd "$(dirname "$0")/.."
export PDK=ihp-sg13cmos5l
TOP=tt_um_sammyroli72_protocol_emulator
LIBS=$PDK_ROOT/$PDK/libs.ref/sg13cmos5l_stdcell/lib
mkdir -p build
SRC=$(sed -n 's/^    - "\(.*\.sv\)"/src\/\1/p' info.yaml | tr '\n' ' ')

for c in slow_1p08V_125C typ_1p20V_25C fast_1p32V_m40C; do
  zcat "$LIBS/sg13cmos5l_stdcell_$c.lib.gz" > "build/${c%%_*}.lib"
done
printf 'set_driving_cell sg13cmos5l_buf_4\nset_load 6 [all_outputs]\n' > build/abc.constr

yosys -q -l build/yosys.log -p "
  read_liberty -lib build/slow.lib
  read_verilog -sv $SRC
  synth -flatten -top $TOP
  dfflibmap -liberty build/slow.lib
  abc -D 14000 -constr build/abc.constr -liberty build/slow.lib
  setundef -zero
  opt_clean -purge
  check -assert
  tee -o build/area.txt stat -liberty build/typ.lib
  write_verilog -noattr build/netlist.v"
cp build/netlist.v test/gate_level_netlist.v

: > build/timing.txt
for c in slow typ fast; do
  cat > build/sta_$c.tcl <<TCL
read_liberty build/$c.lib
read_verilog build/netlist.v
link_design $TOP
read_sdc src/project.sdc
puts "== $c corner"
check_setup
report_checks -path_delay max -path_group clk -format full -fields {fanout slew} -digits 2
puts "setup slack: [format %.2f [get_property [lindex [find_timing_paths -path_delay max -path_group clk] 0] slack]] ns"
puts "hold slack: [format %.2f [get_property [lindex [find_timing_paths -path_delay min -path_group clk] 0] slack]] ns"
TCL
  OPENLANE_SDC_IDEAL_CLOCKS=1 sta -no_splash -exit build/sta_$c.tcl >> build/timing.txt 2>&1
done

grep -E ' cells$|Chip area|sequential' build/area.txt
grep -E '^==|slack:|rror|arning' build/timing.txt
