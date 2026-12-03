PY ?= python3
# Revision 8 gates: V1-V5, V3' (V3p, calibration), V2' (V2p, injection equivalence), R, V6, V7 (abstraction), V8-lite, V9 (campaign mechanics)
GATES := V1 V2 V2p V3 V3p V4 V5 V6 V7 V8 V9 R

.PHONY: facts-check test lint elfs calib-elfs bench-elfs equiv-elf f10m-elfs v8-elfs gate-V8-lite $(addprefix gate-,$(GATES))

facts-check:
	$(PY) scripts/facts_check.py

test:
	@if ls host/ppe/*.py host/tests/*.py >/dev/null 2>&1 || [ -n "$$(find host -name 'test_*.py' 2>/dev/null)" ]; then \
		$(PY) -m pytest host/; else echo "test: no host tests yet"; fi
	@if [ -f firmware/Cargo.toml ]; then cd firmware && cargo test; else echo "test: no firmware crate yet"; fi

lint:
	@if [ -n "$$(find host -name '*.py' 2>/dev/null)" ]; then \
		ruff check host scripts && mypy --strict host; else echo "lint: no host python yet"; fi
	@if [ -f firmware/Cargo.toml ]; then cd firmware && cargo clippy -- -D warnings; fi

# Module 1: builds the full config/env/target matrix into build/<target>/<features-hash>/
elfs:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "elfs: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	@# variant dir = <config>[-hog][-deep]; the 4 plain configs are the verified baselines
	@for c in B0 B1r B1c B2c; do for h in "" hog; do for d in "" deep; do \
		feats=qemu,$$c$${h:+,$$h}$${d:+,$$d}; \
		dir=build/thumbv7em-none-eabihf/$$c$${h:+-$$h}$${d:+-$$d}; \
		(cd firmware && cargo build --release --features $$feats) || exit 1; \
		mkdir -p $$dir; \
		cp firmware/target/thumbv7em-none-eabihf/release/f10 $$dir/f10.elf || exit 1; \
	done; done; done

# V3' calibration firmware (firmware/src/calib.rs): a separate binary behind feature `calib`,
# one ELF per spawn config. The f10 baseline ELFs above are not affected by it.
calib-elfs:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "calib-elfs: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	@for c in B0 B1r B1c; do \
		(cd firmware && cargo build --release --features qemu,$$c,calib --bin calib) || exit 1; \
		mkdir -p build/thumbv7em-none-eabihf/calib-$$c; \
		cp firmware/target/thumbv7em-none-eabihf/release/calib build/thumbv7em-none-eabihf/calib-$$c/calib.elf || exit 1; \
	done

# f10m (firmware/src/f10m.rs, proposal 4): 3 configs x {hog off, on} x {shallow, deep} = 12 ELFs in
# build/thumbv7em-none-eabihf/f10m-<config>[-hog][-deep]/f10m.elf. The f10 baseline ELFs (`elfs`)
# are not affected: f10m is a separate binary behind feature `f10m`.
f10m-elfs:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "f10m-elfs: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	@for c in B0 B1r B1c; do for h in "" hog; do for d in "" deep; do \
		feats=qemu,f10m,$$c$${h:+,$$h}$${d:+,$$d}; \
		dir=build/thumbv7em-none-eabihf/f10m-$$c$${h:+-$$h}$${d:+-$$d}; \
		(cd firmware && cargo build --release --features $$feats --bin f10m) || exit 1; \
		mkdir -p $$dir; \
		cp firmware/target/thumbv7em-none-eabihf/release/f10m $$dir/f10m.elf || exit 1; \
	done; done; done

# V8-lite (proposal 8.1): seeded bug 1 on B1c (the H1 read path) and B1r, shallow, hog off.
# Separate output directories: the twelve f10m ELFs above are not rebuilt or touched.
v8-elfs:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "v8-elfs: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	@for c in B1c B1r; do \
		dir=build/thumbv7em-none-eabihf/f10m-$$c-seeded1; \
		(cd firmware && cargo build --release --features qemu,f10m,seeded-bug-1,$$c --bin f10m) || exit 1; \
		mkdir -p $$dir; \
		cp firmware/target/thumbv7em-none-eabihf/release/f10m $$dir/f10m.elf || exit 1; \
	done

# V2' equivalence firmware (firmware/src/equiv.rs): one ELF; the run (class, site, trigger) is
# patched into EQ_PARAMS by the host. Plain `spawn` (config B0): the unwound task is not restarted.
equiv-elf:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "equiv-elf: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	(cd firmware && cargo build --release --features qemu,B0,equiv --bin equiv)
	mkdir -p build/thumbv7em-none-eabihf/equiv
	cp firmware/target/thumbv7em-none-eabihf/release/equiv build/thumbv7em-none-eabihf/equiv/equiv.elf

# Gate R: the annotated scanner benchmark (firmware/bench) under the compiler variation axis of
# proposal 7.3: opt-level 3 vs s, LTO off vs fat. Each setting leaves bench.elf and the same
# compilation's bench.s (--emit=asm,link) in build/bench/<setting>/.
BENCH_SETTINGS := O3:3:false O3-lto:3:fat Os:s:false Os-lto:s:fat
bench-elfs:
	@command -v rustup >/dev/null && rustup toolchain list | grep -q '^segstk-rust' || { \
		echo "bench-elfs: patched toolchain 'segstk-rust' not installed (needs FACT-TCHAIN)"; exit 1; }
	@for spec in $(BENCH_SETTINGS); do \
		name=$${spec%%:*}; rest=$${spec#*:}; opt=$${rest%%:*}; lto=$${rest#*:}; \
		tgt=$$(pwd)/build/bench-target/$$name; \
		(cd firmware/bench && CARGO_TARGET_DIR=$$tgt CARGO_PROFILE_RELEASE_OPT_LEVEL=$$opt \
			CARGO_PROFILE_RELEASE_LTO=$$lto cargo rustc --release -- --emit=asm,link) || exit 1; \
		mkdir -p build/bench/$$name; \
		cp $$tgt/thumbv7em-none-eabihf/release/bench build/bench/$$name/bench.elf || exit 1; \
		cp $$(ls -t $$tgt/thumbv7em-none-eabihf/release/deps/bench-*.s | head -1) build/bench/$$name/bench.s || exit 1; \
	done

# V6 (QEMU vs hardware) is outside paper 1 (P9). V9 is the former V7 (campaign mechanics).
# V7 is now the abstraction measurement gate (proposal Section 3.3); V8 is V8-lite.
# proposal names the gate V8-lite; the suite is validation/test_V8_lite.py
gate-V8-lite: gate-V8

$(addprefix gate-,$(GATES)): gate-%:
	@ls validation/test_$*_*.py >/dev/null 2>&1 || { echo "gate-$*: no validation suite yet (validation/test_$*_*.py)"; exit 1; }
	$(PY) -m pytest validation/test_$*_*.py
