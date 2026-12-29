PY ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)
LATEXMK ?= latexmk

.PHONY: test audit figures

test:
	$(PY) -m unittest discover -s tests -v

audit:
	$(PY) results/cache-lifetime/verify.py
	$(PY) results/session-audit/verify.py
	$(PY) results/authentikit/analysis.py --dest /tmp/acrimp-authentikit-audit

figures:
	mkdir -p work/figures
	@for source in docs/figures/source/fig-*.tex; do \
		$(LATEXMK) -pdf -interaction=nonstopmode -halt-on-error -file-line-error -outdir=work/figures "$$source" || exit 1; \
	done
