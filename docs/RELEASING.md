# Releasing

This project ships on two channels from one tag:

- **PyPI** — the `e2e-healer` CLI (`ai-driven-e2e` package), published by
  [`.github/workflows/publish.yml`](../.github/workflows/publish.yml) on GitHub release.
- **GitHub Marketplace** — the composite Action ([`action.yml`](../action.yml)), listed from
  the same release.

## One-time setup (console tasks)

These cannot be scripted — do them once in the respective web consoles.

### 1. PyPI trusted publishing (OIDC — no API token)

`publish.yml` uses [trusted publishing](https://docs.pypi.org/trusted-publishers/), so no
PyPI token/secret is stored. Configure it on PyPI:

1. Log in to [pypi.org](https://pypi.org/) and go to **Your projects → Publishing** (or, for a
   brand-new name, **Account → Publishing → Add a pending publisher**).
2. Add a **GitHub** trusted publisher with:
   - **Owner**: `Lee-Dongwook`
   - **Repository**: `E2E-Self-Heal`
   - **Workflow name**: `publish.yml`
   - **Environment**: `pypi`
3. Confirm the project name `ai-driven-e2e` is available (or already owned by you).

### 2. GitHub `pypi` environment

`publish.yml` runs in `environment: pypi`. Create it under
**Settings → Environments → New environment → `pypi`** (add reviewers/protection if desired).

### 2b. TestPyPI rehearsal (recommended)

[`publish-testpypi.yml`](../.github/workflows/publish-testpypi.yml) publishes to
[TestPyPI](https://test.pypi.org/) on manual dispatch, so the real run is never the first.
Set it up once:

- Add a **trusted publisher** on [test.pypi.org](https://test.pypi.org/) for repo
  `Lee-Dongwook/E2E-Self-Heal`, workflow `publish-testpypi.yml`, environment `testpypi`.
- Create a GitHub environment named `testpypi`.

Then run it from **Actions → publish-testpypi → Run workflow** and verify:

```bash
pip install --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ ai-driven-e2e
```

### 3. Marketplace (Action)

- Repo must be **public**, `action.yml` at root with `name`/`description`/`branding` (all set).
- The action `name` (`E2E Self-Heal`) must be unique across the Marketplace.
- Accept the **GitHub Marketplace Developer Agreement** once.

## Per-release checklist

1. `make check && make test` green locally, and CI green on `main`.
   Optionally rehearse first via **Actions → publish-testpypi** (see 2b above).
   Then run the safety benchmark with `--enforce-gates` (the
   [local command](../docs-site/docs/reference/safety-benchmark.mdx#run-it-locally) plus that
   flag). Exit code `1` means a release gate failed: do not release. `insufficient_sample` rows do
   not block; they mean the corpus is still too small for that rate to be enforced, and each such
   row's **Needs** column (also `scenarios_needed` in the JSON, and the last line on stderr) says
   how many more distinct scenarios it is missing.
   The benchmark runs on Gemini in CI, so it says nothing about the default model.
2. Check the **shipped defaults** work: `examples-heal` must have *passed* on the commit you
   release, not been skipped. It heals `id-rename` with only the NVIDIA key set, so it uses the
   default provider and model. If the default model is down or retired, don't release: wait, or
   change the default (that needs its own benchmark run). To check locally instead, run this from
   `examples/`. Any endpoint or model override would test something else (`E2E_HEALER_LLM_*`,
   and the legacy `E2E_HEALER_NVIDIA_MODEL` / `E2E_HEALER_NVIDIA_BASE_URL` too), so it runs in a
   clean environment holding only the key and two operational flags. It also refuses to run if
   `examples/.env` exists, because settings read `.env` from the working directory:

   ```bash
   if [ -e .env ]; then echo "move examples/.env aside first"; else
     git apply scenarios/id-rename/change.patch
     npx playwright test scenarios/id-rename --reporter=list > /tmp/id-rename.log 2>&1
     env -i PATH="$PATH" HOME="$HOME" \
       E2E_HEALER_NVIDIA_API_KEY=... \
       E2E_HEALER_WRITE_GLOBS="*.spec.ts,**/*.spec.ts,spec.ts,**/spec.ts" \
       E2E_HEALER_PLAYWRIGHT_CMD="npx playwright test --reporter=list" \
       uv run e2e-healer scenarios/id-rename/spec.ts --log /tmp/id-rename.log \
         --diff scenarios/id-rename/change.patch --dry-run; echo "exit=$?"
     git apply --reverse scenarios/id-rename/change.patch
   fi
   ```

   `exit=0` means the test was repaired with the defaults; anything else blocks the release.
3. Bump `version` in `pyproject.toml`, then run `make sync-pins`. It writes the new version
   everywhere it is pinned: the core's version line in **both** lockfiles (`uv.lock` and
   `product/api/uv.lock`; the product API locks the core as an editable path dependency, and a
   stale line fails the `api` job's `uv sync --locked`), and every
   `uses: Lee-Dongwook/E2E-Self-Heal@vX.Y.Z` pin in the README (every language), the docs site and
   the demo page. If the release changes the default NVIDIA model in `app/config.py`, the same
   command updates the docs that state it. Running it twice changes nothing; `make check-pins`
   (also enforced by the test suite) fails if anything is left behind. `e2e-healer init` needs no
   change: it pins the installed version. Then move the `## [Unreleased]` section in
   [`CHANGELOG.md`](../CHANGELOG.md) to the new version with today's date. Commit this on a
   release branch and open a pull request.
4. Tag the pull request's head **before** merging it. The merge publishes the new `@vX.Y.Z` pins
   at once (the README on `main`, and the docs site, which deploys on every push to `main` that
   touches `docs-site/`), so the tag must already exist or those pins don't resolve. First wait
   for the pull request's CI: `examples-heal` passing there is step 2's check for this commit,
   provided `main` has not moved since the branch was cut (CI tests the merge with `main`; if
   `main` moved, update the branch and wait for CI again). Then:

   ```bash
   git fetch origin release/X.Y.Z
   git tag -a vX.Y.Z -m "vX.Y.Z" origin/release/X.Y.Z
   git push origin vX.Y.Z
   ```

   Merge with **Create a merge commit**, never squash or rebase: those put a different commit on
   `main` and leave the tag off its history.
5. Update the moving major tag so Action users can pin `@vX`. Point it at the release *commit*
   (`vX.Y.Z^{}`), not at the `vX.Y.Z` tag object, so `v0` never becomes a tag of a tag:
   `git tag -f -a v0 -m "..." 'vX.Y.Z^{}' && git push origin v0 --force`.
6. Draft a **GitHub Release** on tag `vX.Y.Z`; tick **Publish to Marketplace**; publish.
   - Publishing the release triggers `publish.yml` → PyPI.
7. Verify: `pip install ai-driven-e2e==X.Y.Z` works and the Marketplace listing is live.

## Version policy

Semantic versioning. In `0.x` (alpha), minor bumps may include breaking changes; pin exact
versions in production. The `v0` moving tag tracks the latest `0.x` for convenience.
