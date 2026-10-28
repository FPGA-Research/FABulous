MAX_BITBYTES=16384
FAB_PROJ_ROOT=..
BUILD_DIR=build
YOSYS?=$(or $(FAB_YOSYS_PATH),yosys)
NEXTPNR?=$(or $(FAB_NEXTPNR_PATH),nextpnr-generic)
DESIGN=sequential_16bit_en
TESTBENCH=${DESIGN}_tb
TOP_WRAPPER=top_wrapper

FABRIC_FILES_DIR=${BUILD_DIR}/fabric_files
USER_DESIGN_DIR=${FAB_PROJ_ROOT}/user_design
USER_DESIGN_VERILOG=${USER_DESIGN_DIR}/${DESIGN}.v
TOP_WRAPPER_VERILOG=${USER_DESIGN_DIR}/${TOP_WRAPPER}.v
WAVEFORM_TYPE=fst

VVP_ARGS=+output_waveform=${BUILD_DIR}/${DESIGN}.${WAVEFORM_TYPE}
VVP_ARGS+=+bitstream_hex=${BUILD_DIR}/${DESIGN}.hex
ifeq ($(WAVEFORM_TYPE),fst)
    VVP_ARGS+=-fst
endif

#only add if custom_prims.v exists
ifneq ($(wildcard ${USER_DESIGN_DIR}/custom_prims.v),)
		CUSTOM_PRIMS=-extra-plib ${USER_DESIGN_DIR}/custom_prims.v
endif

# TODO(3.0): drop Yosys <= 0.66 support and pass the library options
# unconditionally. Yosys before the synth_fabulous rework bundles its own
# FABulous library, rejects these options and inserts pads only with -iopad.
YOSYS_LIB_DIR=${FAB_PROJ_ROOT}/yosys
SYNTH_LIB_OPTS=-extra-plib ${YOSYS_LIB_DIR}/primitives/prims.v \
    -cells-map ${YOSYS_LIB_DIR}/techmap/cells_map.v \
    -arith-map ${YOSYS_LIB_DIR}/techmap/arith_map.v \
    -extra-map ${YOSYS_LIB_DIR}/techmap/ff_map.v \
    -extra-map ${YOSYS_LIB_DIR}/techmap/latches_map.v \
    -extra-map ${YOSYS_LIB_DIR}/techmap/io_map.v \
    -extra-mlibmap ${YOSYS_LIB_DIR}/memlib/ram_regfile.txt \
    -extra-map ${YOSYS_LIB_DIR}/techmap/regfile_map.v \
    -ff \$$_DFF_P_ 0 -ff \$$_DLATCH_?_ x -latches warn
checked_yosys_probe=$(if $(findstring FAB_YOSYS_PROBE_FAILED,$1),$(error ${YOSYS} -p "help synth_fabulous" failed),$1)
# Recursively expanded, so only run_yosys starts Yosys.
SYNTH_LIB_ARGS=$(call checked_yosys_probe,$(shell \
    if ! help=$$(${YOSYS} -p "help synth_fabulous"); then echo FAB_YOSYS_PROBE_FAILED; \
    elif printf '%s\n' "$$help" | grep -q -- -cells-map; then printf '%s\n' '${SYNTH_LIB_OPTS}'; \
    else echo "WARNING: Yosys 0.66 and older is deprecated; support ends in FABulous 3.0." >&2; echo -iopad; fi))

.PHONY: all run_FABulous_demo full build_test_design run_simulation_emulation mkdir_build clean FAB_sim build_demo_fabric

sim: build_test_design run_simulation clean

FAB_sim: build_demo_fabric build_test_design run_simulation clean

full_sim: run_FABulous_demo build_test_design run_simulation_emulation clean

build_test_design: run_yosys run_nextpnr run_bitgen copy_files

run_simulation_emulation: run_emulation run_simulation

run_FABulous_demo:
	# Runs FABulous, generates the default fabric and generates a bitstream from the default user_design.
	# Create build folders, since FABulous removes them after it runs its simulation.
	FABulous -p ${FAB_PROJ_ROOT} script --type fabulous ${FAB_PROJ_ROOT}/FABulous.tcl
	mkdir -p ${BUILD_DIR}
	mkdir -p ${FABRIC_FILES_DIR}
	mv -f ${DESIGN}.hex ${BUILD_DIR}/
	mv -f ${DESIGN}.fst ${BUILD_DIR}/
	cp -fu ${USER_DESIGN_DIR}/* ${BUILD_DIR}

build_demo_fabric: mkdir_build
	# Builds the default fabric
	FABulous -p ${FAB_PROJ_ROOT} script --type tcl ./build_fabulous_fabric.tcl

run_yosys: mkdir_build
	${YOSYS} -p "synth_fabulous -top ${TOP_WRAPPER} -json ${BUILD_DIR}/${DESIGN}.json ${SYNTH_LIB_ARGS} ${CUSTOM_PRIMS}" ${USER_DESIGN_VERILOG} ${TOP_WRAPPER_VERILOG}

run_nextpnr: mkdir_build
	FAB_ROOT=${FAB_PROJ_ROOT} ${NEXTPNR} --uarch fabulous --json ${BUILD_DIR}/${DESIGN}.json -o fasm=${BUILD_DIR}/${DESIGN}.fasm

run_bitgen: mkdir_build
	bit_gen -genBitstream ${BUILD_DIR}/${DESIGN}.fasm ${FAB_PROJ_ROOT}/.FABulous/bitStreamSpec.bin ${BUILD_DIR}/${DESIGN}.bin
	python3 makehex.py ${BUILD_DIR}/${DESIGN}.bin ${MAX_BITBYTES} ${BUILD_DIR}/${DESIGN}.hex

copy_files: mkdir_build
	find ${FAB_PROJ_ROOT}/Tile/ -name '*.v' -type f -exec cp {} ${FABRIC_FILES_DIR}/ \;
	find ${FAB_PROJ_ROOT}/Fabric/ -name '*.v' -type f -exec cp {} ${FABRIC_FILES_DIR}/ \;

mkdir_build:
	mkdir -p ${BUILD_DIR}
	mkdir -p ${FABRIC_FILES_DIR}

run_simulation:
	iverilog -g2012 -s ${TESTBENCH} -o ${BUILD_DIR}/${DESIGN}.vvp ${FABRIC_FILES_DIR}/* ${USER_DESIGN_VERILOG} ${TESTBENCH}.v
	vvp ${BUILD_DIR}/${DESIGN}.vvp ${VVP_ARGS}

run_emulation:
	iverilog -g2012 -D EMULATION -s ${TESTBENCH} -o ${BUILD_DIR}/${DESIGN}.vvp ${BUILD_DIR}/${DESIGN}.vh ${FABRIC_FILES_DIR}/* ${USER_DESIGN_VERILOG} ${TESTBENCH}.v
	vvp ${BUILD_DIR}/${DESIGN}.vvp ${VVP_ARGS}

run_GTKWave:
	gtkwave ${BUILD_DIR}/${DESIGN}.${WAVEFORM_TYPE}

clean:
	rm -rf ${BUILD_DIR}
