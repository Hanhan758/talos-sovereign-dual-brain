.PHONY: arxiv anonymous check-refs clean

ENGINE ?= $(shell command -v tectonic >/dev/null 2>&1 && echo tectonic || echo pdflatex)
BIB ?= bibtex
MAIN = main

arxiv:
ifeq ($(ENGINE),tectonic)
	@TMP_DIR=$$(mktemp -d "$${TMPDIR:-/tmp}/sdb_arxiv.XXXXXX"); \
	cp -R . "$$TMP_DIR/"; \
	printf '\\def\\ISARXIV{1}\n\\input{$(MAIN).tex}\n' > "$$TMP_DIR/build_arxiv.tex"; \
	tectonic -X compile "$$TMP_DIR/build_arxiv.tex" --outdir "$$TMP_DIR"; \
	cp "$$TMP_DIR/build_arxiv.pdf" sovereign-dual-brain-arxiv.pdf
else
	$(ENGINE) -interaction=nonstopmode "\def\ISARXIV{1}\input{$(MAIN).tex}"
	$(BIB) $(MAIN)
	$(ENGINE) -interaction=nonstopmode "\def\ISARXIV{1}\input{$(MAIN).tex}"
	$(ENGINE) -interaction=nonstopmode "\def\ISARXIV{1}\input{$(MAIN).tex}"
	mv $(MAIN).pdf sovereign-dual-brain-arxiv.pdf
endif

anonymous:
ifeq ($(ENGINE),tectonic)
	@TMP_DIR=$$(mktemp -d "$${TMPDIR:-/tmp}/sdb_anon.XXXXXX"); \
	cp -R . "$$TMP_DIR/"; \
	printf '\\def\\ISANONYMOUS{1}\n\\input{$(MAIN).tex}\n' > "$$TMP_DIR/build_anonymous.tex"; \
	tectonic -X compile "$$TMP_DIR/build_anonymous.tex" --outdir "$$TMP_DIR"; \
	cp "$$TMP_DIR/build_anonymous.pdf" sovereign-dual-brain-anonymous.pdf
else
	$(ENGINE) -interaction=nonstopmode "\def\ISANONYMOUS{1}\input{$(MAIN).tex}"
	$(BIB) $(MAIN)
	$(ENGINE) -interaction=nonstopmode "\def\ISANONYMOUS{1}\input{$(MAIN).tex}"
	$(ENGINE) -interaction=nonstopmode "\def\ISANONYMOUS{1}\input{$(MAIN).tex}"
	mv $(MAIN).pdf sovereign-dual-brain-anonymous.pdf
endif

check-refs:
	python3 scripts/check_submission.py --mode arxiv
	python3 scripts/check_submission.py --mode anonymous

clean:
	rm -f *.aux *.bbl *.blg *.log *.out *.toc *.fdb_latexmk *.fls *.synctex.gz
