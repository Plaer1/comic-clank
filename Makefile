.PHONY: build ufo check clean

build:
	uv run python scripts/build.py

ufo:
	uv run python scripts/build.py --ufo-only

check:
	uv run pytest -q tests

clean:
	rm -rf build
