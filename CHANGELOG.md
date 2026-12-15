# Changelog

## [2.4.0](https://github.com/FPGA-Research/FABulous/compare/v2.3.1...v2.4.0) (2026-12-15)


### Features

* **nix-env:** support tcsh, csh, and sh login shells ([#1234](https://github.com/FPGA-Research/FABulous/issues/1234)) ([0bb2f24](https://github.com/FPGA-Research/FABulous/commit/0bb2f24a53e1d1d489f7d88029ea4b109c115740))
* **nix:** build an AppImage on every release ([#1274](https://github.com/FPGA-Research/FABulous/issues/1274)) ([7b33e9e](https://github.com/FPGA-Research/FABulous/commit/7b33e9efd4699de549628add8ff8f2ed7f68776b))
* **nix:** build the AppImage for aarch64 Linux too ([#1275](https://github.com/FPGA-Research/FABulous/issues/1275)) ([65b8e3f](https://github.com/FPGA-Research/FABulous/commit/65b8e3fcfedd322743aa84fe27b412ac052ba720))
* start FABulator from the CLI without a project ([#1226](https://github.com/FPGA-Research/FABulous/issues/1226)) ([328f13d](https://github.com/FPGA-Research/FABulous/commit/328f13d315ef9422d95add5ca220e9448beef9c9))


### Bug Fixes

* declare CLOCKED_MUX register signals before VHDL begin ([#1296](https://github.com/FPGA-Research/FABulous/issues/1296)) ([6dcc788](https://github.com/FPGA-Research/FABulous/commit/6dcc7888363f890dd4ae3d5cabfb596192651b47))
* **fabric-gen:** raise on malformed fabric definitions ([#1214](https://github.com/FPGA-Research/FABulous/issues/1214)) ([f7b8887](https://github.com/FPGA-Research/FABulous/commit/f7b888704d8772ec9f223a2f4cacc87d397c985a))
* **fabric-model:** reject inconsistent fabric data ([#1207](https://github.com/FPGA-Research/FABulous/issues/1207)) ([7324b75](https://github.com/FPGA-Research/FABulous/commit/7324b75d8cd34547f4b9212e6e96feee640d195d))
* **fabric:** give each CLOCKED_MUX GEN_IO pin one driver and its own config bit ([#1204](https://github.com/FPGA-Research/FABulous/issues/1204)) ([4680144](https://github.com/FPGA-Research/FABulous/commit/4680144670ef62638ca60f1cf6f49b745b60f909))
* **install:** require a Python with tkinter and find `bit_gen` for task runs ([#1198](https://github.com/FPGA-Research/FABulous/issues/1198)) ([9da4e98](https://github.com/FPGA-Research/FABulous/commit/9da4e98210c3220f9a571c9a7587dc33f8b8e3e1))
* **nix:** replace deprecated xorg.libX* with top-level libX* in fabulator ([#1229](https://github.com/FPGA-Research/FABulous/issues/1229)) ([596d6df](https://github.com/FPGA-Research/FABulous/commit/596d6df8c7262c556fe5c528387ea7c8e0fa238e))
* **repl:** fail on fabric load, shell and git clone errors ([#1232](https://github.com/FPGA-Research/FABulous/issues/1232)) ([565dda3](https://github.com/FPGA-Research/FABulous/commit/565dda38f480ace96215412b785994461ce62dd8))
* **repl:** raise instead of logging and returning success ([#1231](https://github.com/FPGA-Research/FABulous/issues/1231)) ([9f09c66](https://github.com/FPGA-Research/FABulous/commit/9f09c6625b27e587000e5ea5312b26c6d1271ff1))
* **settings:** fail on a missing oss-cad-suite path or explicit .env file ([#1230](https://github.com/FPGA-Research/FABulous/issues/1230)) ([9967125](https://github.com/FPGA-Research/FABulous/commit/9967125bc762497c0117336b6cefdc2ae063696a))
* **switch-matrix:** raise on muxes with unused inputs ([#1208](https://github.com/FPGA-Research/FABulous/issues/1208)) ([f3f90d7](https://github.com/FPGA-Research/FABulous/commit/f3f90d7ae38910796cca2529fed3b8c10e64677e))
* treat a missing option column in tile port rows as empty ([#1297](https://github.com/FPGA-Research/FABulous/issues/1297)) ([245e1ca](https://github.com/FPGA-Research/FABulous/commit/245e1cab7aec5387ad876543af8cbd48ab1d1ec9))
* VNC/GUI setup in GitHub Codespaces ([#1195](https://github.com/FPGA-Research/FABulous/issues/1195)) ([f583bed](https://github.com/FPGA-Research/FABulous/commit/f583bed3806ab5abccb698b102dbd7ffca895761))

## [2.3.1](https://github.com/FPGA-Research/FABulous/compare/v2.3.0...v2.3.1) (2026-11-30)


### Bug Fixes

* **gds:** migrate to librelane 3.1.0.dev8 and check unlocked installs in CI ([#1213](https://github.com/FPGA-Research/FABulous/issues/1213)) ([27d17a8](https://github.com/FPGA-Research/FABulous/commit/27d17a8a7ae92b0fa8a944f2cea75c79e0e21546))
* runtime follow-ups to the type checker ([#1194](https://github.com/FPGA-Research/FABulous/issues/1194)) ([602af98](https://github.com/FPGA-Research/FABulous/commit/602af9816fdd6b99cdd8defbf1105dcd40e9797c))

## [2.3.0](https://github.com/FPGA-Research/FABulous/compare/v2.2.0...v2.3.0) (2026-11-27)


### Features

* Add Flip-Flop configuration memory generation ([#1126](https://github.com/FPGA-Research/FABulous/issues/1126)) ([6acb455](https://github.com/FPGA-Research/FABulous/commit/6acb455f37eede82f37860c2c3a3c9892bf945bd))
* auto-generate supertiles for wide BELs; generate tile configs only on request ([#1203](https://github.com/FPGA-Research/FABulous/issues/1203)) ([877583b](https://github.com/FPGA-Research/FABulous/commit/877583bc0b967e9431e7fbd95993c15c91bf885b))
* configurable UserCLK ladder direction ([#1039](https://github.com/FPGA-Research/FABulous/issues/1039)) ([ad39353](https://github.com/FPGA-Research/FABulous/commit/ad39353b91cbf235a53586657078b571d07534e2))
* **experimental:** plugin system ([#886](https://github.com/FPGA-Research/FABulous/issues/886)) ([e65894a](https://github.com/FPGA-Research/FABulous/commit/e65894a6a4a1a5ffd22435e0b706814e5dbf179b))
* **fabric:** replace Bel's string port lists with BelPort objects ([#1158](https://github.com/FPGA-Research/FABulous/issues/1158)) ([6e528f6](https://github.com/FPGA-Research/FABulous/commit/6e528f62fcb83c3c1b6ebedaa3a542128cf7eeaf))
* **gds:** resume tile and stitch flows from a chosen LibreLane step ([#1133](https://github.com/FPGA-Research/FABulous/issues/1133)) ([206fc26](https://github.com/FPGA-Research/FABulous/commit/206fc2642396a9e1e0a9d200d28427ad1a9b720c))
* **repl:** fold the macro commands into a gen_macro base command ([#1040](https://github.com/FPGA-Research/FABulous/issues/1040)) ([c1b8a3c](https://github.com/FPGA-Research/FABulous/commit/c1b8a3c7f377e376109ae31bc27585f688ea2e7c))
* support the ihp-sg13cmos5l PDK ([#1049](https://github.com/FPGA-Research/FABulous/issues/1049)) ([4b76fa5](https://github.com/FPGA-Research/FABulous/commit/4b76fa56bcabacc67ce287f4f9b6d6c5bdc3709b))
* Timing model belv3 ([#982](https://github.com/FPGA-Research/FABulous/issues/982)) ([9e2c46b](https://github.com/FPGA-Research/FABulous/commit/9e2c46bfbd211f5492d71ab286cc89216f4e5697))


### Bug Fixes

* Added missing vhdl instance of `cus_mux21` in `MUX8LUT_frame_config_mux.vhdl` and added tests for it. ([#1093](https://github.com/FPGA-Research/FABulous/issues/1093)) ([4869f06](https://github.com/FPGA-Research/FABulous/commit/4869f06a3d5fb46ff4d6906ce991c7c494db2278))
* added support for FlipFlopChain mode in tile and switch_matrix generation.  ([#994](https://github.com/FPGA-Research/FABulous/issues/994)) ([0e613a9](https://github.com/FPGA-Research/FABulous/commit/0e613a9ff81be49fc76691bb36827188d536ba64))
* **cli:** detect script type from the file suffix ([#1129](https://github.com/FPGA-Research/FABulous/issues/1129)) ([1d6dedd](https://github.com/FPGA-Research/FABulous/commit/1d6deddda9040c78bfba3adf144b364a3512eacb))
* colour the log only when the sink is a terminal ([#1035](https://github.com/FPGA-Research/FABulous/issues/1035)) ([ad7cc96](https://github.com/FPGA-Research/FABulous/commit/ad7cc96c34e94078a4c320b40f1ad6f1f63adc97))
* **docs:** stop building the EPUB format ([#1141](https://github.com/FPGA-Research/FABulous/issues/1141)) ([5eaf799](https://github.com/FPGA-Research/FABulous/commit/5eaf79902d84e97039b913da3fe86d10963e265b))
* **fabric:** count supertile child offsets from the placement base ([#1037](https://github.com/FPGA-Research/FABulous/issues/1037)) ([12de9eb](https://github.com/FPGA-Research/FABulous/commit/12de9eb0b01dae8042000a7a35d9db876eda1efc))
* find bundled task binary outside PATH ([#1050](https://github.com/FPGA-Research/FABulous/issues/1050)) ([b1d600b](https://github.com/FPGA-Research/FABulous/commit/b1d600bc2c3eb95e1b86add0cbdf84df34d5a367))
* **gds:** align the Nix EDA toolchain with librelane 3.1.0.dev6 ([#1182](https://github.com/FPGA-Research/FABulous/issues/1182)) ([114c126](https://github.com/FPGA-Research/FABulous/commit/114c126426fe989ca34e7ad1c491ae82e8411a7b))
* **gds:** align tile PDN stripes across supertile columns ([#1078](https://github.com/FPGA-Research/FABulous/issues/1078)) ([6d11462](https://github.com/FPGA-Research/FABulous/commit/6d11462d299caf4fd424f9c2c5b40a3bc28113d4)), closes [#1062](https://github.com/FPGA-Research/FABulous/issues/1062)
* **gds:** hand the fabric to the optimisation flow as an argument ([#1038](https://github.com/FPGA-Research/FABulous/issues/1038)) ([7208b86](https://github.com/FPGA-Research/FABulous/commit/7208b86d43af6f0665e074665a3b0152e7810c26))
* **gds:** keep user-edited IO pin configs and regenerate untouched ones ([#1116](https://github.com/FPGA-Research/FABulous/issues/1116)) ([70ea1c6](https://github.com/FPGA-Research/FABulous/commit/70ea1c60ca7d831726a8cfe8150041b0157b65b0))
* honor ADD_AS_CUSTOM_PRIM on supertile BEL lines  ([#1053](https://github.com/FPGA-Research/FABulous/issues/1053)) ([8df23be](https://github.com/FPGA-Research/FABulous/commit/8df23be941c02ec57c1956ad547deb0cfc172422))
* io_pin_order.yaml pin order independent from tile csv order ([#1130](https://github.com/FPGA-Research/FABulous/issues/1130)) ([cabbee4](https://github.com/FPGA-Research/FABulous/commit/cabbee49d9d7246de91a333467dd086930de0829))
* **logging:** report a failing command's own exception ([#1197](https://github.com/FPGA-Research/FABulous/issues/1197)) ([6b2c483](https://github.com/FPGA-Research/FABulous/commit/6b2c4835c196b72bc4ab5ea5b6f628075f80332c))
* **logging:** return a template from the loguru format function ([#1186](https://github.com/FPGA-Research/FABulous/issues/1186)) ([a400f34](https://github.com/FPGA-Research/FABulous/commit/a400f34552289301820118457917947279131596))
* **nix:** scope devshell fish paths to the session ([#1139](https://github.com/FPGA-Research/FABulous/issues/1139)) ([d86ee03](https://github.com/FPGA-Research/FABulous/commit/d86ee03500b38bc67ad19428412305bbcf3798c6)), closes [#1090](https://github.com/FPGA-Research/FABulous/issues/1090)
* **nix:** take librelane from dev branch and update nextpnr ([#1125](https://github.com/FPGA-Research/FABulous/issues/1125)) ([8626065](https://github.com/FPGA-Research/FABulous/commit/862606583dc03db01cabab7d7a769c3368d35f6e))
* repair the nightly Nix test ([#1159](https://github.com/FPGA-Research/FABulous/issues/1159)) ([38ebce5](https://github.com/FPGA-Research/FABulous/commit/38ebce58db217eb1e584d8de57e1c8c1ecc4d54a))
* **repl:** make start_FABulator always available ([#1200](https://github.com/FPGA-Research/FABulous/issues/1200)) ([cf525c7](https://github.com/FPGA-Research/FABulous/commit/cf525c75ff62a15b92315840ae14ec03acc5d9e7))
* **repl:** stitch only the tiles the fabric uses ([#1091](https://github.com/FPGA-Research/FABulous/issues/1091)) ([ab85c65](https://github.com/FPGA-Research/FABulous/commit/ab85c65d93b437c83b079ded270dc2d16b12d0e2))
* support project paths containing spaces ([#1202](https://github.com/FPGA-Research/FABulous/issues/1202)) ([744dc41](https://github.com/FPGA-Research/FABulous/commit/744dc41bb35fce5884f14704f65b84ec2f307de2))
* support synth_fabulous on both sides of the Yosys 0.67 rework ([#1085](https://github.com/FPGA-Research/FABulous/issues/1085)) ([743c230](https://github.com/FPGA-Research/FABulous/commit/743c2306c49efaa60798b1c38158e65adad4e839))
* **template:** name the LUT4c carry mux config bit I0mux ([#1132](https://github.com/FPGA-Research/FABulous/issues/1132)) ([9f9899d](https://github.com/FPGA-Research/FABulous/commit/9f9899d540d855e9716438c98131c6485f353e93))
* **timing:** keep netlist order when slicing the BEL timing graph ([#1148](https://github.com/FPGA-Research/FABulous/issues/1148)) ([099ad51](https://github.com/FPGA-Research/FABulous/commit/099ad513e3611061e559fe8f5ea894e5c89b4009))
* **tools:** enforce a supported version range per tool ([#1016](https://github.com/FPGA-Research/FABulous/issues/1016)) ([0ee886b](https://github.com/FPGA-Research/FABulous/commit/0ee886b27c250bacd6792098e4258fb536755e8a))
* **yosys:** connect the FABULOUS_LC flip-flop to the LUTFF O port ([#1142](https://github.com/FPGA-Research/FABulous/issues/1142)) ([ba85d81](https://github.com/FPGA-Research/FABulous/commit/ba85d81f91b1decf0bf82cddff45f82d21db89d0))


### Documentation

* add favicon and show logo in README ([#1138](https://github.com/FPGA-Research/FABulous/issues/1138)) ([cc18413](https://github.com/FPGA-Research/FABulous/commit/cc1841352c13f14078888b0628790bc5699eae35))
* expose task and bit_gen in uv tool install commands ([#1201](https://github.com/FPGA-Research/FABulous/issues/1201)) ([21a213d](https://github.com/FPGA-Research/FABulous/commit/21a213d92afa4fd4d3b6fc16a649ce06444b2223))
* fix stale references in AGENTS.md ([#1052](https://github.com/FPGA-Research/FABulous/issues/1052)) ([5ad1b52](https://github.com/FPGA-Research/FABulous/commit/5ad1b52af811b6e5ad800eac69c98ae32a2e9a66))

## [2.2.0](https://github.com/FPGA-Research/FABulous/compare/v2.1.0...v2.2.0) (2026-09-11)


### Features

* add add_as_custom_prim repl command ([#988](https://github.com/FPGA-Research/FABulous/issues/988)) ([f4958b0](https://github.com/FPGA-Research/FABulous/commit/f4958b0afdf0e8fb43c44861a27dd60618348440))
* add MultiClkDomains fabric param to bitstream spec ([#945](https://github.com/FPGA-Research/FABulous/issues/945)) ([f50ce4e](https://github.com/FPGA-Research/FABulous/commit/f50ce4e6f868f643f2f3f2abc3c44a3349d832fa))
* add xsim support with fixes to HDL for supporting ([#981](https://github.com/FPGA-Research/FABulous/issues/981)) ([6a6625e](https://github.com/FPGA-Research/FABulous/commit/6a6625ecd2fe82ab19e885f203e0447945f932aa))
* automatic top-bottom border config ([#931](https://github.com/FPGA-Research/FABulous/issues/931)) ([5c76abd](https://github.com/FPGA-Research/FABulous/commit/5c76abdf018e7e53e4a50c6a2e5a461cb4ac091c))
* better nix flake ([#933](https://github.com/FPGA-Research/FABulous/issues/933)) ([f34ef78](https://github.com/FPGA-Research/FABulous/commit/f34ef78be2ecb2598ccdce7617c6d7ba4f37364b))
* export as librelane plugin ([#695](https://github.com/FPGA-Research/FABulous/issues/695)) ([75b52a9](https://github.com/FPGA-Research/FABulous/commit/75b52a956c29580a7ba8786a12596698cff37152))
* **fabric_cad:** add per-type IO pad placement estimates ([#935](https://github.com/FPGA-Research/FABulous/issues/935)) ([ef940cb](https://github.com/FPGA-Research/FABulous/commit/ef940cb0465258e97ec57603f14f76c69c58a8d5))
* **fabric:** migrate Port to the typed port model ([#955](https://github.com/FPGA-Research/FABulous/issues/955)) ([38e5f8e](https://github.com/FPGA-Research/FABulous/commit/38e5f8e1ba215fa984ffdc6297de92d84c0954c7))
* **npnr-model:** Add pip delay scale and per flop arrival time  ([#1005](https://github.com/FPGA-Research/FABulous/issues/1005)) ([8892d74](https://github.com/FPGA-Research/FABulous/commit/8892d745cad895a81ce50057a85ef01d5abe2bcd))
* While step inner substitution ([#990](https://github.com/FPGA-Research/FABulous/issues/990)) ([f6ba5ce](https://github.com/FPGA-Research/FABulous/commit/f6ba5ce7d5545cc1eba96eb62c0443c9fe689611))


### Bug Fixes

* **gen:** emit VHDL component declarations for supertile HDL ([#950](https://github.com/FPGA-Research/FABulous/issues/950)) ([616e8f9](https://github.com/FPGA-Research/FABulous/commit/616e8f97786fb6c5d7fe8a1a0af38a1d6484d54d))
* respect user die area when said so ([#969](https://github.com/FPGA-Research/FABulous/issues/969)) ([8fccb54](https://github.com/FPGA-Research/FABulous/commit/8fccb546ba7030c30acb830f0c9907233a324b99)), closes [#962](https://github.com/FPGA-Research/FABulous/issues/962)
* sign extension in MULADD primitive ([#995](https://github.com/FPGA-Research/FABulous/issues/995)) ([a7b4050](https://github.com/FPGA-Research/FABulous/commit/a7b4050b37e7a7004da6958d894e92442bb337ca))
* typos in Docs and python files ([#972](https://github.com/FPGA-Research/FABulous/issues/972)) ([b3f9823](https://github.com/FPGA-Research/FABulous/commit/b3f9823440f2365a794ce6032e5cf412bb61f211))


### Documentation

* state uv sync as the whole dev setup and split it from Nix ([#1015](https://github.com/FPGA-Research/FABulous/issues/1015)) ([4fea568](https://github.com/FPGA-Research/FABulous/commit/4fea568dc3d27d3ff770ef89bc94141bf86cb64a))

## [2.1.0](https://github.com/FPGA-Research/FABulous/compare/v2.0.0...v2.1.0) (2026-07-10)


### Features

* add Yosys, OpenSTA and GHDL subprocess wrappers ([#837](https://github.com/FPGA-Research/FABulous/issues/837)) ([b4e5f28](https://github.com/FPGA-Research/FABulous/commit/b4e5f28bf2ffb13f5ffa9f0de2eb91d18f9451f0))


### Bug Fixes

* **ci:** stop tagging rolling major minor refs on release ([#898](https://github.com/FPGA-Research/FABulous/issues/898)) ([0ec8ec9](https://github.com/FPGA-Research/FABulous/commit/0ec8ec94539ae6082b6820a14de7e9b815056065))
* **gds:** keep super-tile IO pins on the manufacturing grid ([61b493f](https://github.com/FPGA-Research/FABulous/commit/61b493f0bcd3b674346193d67823d51d0ede8511))


### Documentation

* add guide for emulating a fabric on a commercial FPGA ([#900](https://github.com/FPGA-Research/FABulous/issues/900)) ([6b9aaff](https://github.com/FPGA-Research/FABulous/commit/6b9aaff9a564a07343cc04dd295c16f3cf44a7db))

## [2.0.0](https://github.com/FPGA-Research/FABulous/compare/v2.0.0...v2.0.0) (2026-07-01)


### Features

* add clone_tile CLI command for FABulous tile cloning ([#770](https://github.com/FPGA-Research/FABulous/issues/770)) ([47c4364](https://github.com/FPGA-Research/FABulous/commit/47c43642dc9d6342050a09dfbc6d58535520c443))
* Add gate level simulation ([#806](https://github.com/FPGA-Research/FABulous/issues/806)) ([5812ae0](https://github.com/FPGA-Research/FABulous/commit/5812ae0b0907025b3fc0bd51bb239efd722df9a4))
* add support for switchmatrix and bels in supertile wrapper ([#854](https://github.com/FPGA-Research/FABulous/issues/854)) ([a1a54c4](https://github.com/FPGA-Research/FABulous/commit/a1a54c4810c332eab8392522cfa83c8b6e9bde52))
* allow nix to start anywhere ([#715](https://github.com/FPGA-Research/FABulous/issues/715)) ([47d79f3](https://github.com/FPGA-Research/FABulous/commit/47d79f3d3c36a9912c6112df82ba82030800e2cf))
* allow supply IO config to gen_tile_macro command ([#768](https://github.com/FPGA-Research/FABulous/issues/768)) ([ae0d875](https://github.com/FPGA-Research/FABulous/commit/ae0d875b65b738bf017a7c8e0b63d78ea017c9fe))
* allow to include out of tree bel path ([#877](https://github.com/FPGA-Research/FABulous/issues/877)) ([089f90d](https://github.com/FPGA-Research/FABulous/commit/089f90d5dcb587072d8696ba1711595552ee1daa))
* **fabric-definition:** add standard-cell spec and switch-matrix constructs ([#836](https://github.com/FPGA-Research/FABulous/issues/836)) ([a326b00](https://github.com/FPGA-Research/FABulous/commit/a326b004b2f3c7e16ad2765489dad2438d87ee68))
* gds flow for VHDL ([#789](https://github.com/FPGA-Research/FABulous/issues/789)) ([efbbf98](https://github.com/FPGA-Research/FABulous/commit/efbbf98331727d00f389a2f37591bbccd152548f))
* unify install commands under `fabulous install` subgroup ([#821](https://github.com/FPGA-Research/FABulous/issues/821)) ([b6c4b76](https://github.com/FPGA-Research/FABulous/commit/b6c4b76c9108052d39ea5a4b218cf3459bb46090))


### Bug Fixes

* avoid temp file collisions on multi-user machines ([#748](https://github.com/FPGA-Research/FABulous/issues/748)) ([0099d58](https://github.com/FPGA-Research/FABulous/commit/0099d5862edc1b579e3b01c862d76b043d6bc052))
* fix and improve generic mux generation ([#851](https://github.com/FPGA-Research/FABulous/issues/851)) ([8fe7f44](https://github.com/FPGA-Research/FABulous/commit/8fe7f44db6e2e0c85ea42900c0f11c7ac3908f76))
* fix broken 2+ wide super tile ([#878](https://github.com/FPGA-Research/FABulous/issues/878)) ([f0e719f](https://github.com/FPGA-Research/FABulous/commit/f0e719f57796008ace0b27e736cc3fe05195d498))
* fix CI and gf180mcuD ([#772](https://github.com/FPGA-Research/FABulous/issues/772)) ([3120fa1](https://github.com/FPGA-Research/FABulous/commit/3120fa15fcd205360abd630c99c8fd6d591462ef))
* fix doc tags ([#883](https://github.com/FPGA-Research/FABulous/issues/883)) ([242b3e5](https://github.com/FPGA-Research/FABulous/commit/242b3e5e000800bfc92d7c567b3da7f2b59a79fd))
* fix docker file ([#760](https://github.com/FPGA-Research/FABulous/issues/760)) ([b24cae9](https://github.com/FPGA-Research/FABulous/commit/b24cae99bb1e85d1be15396a494f854aa801a00a))
* fix fabric stitching ([#763](https://github.com/FPGA-Research/FABulous/issues/763)) ([7dff688](https://github.com/FPGA-Research/FABulous/commit/7dff68835e6cd3b0d56e13c0755c32cb13d8170f))
* fix fail docker build ([#816](https://github.com/FPGA-Research/FABulous/issues/816)) ([7b09424](https://github.com/FPGA-Research/FABulous/commit/7b09424404809910d3693d1bfc1bcb100e29c707))
* fix generic sm gen ([#850](https://github.com/FPGA-Research/FABulous/issues/850)) ([274bd45](https://github.com/FPGA-Research/FABulous/commit/274bd452ae92b8e474ac68c8bbe1900a8531cb58))
* fix yosys nix and dependency workflow ([#831](https://github.com/FPGA-Research/FABulous/issues/831)) ([39c36d4](https://github.com/FPGA-Research/FABulous/commit/39c36d4049134b3a22cac879b1855bd0c22020f0))
* fixing full auto flow ([#646](https://github.com/FPGA-Research/FABulous/issues/646)) ([78aeb70](https://github.com/FPGA-Research/FABulous/commit/78aeb7070416832b1d7e46ac081c51ec706ffdce))
* klayout path typo and extend to mcu180 ([#765](https://github.com/FPGA-Research/FABulous/issues/765)) ([1d9eadc](https://github.com/FPGA-Research/FABulous/commit/1d9eadc11985361839af7424ce7749bf8479bddb))
* Make/Taskfile does not uptate fabric files in build folder ([#839](https://github.com/FPGA-Research/FABulous/issues/839)) ([6b7ac93](https://github.com/FPGA-Research/FABulous/commit/6b7ac936764bd6e6823f16c338fa81bfa6965ee0))
* more minor fix ([78aeb70](https://github.com/FPGA-Research/FABulous/commit/78aeb7070416832b1d7e46ac081c51ec706ffdce))
* set diodes on both ports as the default, for internal/high density tiles set them only on the outputs ([#788](https://github.com/FPGA-Research/FABulous/issues/788)) ([af109e9](https://github.com/FPGA-Research/FABulous/commit/af109e96dfb991475be466322b7daabae6ed7b94))
* show version+dev tag on RTD ([#769](https://github.com/FPGA-Research/FABulous/issues/769)) ([a0e18a7](https://github.com/FPGA-Research/FABulous/commit/a0e18a7966d8778dcc4887e53f2844cf82ebe817))
* supertiles at border rows ([#840](https://github.com/FPGA-Research/FABulous/issues/840)) ([246796a](https://github.com/FPGA-Research/FABulous/commit/246796a7a2c575bee925c5ec353d3f5eb7669034))
* typo in fabulous_cli error error message ([#874](https://github.com/FPGA-Research/FABulous/issues/874)) ([a7d4481](https://github.com/FPGA-Research/FABulous/commit/a7d44817bb3633af82205be11bb0ac591e1cf12e))
* update gds config and diodes on ports step ([#785](https://github.com/FPGA-Research/FABulous/issues/785)) ([d2483f5](https://github.com/FPGA-Research/FABulous/commit/d2483f5888f5997a148fe19504df2cebe843522b))


### Miscellaneous Chores

* release v2.0.0 ([#882](https://github.com/FPGA-Research/FABulous/issues/882)) ([d1f1ea1](https://github.com/FPGA-Research/FABulous/commit/d1f1ea178922b73096b4b3795fc26c52b1f468c8))

## [1.3.1](https://github.com/FPGA-Research/FABulous/compare/v1.3.0...v1.3.1) (2025-09-04)


### Bug Fixes

* **docs:** RTD build broken ([#451](https://github.com/FPGA-Research/FABulous/issues/451)) ([43bb5e0](https://github.com/FPGA-Research/FABulous/commit/43bb5e0ef19ce995880bb656200b918c0b456729))
* **docs:** Switch to default RTD theme, since the old one was broken  ([#453](https://github.com/FPGA-Research/FABulous/issues/453)) ([cd9f2a8](https://github.com/FPGA-Research/FABulous/commit/cd9f2a8d3169e758346f1bc32072feb30aa9668b))
