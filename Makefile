PY ?= python3
# Revision 8 gates: V1-V5, V2' V3' (no suite yet), R, V6, V7 (abstraction), V8-lite, V9 (campaign mechanics)
GATES := V1 V2 V3 V4 V5 V6 V7 V8 V9 R

.PHONY: facts-check test lint elfs $(addprefix gate-,$(GATES))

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

# V6 (QEMU vs hardware) is outside paper 1 (P9). V9 is the former V7 (campaign mechanics).
# V7 is now the abstraction measurement gate (proposal Section 3.3); V8 is V8-lite.
$(addprefix gate-,$(GATES)): gate-%:
	@ls validation/test_$*_*.py >/dev/null 2>&1 || { echo "gate-$*: no validation suite yet (validation/test_$*_*.py)"; exit 1; }
	$(PY) -m pytest validation/test_$*_*.py
