.PHONY: build ufo fonts variable check release-check clean

build:
	uv run python scripts/build.py

ufo:
	uv run python scripts/build.py --ufo-only

# fonts from the master UFOs already in build/ufo (skips the slow pipeline)
fonts:
	uv run python scripts/build.py --refont

variable:
	uv run python scripts/build.py --refont --variable-only

check:
	uv run pytest -q tests

# the release gates on every font file (ttx round trip and fontbakery are sampled in `check`)
release-check:
	CC_RELEASE=1 uv run pytest -q tests/test_fonts.py

clean:
	rm -rf build
