.PHONY: build ufo check proof clean

build:
	uv run python scripts/build.py

ufo:
	uv run python scripts/build.py --ufo-only

check:
	uv run pytest -q tests

proof:
	uv run python scripts/proof.py

clean:
	rm -rf build
