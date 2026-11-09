STYLES := Sans Serif Mono Dyslexic
UFOS := $(foreach s,$(STYLES),sources/ComicClank$(s)-Regular.ufo)

.PHONY: build sources clean

# shortcut: cffsubr 0.4.0 crashes saving OTF ("AttributeError: charset"); retry default once glyphs exist or cffsubr updates.
build: $(UFOS)
	@for u in $(UFOS); do uv run fontmake -u $$u -o otf ttf --subroutinizer compreffor --output-dir build/$$(basename $$u .ufo) || exit 1; done

# Only creates missing UFOs; never touches existing ones.
sources:
	uv run python scripts/init_sources.py

$(UFOS):
	uv run python scripts/init_sources.py

clean:
	rm -rf build
