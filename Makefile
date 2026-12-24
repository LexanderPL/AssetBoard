.PHONY: setup dev check test css icons migrate revision i18n-extract i18n-update i18n-compile i18n-check lock-check licenses licenses-check deps-refresh

UV := uv
# Parallel test workers for make check/test (pytest-xdist); PYTEST_WORKERS=0 runs serially.
PYTEST_WORKERS ?= auto
# Default to the project disk, while honoring an explicit TMPDIR.
TEST_TMPDIR = $${TMPDIR:-$(CURDIR)/.cache/test-tmp}
DEV_HOST ?= 127.0.0.1
DEV_PORT ?= 8000
# v1.0 translation gate; the check also fails on any missing or fuzzy Polish entry.
I18N_MIN_COMPLETENESS ?= 95

setup:
	$(UV) sync --all-groups
	$(UV) run pre-commit install
	$(MAKE) css i18n-compile

check: i18n-compile lock-check
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run pyright
	$(MAKE) i18n-check
	$(MAKE) licenses-check
	@mkdir -p "$(TEST_TMPDIR)"
	TMPDIR="$(TEST_TMPDIR)" $(UV) run pytest -n $(PYTEST_WORKERS)
	@temp_dir=$$(TMPDIR="$(TEST_TMPDIR)" mktemp -d) || exit; \
	trap 'rm -rf "$$temp_dir"' EXIT; \
	ASSETBOARD_DATA_DIR="$$temp_dir" ASSETBOARD_DATABASE_URL="sqlite:///$$temp_dir/check.db" $(UV) run assetboard migrate && \
	ASSETBOARD_DATA_DIR="$$temp_dir" ASSETBOARD_DATABASE_URL="sqlite:///$$temp_dir/check.db" $(UV) run assetboard check-migrations
	$(UV) run pre-commit run --all-files

test: i18n-compile
	@mkdir -p "$(TEST_TMPDIR)"
	TMPDIR="$(TEST_TMPDIR)" $(UV) run pytest -n $(PYTEST_WORKERS)

css:
	@mkdir -p src/assetboard/static/css .cache
	@set -eu; \
	case "$$(uname -s)-$$(uname -m)" in \
		Linux-x86_64) asset=tailwindcss-linux-x64; expected_sha=7d24f7fa191d2193b78cd5f5a42a6093e14409521908529f42d80b11fde1f1d4 ;; \
		Linux-aarch64|Linux-arm64) asset=tailwindcss-linux-arm64; expected_sha=69b1378b8133192d7d2feb12a116fa12d035594f58db3eff215879e4ad8cf39b ;; \
		Darwin-x86_64) asset=tailwindcss-macos-x64; expected_sha=6cbdad74be776c087ffa5e9a057512c54898f9fe8828d3362212dfe32fc933a3 ;; \
		Darwin-arm64) asset=tailwindcss-macos-arm64; expected_sha=a1d0c7985759accca0bf12e51ac1dcbf0f6cf2fffb62e6e0f62d091c477a10a3 ;; \
		*) echo "Unsupported Tailwind CLI platform: $$(uname -s)-$$(uname -m)" >&2; exit 1 ;; \
	esac; \
	cache=".cache/tailwindcss-v3.4.17-$${asset#tailwindcss-}"; \
	file_sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$$1" | awk '{print $$1}'; else shasum -a 256 "$$1" | awk '{print $$1}'; fi; }; \
	if [ ! -x "$$cache" ] || [ "$$(file_sha256 "$$cache")" != "$$expected_sha" ]; then \
		temp="$$cache.tmp"; \
		curl --fail --location --silent --show-error \
			"https://github.com/tailwindlabs/tailwindcss/releases/download/v3.4.17/$$asset" \
			-o "$$temp"; \
		actual_sha=$$(file_sha256 "$$temp"); \
		if [ "$$actual_sha" != "$$expected_sha" ]; then rm -f "$$temp"; echo "Tailwind CLI checksum mismatch" >&2; exit 1; fi; \
		chmod +x "$$temp"; \
		mv "$$temp" "$$cache"; \
	fi; \
	"$$cache" --help | grep -Fq 'tailwindcss v3.4.17'; \
	"$$cache" --config tailwind.config.js \
		--input src/assetboard/static/css/input.css \
		--output src/assetboard/static/css/app.css --minify

# Regenerate the committed PWA icons from the SVG favicon (Chromium for Playwright required).
icons:
	$(UV) run python scripts/generate_pwa_icons.py

migrate:
	$(UV) run assetboard migrate

revision:
	$(UV) run assetboard revision --message "$(m)"

i18n-extract:
	mkdir -p locales
	$(UV) run pybabel extract --no-location -F babel.cfg -k _ -k gettext \
		-o locales/messages.pot src/assetboard

i18n-update:
	$(MAKE) i18n-extract
	$(UV) run pybabel update --ignore-pot-creation-date -i locales/messages.pot -d src/assetboard/locales -l en
	$(UV) run pybabel update --ignore-pot-creation-date -i locales/messages.pot -d src/assetboard/locales -l pl

# Compiled .mo catalogs are build output (gitignored); recompiling is cheap and idempotent.
i18n-compile:
	$(UV) run pybabel compile -d src/assetboard/locales

# Report Polish completeness; fail below the v1.0 gate or on missing/fuzzy entries.
i18n-check:
	$(UV) run python scripts/check_translations.py --locale pl --threshold $(I18N_MIN_COMPLETENESS)

# Verify uv.lock is in sync with pyproject.toml without refreshing or downloading packages.
lock-check:
	$(UV) lock --check

# Regenerate the third-party notices from the locked runtime dependencies.
licenses:
	$(UV) run --locked python scripts/generate_third_party_licenses.py

licenses-check:
	$(UV) run --locked python scripts/generate_third_party_licenses.py --check

# Refresh the lockfile, regenerate notices, and verify both dependency gates.
deps-refresh:
	$(UV) lock
	$(MAKE) licenses
	$(MAKE) lock-check
	$(MAKE) licenses-check

dev:
	$(MAKE) css i18n-compile
	$(UV) run uvicorn assetboard.cli:dev_app --factory --reload --no-proxy-headers --no-access-log --host $(DEV_HOST) --port $(DEV_PORT)
