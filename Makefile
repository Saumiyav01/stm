PY ?= python3
GATES := V1 V2 V3 V4 V5 V6 V7 V8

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
	@echo "elfs: not implemented (Module 1; needs FACT-000 and pinned toolchain)"; exit 1

# V6 (QEMU vs hardware) belongs to P6 and is run via the hardware harness.
$(addprefix gate-,$(GATES)): gate-%:
	@ls validation/test_$*_*.py >/dev/null 2>&1 || { echo "gate-$*: no validation suite yet (validation/test_$*_*.py)"; exit 1; }
	$(PY) -m pytest validation/test_$*_*.py
