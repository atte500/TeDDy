# make/publish.mk - Manual CI Publish Dispatch

.PHONY: publish

publish: _preflight
	@CHANNEL="$(CHANNEL)"; \
	BRANCH=$$(git rev-parse --abbrev-ref HEAD); \
	if [ "$$BRANCH" = "HEAD" ]; then \
	  echo "Publish: detached HEAD; check out a branch before publishing." >&2; \
	  exit 1; \
	fi; \
	SHA=$$(git rev-parse --verify HEAD); \
	REMOTE_SHA=$$(git rev-parse --verify "origin/$$BRANCH" 2>/dev/null) || { \
	  echo "Publish: branch $$BRANCH has no origin remote tip. Push it first (make push)." >&2; \
	  exit 1; \
	}; \
	if [ "$$SHA" != "$$REMOTE_SHA" ]; then \
	  echo "Publish: local HEAD $$SHA differs from origin/$$BRANCH $$REMOTE_SHA. Push first (make push)." >&2; \
	  exit 1; \
	fi; \
	case "$$CHANNEL" in dev|final) ;; *) echo "Publish: CHANNEL must be dev or final." >&2; exit 1 ;; esac; \
	BEFORE_ID=$$(gh run list --workflow publish.yml --commit "$$SHA" -L 1 --json databaseId --jq '.[0].databaseId // ""'); \
	gh workflow run publish.yml --ref "$$BRANCH" -f channel="$$CHANNEL" || { echo "Publish: workflow dispatch failed." >&2; exit 1; }; \
	RUN_ID=""; ATTEMPTS=0; \
	while [ -z "$$RUN_ID" ] && [ $$ATTEMPTS -lt $(RETRY_POLLS) ]; do \
	  RUN_ID=$$(gh run list --workflow publish.yml --commit "$$SHA" -L 1 --json databaseId --jq '.[0].databaseId // ""'); \
	  if [ "$$RUN_ID" = "$$BEFORE_ID" ]; then RUN_ID=""; fi; \
	  [ -n "$$RUN_ID" ] && break; \
	  ATTEMPTS=$$((ATTEMPTS + 1)); \
	  sleep $(RETRY_SLEEP); \
	done; \
	if [ -z "$$RUN_ID" ]; then \
	  echo "Publish: dispatched publish.yml for $$BRANCH at $$SHA, but no run registered after $$(( $(RETRY_POLLS) * $(RETRY_SLEEP) ))s. Check Actions manually." >&2; \
	  exit 1; \
	fi; \
	echo "Publish: dispatched run $$RUN_ID for $$BRANCH at $$SHA (channel=$$CHANNEL)."; \
	echo "Publish: this is a force publish; it never waits for CI."; \
	echo "Publish: run this ONLY with explicit user approval and only when CI is genuinely broken, never to bypass failing tests."; \
	echo "Publish: for a normal final release, use: gh release create v<version>"; \
	echo "Publish: watch with: gh run watch $$RUN_ID"
