export BLOOD_TOOLCHAIN_AUTO := 0
export BLOOD_OFFLINE := 1
export PYTHONDONTWRITEBYTECODE := 1

BLOOD ?= /Users/lestercrafton/.blood/bin/blood
PYTHON ?= python3

.PHONY: all check lint test test-prop build negative test-mcp agensi-check bench bench-recognized recount clean

all: check lint test test-prop build negative test-mcp agensi-check recount

check:
	$(BLOOD) --json check

lint:
	$(BLOOD) lint

test:
	$(BLOOD) test

test-prop:
	$(BLOOD) test --seeds 256 --engine vm
	$(BLOOD) test --seeds 256 --release

build:
	$(BLOOD) build cli.main --release --opt 3 -o cli/blood-preflight

negative:
	$(PYTHON) -I bench/verify_negative.py

test-mcp: build
	$(PYTHON) -I bench/test_mcp.py

agensi-check:
	$(PYTHON) -I agensi/blood-preflight-check/scripts/preflight_verify.py demo
	$(PYTHON) -I agensi/blood-preflight-check/scripts/preflight_verify.py example | $(PYTHON) -I agensi/blood-preflight-check/scripts/preflight_verify.py verify

bench: build
	$(PYTHON) -I bench/run_bench.py

bench-recognized: build
	$(PYTHON) -I bench/bench_jsontestsuite.py
	$(PYTHON) -I bench/bench_wild_blood.py
	$(PYTHON) -I bench/bench_issues_and_compiler.py

recount:
	$(PYTHON) -I bench/recount.py

clean:
	rm -f cli/blood-preflight core/blood-preflight *.wasm *.profdata
	find . -name '__pycache__' -type d -exec rm -rf {} +
	find . -name '*.pyc' -delete
