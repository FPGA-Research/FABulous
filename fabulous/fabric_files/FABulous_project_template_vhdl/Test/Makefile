MAX_BITBYTES=16384
FAB_PROJ_ROOT=..
BUILD_DIR=build
YOSYS?=$(or $(FAB_YOSYS_PATH),yosys)
NEXTPNR?=$(or $(FAB_NEXTPNR_PATH),nextpnr-generic)

.PHONY: mkdir_build run_GTKWave clean run_simulation
DESIGN=sequential_16bit_en
TESTBENCH=${DESIGN}_tb
TOP_WRAPPER=top_wrapper

USER_DESIGN_DIR=${FAB_PROJ_ROOT}/user_design
USER_DESIGN_VHDL=${USER_DESIGN_DIR}/${DESIGN}.vhdl
TOP_WRAPPER_VERILOG=${USER_DESIGN_DIR}/${TOP_WRAPPER}.v # Still needs to be verilog, since it is more like a constraint file for yosys
FAB_TILE_FOLDER=${FAB_PROJ_ROOT}/Tile
FAB_FABRIC_FOLDER=${FAB_PROJ_ROOT}/Fabric

# Simulator selection: nvc or ghdl (default: nvc if available, fallback to ghdl)
SIMULATOR?=$(if $(shell which nvc),nvc,ghdl)

# NVC simulator flags
NVC_CMD=nvc
NVC_ANALYZE_CMD=${NVC_CMD} --std=2008 -L ${BUILD_DIR} -H 2g -M 1g --ieee-warnings=off --work=${BUILD_DIR}/work -a
NVC_ELAB_CMD=${NVC_CMD} --std=2008 -L ${BUILD_DIR} -H 2g -M 1g --ieee-warnings=off --work=${BUILD_DIR}/work -e -O2
NVC_RUN_CMD=${NVC_CMD} --std=2008 -L ${BUILD_DIR} -H 2g -M 1g --ieee-warnings=off --work=${BUILD_DIR}/work -r

# GHDL simulator flags
GHDL_CMD=ghdl
GHDL_FLAGS=--std=08 -O2 --workdir=${BUILD_DIR}
GHDL_ANALYZE_CMD=${GHDL_CMD} -a ${GHDL_FLAGS}
GHDL_ELAB_CMD=${GHDL_CMD} -e ${GHDL_FLAGS} -fexplicit
GHDL_RUN_CMD=${GHDL_CMD} -r ${GHDL_FLAGS}

# Select simulator
ifeq (${SIMULATOR},nvc)
ANALYZE_CMD=${NVC_ANALYZE_CMD}
ELAB_CMD=${NVC_ELAB_CMD}
RUN_CMD=${NVC_RUN_CMD}
OUTPUT_OPT=-w${BUILD_DIR}/${TESTBENCH}.fst
else ifeq (${SIMULATOR},ghdl)
ANALYZE_CMD=${GHDL_ANALYZE_CMD}
ELAB_CMD=${GHDL_ELAB_CMD}
RUN_CMD=${GHDL_RUN_CMD}
OUTPUT_OPT=--fst=${BUILD_DIR}/${TESTBENCH}.fst
else
$(error Unknown SIMULATOR value '${SIMULATOR}'. Supported values: nvc, ghdl)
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

.PHONY: all run_FABulous_demo full build_test_design run_simulation mkdir_build clean FAB_sim build_demo_fabric

sim: build_test_design run_simulation clean

full_sim: run_FABulous_demo build_test_design run_simulation clean

FAB_sim: build_demo_fabric build_test_design run_simulation clean

build_test_design: run_yosys run_nextpnr run_bitgen

run_FABulous_demo:
	# Runs FABulous, generates the default fabric.
	FABulous -p ${FAB_PROJ_ROOT} script --type fabulous ${FAB_PROJ_ROOT}/FABulous.tcl

build_demo_fabric: mkdir_build
	# Builds the default fabric only (no simulation)
	FABulous -p ${FAB_PROJ_ROOT} script --type tcl ./build_fabulous_fabric.tcl

run_yosys: mkdir_build
	${YOSYS} -m ghdl -p "ghdl ${USER_DESIGN_VHDL} -e ${DESIGN}; read_verilog ${TOP_WRAPPER_VERILOG}; synth_fabulous -top ${TOP_WRAPPER} -json ${BUILD_DIR}/${DESIGN}.json ${SYNTH_LIB_ARGS} ${CUSTOM_PRIMS};"

run_nextpnr: mkdir_build
	FAB_ROOT=${FAB_PROJ_ROOT} ${NEXTPNR} --uarch fabulous --json ${BUILD_DIR}/${DESIGN}.json -o fasm=${BUILD_DIR}/${DESIGN}.fasm

run_bitgen: mkdir_build
	bit_gen -genBitstream ${BUILD_DIR}/${DESIGN}.fasm ${FAB_PROJ_ROOT}/.FABulous/bitStreamSpec.bin ${BUILD_DIR}/${DESIGN}.bin
	python3 makehex.py ${BUILD_DIR}/${DESIGN}.bin ${MAX_BITBYTES} ${BUILD_DIR}/${DESIGN}.hex

mkdir_build:
	mkdir -p ${BUILD_DIR}

run_GTKWave:
	gtkwave ${BUILD_DIR}/${DESIGN}.fst

clean:
	rm -rf ${BUILD_DIR}

run_simulation: mkdir_build
	ulimit -s unlimited && \
	${ANALYZE_CMD} ${FAB_FABRIC_FOLDER}/models_pack.vhdl && \
	${ANALYZE_CMD} \
	              ${FAB_TILE_FOLDER}/LUT4AB/LUT4AB_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/LUT4AB/LUT4AB_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/LUT4AB/LUT4c_frame_config_dffesr.vhdl \
	              ${FAB_TILE_FOLDER}/LUT4AB/MUX8LUT_frame_config_mux.vhdl \
	              ${FAB_TILE_FOLDER}/LUT4AB/LUT4AB.vhdl \
	              ${FAB_TILE_FOLDER}/RAM_IO/RAM_IO_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/RAM_IO/RAM_IO_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/RAM_IO/InPass4_frame_config_mux.vhdl \
	              ${FAB_TILE_FOLDER}/RAM_IO/OutPass4_frame_config_mux.vhdl \
	              ${FAB_TILE_FOLDER}/RAM_IO/RAM_IO.vhdl \
	              ${FAB_TILE_FOLDER}/RegFile/RegFile_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/RegFile/RegFile_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/RegFile/RegFile_32x4.vhdl \
	              ${FAB_TILE_FOLDER}/RegFile/RegFile.vhdl \
	              ${FAB_TILE_FOLDER}/W_IO/W_IO_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/W_IO/W_IO_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/W_IO/IO_1_bidirectional_frame_config_pass.vhdl \
	              ${FAB_TILE_FOLDER}/W_IO/Config_access.vhdl \
	              ${FAB_TILE_FOLDER}/W_IO/W_IO.vhdl && \
	${ANALYZE_CMD} \
	              ${FAB_TILE_FOLDER}/DSP/DSP_top/DSP_top_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_top/DSP_top_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_top/DSP_top.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_bot/DSP_bot_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_bot/DSP_bot_ConfigMem.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_bot/MULADD.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP_bot/DSP_bot.vhdl \
	              ${FAB_TILE_FOLDER}/DSP/DSP.vhdl && \
	${ANALYZE_CMD} \
	              ${FAB_TILE_FOLDER}/N_term_DSP/N_term_DSP_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_DSP/N_term_DSP.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_DSP/S_term_DSP_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_DSP/S_term_DSP.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_RAM_IO/N_term_RAM_IO_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_RAM_IO/N_term_RAM_IO.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_RAM_IO/S_term_RAM_IO_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_RAM_IO/S_term_RAM_IO.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_single/N_term_single_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_single/N_term_single.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_single/S_term_single_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_single/S_term_single.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_single2/N_term_single2_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/N_term_single2/N_term_single2.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_single2/S_term_single2_switch_matrix.vhdl \
	              ${FAB_TILE_FOLDER}/S_term_single2/S_term_single2.vhdl && \
	${ANALYZE_CMD} \
	              ${FAB_FABRIC_FOLDER}/config_UART.vhdl \
	              ${FAB_FABRIC_FOLDER}/bitbang.vhdl \
	              ${FAB_FABRIC_FOLDER}/ConfigFSM.vhdl \
	              ${FAB_FABRIC_FOLDER}/eFPGA_Config.vhdl \
	              ${FAB_FABRIC_FOLDER}/Frame_Data_Reg.vhdl \
	              ${FAB_FABRIC_FOLDER}/Frame_Select.vhdl \
	              ${FAB_FABRIC_FOLDER}/BlockRAM_1KB.vhdl \
	              ${FAB_FABRIC_FOLDER}/eFPGA.vhdl \
	              ${FAB_FABRIC_FOLDER}/eFPGA_top.vhdl \
	              ${USER_DESIGN_DIR}/${DESIGN}.vhdl \
	              ${TESTBENCH}.vhdl && \
	${ELAB_CMD} ${TESTBENCH} && \
	$(if $(filter nvc,${SIMULATOR}), \
		${RUN_CMD} ${TESTBENCH} ${OUTPUT_OPT} --stats, \
		${RUN_CMD} ${TESTBENCH} --stats --ieee-asserts=disable ${OUTPUT_OPT})
