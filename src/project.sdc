# Timing constraints for place and route, and for sign-off.
# These replace LibreLane's defaults completely. The fallback values let the
# same file be used by scripts/synth.sh outside LibreLane.

proc setting {name fallback} {
    if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
    return $fallback
}

# 60 MHz, the clock the demo board provides
set period [setting CLOCK_PERIOD 16.667]
create_clock -name clk -period $period [get_ports clk]
set_clock_uncertainty [setting CLOCK_UNCERTAINTY_CONSTRAINT 0.25] [get_clocks clk]
set_clock_transition  [setting CLOCK_TRANSITION_CONSTRAINT 0.15]  [get_clocks clk]

# Every data input and the reset are unrelated to our clock and go only into
# synchronizers, so there is no arrival time to check
set async_in [get_ports {ui_in[*] uio_in[*] ena rst_n}]
set_input_delay 0 -clock [get_clocks clk] $async_in
set_false_path -from $async_in

# Outputs come straight from flip-flops. Leaving 20% of the period for the
# outside keeps those paths short, so pins stay closely aligned
set_output_delay [expr {$period * 0.2}] -clock [get_clocks clk] [all_outputs]

# Electrical limits and loads
set_max_fanout [setting MAX_FANOUT_CONSTRAINT 10] [current_design]
if {[setting MAX_TRANSITION_CONSTRAINT ""] ne ""} {
    set_max_transition $::env(MAX_TRANSITION_CONSTRAINT) [current_design]
}
if {[setting MAX_CAPACITANCE_CONSTRAINT ""] ne ""} {
    set_max_capacitance $::env(MAX_CAPACITANCE_CONSTRAINT) [current_design]
}
set drive [split [setting SYNTH_DRIVING_CELL sg13cmos5l_buf_4/X] "/"]
set_driving_cell -lib_cell [lindex $drive 0] -pin [lindex $drive 1] [all_inputs]
set_load [expr {[setting OUTPUT_CAP_LOAD 6] / 1000.0}] [all_outputs]

# 5% margin for variation across the chip
set derate [expr {[setting TIME_DERATING_CONSTRAINT 5] / 100.0}]
set_timing_derate -early [expr {1 - $derate}]
set_timing_derate -late  [expr {1 + $derate}]

# Real clock tree delays once the tree exists
if {[setting OPENLANE_SDC_IDEAL_CLOCKS 0]} {
    unset_propagated_clock [all_clocks]
} else {
    set_propagated_clock [all_clocks]
}
