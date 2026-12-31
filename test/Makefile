# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(CURDIR)/../src
PROJECT_SOURCES = project.v host_port.v pads.v lane.v engine.v prog_mem.v fifo.v ticker.v trap_unit.v fault_unit.v fault_slot.v pin_map.v

# The number of lanes is written in one place only: src/project.v
LANES := $(shell sed -n 's/^ *localparam LANES *= *\([1-4]\).*/\1/p' $(SRC_DIR)/project.v)
COMPILE_ARGS += -DLANES=$(LANES)
export LANES

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(CURDIR)/gate_level_netlist.v

endif

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(CURDIR)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES ?= test_host,test_uart,test_spi,test_i2c,test_faults,test_together,test_more_protocols,test_lockstep,test_campaign,test_demo_board

# All random inputs come from this number. The same number gives the same test.
#   make                      the normal run, always the same
#   make TEST_SEED=1234       another run
#   make TEST_SEED=random     a new run every time (the number is printed)
#   make TEST_SCALE=10        10 times as many random rounds
#   make soak SEEDS="5 6 7"   many runs, stops at the first problem
TEST_SEED ?= 1
TEST_SCALE ?= 1
export TEST_SEED TEST_SCALE

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim

SEEDS ?= $(shell shuf -i 1-1000000000 -n 10)
.PHONY: soak
soak:
	@for s in $(SEEDS); do \
	  rm -f results.xml; \
	  $(MAKE) --no-print-directory TEST_SEED=$$s > soak.log 2>&1; \
	  if python -m cocotb_tools.check_results results.xml > /dev/null 2>&1; \
	  then echo "seed $$s: all tests pass"; \
	  else echo "seed $$s: PROBLEM, see test/soak.log"; exit 1; fi; \
	done
