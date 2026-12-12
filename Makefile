PROJECT_NAME := agents.md
PROJECT_VERSION := 0.1.0
REPO ?= dmoliveira/agents.md
WIKI_FALLBACK_REPO ?= dmoliveira/agents-md-wiki-fallback

.PHONY: help preflight site-build slash-audit docs-checks-dispatch pages-dispatch wiki-probe-dispatch wiki-fallback-dispatch wiki-status wiki-mirror-status wiki-sync-check wiki-sync-dry-run wiki-sync-apply wiki-fallback-sync-dry-run wiki-fallback-sync-apply wiki-publish-checklist

help:
	@printf "%s v%s\n" "$(PROJECT_NAME)" "$(PROJECT_VERSION)"
	@printf "Available targets:\n"
	@printf "  %-24s %s\n" "help" "Show this help"
	@printf "  %-24s %s\n" "preflight" "Validate auth, workflows, and wiki readiness"
	@printf "  %-24s %s\n" "site-build" "Regenerate the GitHub Pages landing page"
	@printf "  %-24s %s\n" "slash-audit" "Check global OpenCode V2 commands (read-only)"
	@printf "  %-24s %s\n" "docs-checks-dispatch" "Trigger docs link checks workflow"
	@printf "  %-24s %s\n" "pages-dispatch" "Trigger docs Pages deploy workflow"
	@printf "  %-24s %s\n" "wiki-probe-dispatch" "Trigger wiki remote probe workflow"
	@printf "  %-24s %s\n" "wiki-fallback-dispatch" "Trigger fallback repository sync workflow"
	@printf "  %-24s %s\n" "wiki-status" "Check wiki/pages status and wiki git provisioning"
	@printf "  %-24s %s\n" "wiki-mirror-status" "Check fallback wiki mirror docs presence"
	@printf "  %-24s %s\n" "wiki-sync-check" "Validate wiki snippet and mirror consistency"
	@printf "  %-24s %s\n" "wiki-sync-dry-run" "Preview wiki sync from mirror content"
	@printf "  %-24s %s\n" "wiki-sync-apply" "Push mirror content to wiki Home when ready"
	@printf "  %-24s %s\n" "wiki-fallback-sync-dry-run" "Preview sync to fallback wiki repository"
	@printf "  %-24s %s\n" "wiki-fallback-sync-apply" "Push mirror content to fallback wiki repository"
	@printf "  %-24s %s\n" "wiki-publish-checklist" "Print fallback publish checklist and run preflight"

preflight:
	gh auth status >/dev/null
	gh workflow view docs-links.yml --repo "$(REPO)" >/dev/null
	gh workflow view pages.yml --repo "$(REPO)" >/dev/null
	$(MAKE) site-build
	$(MAKE) wiki-status
	$(MAKE) wiki-mirror-status
	$(MAKE) wiki-sync-check
	@printf "preflight: ok\n"

site-build:
	python3 scripts/build_docs_site.py

slash-audit:
	python3 scripts/slash_command_audit.py

docs-checks-dispatch:
	gh workflow run docs-links.yml --repo "$(REPO)"

pages-dispatch:
	gh workflow run pages.yml --repo "$(REPO)"

wiki-probe-dispatch:
	gh workflow run wiki-probe.yml --repo "$(REPO)"

wiki-fallback-dispatch:
	gh workflow run wiki-fallback-sync.yml --repo "$(REPO)"

wiki-status:
	gh api repos/$(REPO) --jq '{has_wiki: .has_wiki, has_pages: .has_pages, default_branch: .default_branch}'
	@if git ls-remote "https://github.com/$(REPO).wiki.git" HEAD >/dev/null 2>&1; then \
		printf "wiki git remote: ready\n"; \
	else \
		printf "wiki git remote: not ready (create first wiki page in UI, then retry)\n"; \
	fi

wiki-mirror-status:
	@if [ -f docs/wiki-home-mirror.md ]; then \
		printf "wiki mirror: docs/wiki-home-mirror.md present\n"; \
	else \
		printf "wiki mirror: missing docs/wiki-home-mirror.md\n"; \
		exit 1; \
	fi

wiki-sync-check:
	python3 scripts/wiki_sync_check.py

wiki-sync-dry-run:
	python3 scripts/wiki_sync.py --repo "$(REPO)" --target wiki

wiki-sync-apply:
	python3 scripts/wiki_sync.py --repo "$(REPO)" --target wiki --apply

wiki-fallback-sync-dry-run:
	python3 scripts/wiki_sync.py --repo "$(WIKI_FALLBACK_REPO)" --target repo

wiki-fallback-sync-apply:
	python3 scripts/wiki_sync.py --repo "$(WIKI_FALLBACK_REPO)" --target repo --apply

wiki-publish-checklist:
	@printf "wiki publish checklist:\n"
	@printf "  1) docs/wiki-home-mirror.md\n"
	@printf "  2) docs/wiki-home-snippet.md\n"
	@printf "  3) docs/wiki-bootstrap-runbook.md\n"
	@printf "  4) docs/wiki-publish-alternatives.md\n"
	$(MAKE) preflight
