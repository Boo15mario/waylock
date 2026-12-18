.PHONY: srpm

spec ?= waylock.spec
outdir ?= .

name := $(shell rpmspec -q --qf '%{name}' $(spec))
version := $(shell rpmspec -q --qf '%{version}' $(spec))
tarball := $(outdir)/$(name)-$(version).tar.gz

srpm:
	mkdir -p $(outdir)
	tar --exclude='./.git' --exclude='./.git/*' \
		--transform "s|^|$(name)-$(version)/|" \
		-czf $(tarball) .
	rpmbuild -bs --define "_sourcedir $(outdir)" --define "_srcrpmdir $(outdir)" $(spec)
