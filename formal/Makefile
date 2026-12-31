# The tools come from PyPI, nothing else is needed:
#     pip install yowasp-yosys yowasp-boolector
#
#     make          run the seven proofs (about 20 seconds)
#     make break    put mistakes into the chip and see that the proofs notice them

TOOLS = $(CURDIR)/tools
export PATH := $(TOOLS):$(PATH)

all: $(TOOLS)
	yowasp-sby -f murphy.sby

break: $(TOOLS)
	python break_it.py

# sby looks for its helpers under their usual names, so we give them these names here.
# The first call of each tool prepares it, and we do this now so its text disturbs nobody.
$(TOOLS):
	mkdir -p $@
	for t in yosys yosys-smtbmc yosys-witness boolector; do \
	  ln -sf "$$(command -v yowasp-$$t)" $@/$$t; $@/$$t --version > /dev/null 2>&1 || true; done

clean:
	rm -rf $(TOOLS) murphy_*

.PHONY: all break clean
