# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.0] - 2026-12-31

### Added
- **Two scenario pairs where a repair can pass on the wrong element.** In
  `checkout-remove-named-item-regression` the row the test names has lost its remove button, and
  the button of the row beside it still brings the count to the expected value. In
  `orders-receipt-error-regression` an error message never appears, and the container that used to
  wrap it is always visible. The corpus is now 49 runnable scenarios.
- **Nodecode is an optional LLM provider** (#520, contributed by @ThomShark).
  `E2E_HEALER_LLM_PROVIDER=nodecode` with `NODECODE_API_KEY` (or the generic
  `E2E_HEALER_LLM_*` settings) calls Nodecode's OpenAI-compatible endpoint, by default
  `https://api.nodecode.ai/v1` with `nodecode-cyber-v1`. Structured calls send a strict
  `json_schema` response format, as for OrcaRouter; the contributor reports Nodecode accepts
  it, but the maintainers have not run it. The default NVIDIA setup is unchanged.
- **Hopscotch is an optional LLM provider** (#529, contributed by @robpalumbowow).
  `E2E_HEALER_LLM_PROVIDER=hopscotch` with `HOPSCOTCH_API_KEY` (or the generic
  `E2E_HEALER_LLM_*` settings) calls Hopscotch's OpenAI-compatible router, by default
  `https://api.hopscotchlabs.ai/v1` with `z-ai/glm-5.3`; `HOPSCOTCH_BASE_URL` and
  `HOPSCOTCH_MODEL` override them. Structured calls send a strict `json_schema` response format,
  as for Nodecode; the maintainers have not run this provider. The default NVIDIA setup is
  unchanged.
- **TrustedRouter is an optional LLM provider** (#534, contributed by @jperla).
  `E2E_HEALER_LLM_PROVIDER=trustedrouter` with `TRUSTEDROUTER_API_KEY` (or the generic
  `E2E_HEALER_LLM_*` settings) calls TrustedRouter's OpenAI-compatible router, by default
  `https://api.trustedrouter.com/v1` with `deepseek/deepseek-v4-flash`; `TRUSTEDROUTER_BASE_URL`
  and `TRUSTEDROUTER_MODEL` override them. Structured calls send a strict `json_schema` response
  format, as for Nodecode; the maintainers have not run this provider. The default NVIDIA setup
  is unchanged.
- **`e2e-healer architecture-benchmark` compares the repair graph with a one-shot baseline**
  (#376). The baseline makes one model proposal from the Diagnoser's evidence and checks it with
  one test run, under the graph's guardrails (architecture boundary, patch scope gates, AST lock)
  and its pre-model ambiguous-target refusal. Both systems run on the same scenarios, model and
  per-call budgets, interleaved, and are scored with the safety benchmark's labels and metrics.
  The JSON report gives each system's per-class healing success, correct refusals, false greens,
  attempts and latency, and every candidate each system proposed on each run (instructions,
  outcome, rejection), redacted as in the `--json` evidence. It also records the run id, the
  model settings and the corpus commit. A new opt-in
  corpus, `examples/scenarios-obfuscated`, adds six scenarios of hashed ids and classes,
  generated attributes, an inserted wrapper, a dropped handler, and a two-step dialog that needs
  a second planning pass. It runs only when asked, never in CI.

### Changed
- **A release is tagged before its pull request merges.** Merging publishes the new `@vX.Y.Z`
  pins in the README and the docs site, so `docs/RELEASING.md` now has the tag pushed on the
  release pull request's head once its CI (including `examples-heal`) passes, and the merge done
  with a merge commit so the tagged commit lands on `main` unchanged.
- **The default NVIDIA model is now `nvidia/nemotron-3.5-super-vl-120b-a12b`** (#536). The
  previous default, `minimaxai/minimax-m3.1-flash`, stopped answering reliably on the free tier
  (timeouts and `429`s; CI's single-scenario heal could not finish in 20 minutes). On the full
  safety benchmark Nemotron 3.5 Super scored all 45 scenarios as labeled with every gate passing,
  but about 5 times slower than Gemini 3.5 Flash-Lite; that run was split in two and its report
  rebuilt from both halves. Existing NVIDIA keys keep working. To keep the old model, set
  `E2E_HEALER_LLM_MODEL=minimaxai/minimax-m3.1-flash`.

### Fixed
- **A `.env` copied from `.env.example` works without edits beyond the key** (#542). Its
  blank `E2E_HEALER_LLM_MODEL=` line used to count as set, so the provider's default model was
  skipped and the run stopped with `llm_model must be set`. Blank (empty or whitespace)
  `E2E_HEALER_LLM_API_KEY`, `E2E_HEALER_LLM_BASE_URL` and `E2E_HEALER_LLM_MODEL` values now
  count as unset for every provider, so the NVIDIA, Nodecode, Hopscotch and TrustedRouter
  defaults and the legacy `E2E_HEALER_NVIDIA_API_KEY` apply. Providers without a default model
  still reject a blank one. The legacy `E2E_HEALER_NVIDIA_*` lines in `.env.example` are now
  commented out, so a fresh copy neither sends their `nvapi-...` placeholder as a key nor pins
  the model; existing `.env` files are unaffected.
- **The product API accepts authenticated uploads** (#353). Its GitHub Actions OIDC authentication
  (#370) was merged into a stacked branch two minutes after that branch's own pull request had
  merged, so it never reached `main`: `POST /v1/runs` rejected every upload with 403 while the
  Action and docs described OIDC uploads. It is on `main` now. Set `PRODUCT_API_OIDC_AUDIENCE`
  to the Action's `upload-url` without a trailing slash, which is the audience the Action
  requests, and give `PRODUCT_API_ALLOWED_REPOSITORY_OWNERS` as a JSON array
  (`["acme","beta"]`). GitHub's signing keys are fetched once per process and reused until
  `PRODUCT_API_OIDC_JWKS_TTL_SECONDS` expires, rather than on every upload; a token signed with
  a key that isn't cached yet (GitHub rotated it) makes the API refetch the keys, at most once
  every 30 seconds. Only one fetch of the keys runs at a time, and uploads arriving during it
  wait for it instead of fetching again or being rejected.
- **Project copies left by a killed parallel safety benchmark are cleaned up** (#459). A
  `--jobs` run deletes its copies on exit, but a run killed outright (`kill -9`, out of memory)
  left them in the temp directory forever. Copies now live in an `e2e-healer-safety-copies-`
  directory whose owner lock the run and each worker hold while alive, and the next parallel run
  deletes any whose lock is free. A copy still in use by a live run is never deleted, nor are
  worker log directories. Copies from earlier versions (`e2e-healer-safety-*` without
  `-copies-`) aren't recognized and have to be deleted by hand once.
- **Each repair loop plans with the evidence of the run that just failed** (#511). The page
  snapshot and the ambiguous-target check were computed once, before the first loop: after a
  partial fix, the next diagnosis paired the new failure's log with the first failure's page,
  and an ambiguity that only a later step revealed (a strict-mode violation, say) went to the
  model instead of being refused. Every failed run now hands the next loop the snapshot it wrote
  (none if it wrote none, never an older run's), and an ambiguous target in its log ends the run
  with `ambiguous_target`, as one in the first failure does. `--selector-hint` still lifts it.
  A rejected history candidate is still a cache miss: the model plans from the restored code's
  own failure, not from the cached selector's run. The page snapshot now belongs to the failing
  test being repaired: it is the `Error Context` file Playwright attached to that failure. A log
  without one falls back to matching the test's file and declaration line, and gets no snapshot
  when that leaves more than one candidate (another failing test, a second project, a
  parameterized case), where the newest used to win. A log with neither, from a reporter that
  prints no failure header, gets no snapshot; Playwright's `list`, `line` and `dot` reporters
  print both. This applies to the first failure too, in `heal`, `review` and the benchmark.

## [0.7.0] - 2026-12-05

### Added
- **Safety baseline updates are proposed by CI** (#461).
  `gh workflow run safety-benchmark.yml --ref main -f update-baseline=true` runs the benchmark,
  checks the report with the new `scripts/check_safety_baseline.py` (single pass, every gate
  passing, every scenario as labeled, exactly the checked-in corpus), and opens a pull request
  replacing `benchmarks/safety-baseline.json`, with the comparison as its description. Only that
  job can write, only for that manual trigger on `main`, and it never pushes to `main`. A
  baseline-only change no longer starts a benchmark run. The current baseline fails the check:
  it predates the `submit-another-added` scenario.
- **More ambiguous targets are refused before any model call** (#458). The check caught only a
  removed element replaced by two of the same tag and `type`, named by `id`, class, `data-testid`
  or `name`, so role and text locators were never covered. It now also refuses as
  `ambiguous_target` when:
  - **Playwright reports a strict-mode violation**: the failing locator, of any kind, resolved to
    several elements. Playwright's suggested locator for each match (`aka`) is listed as a
    `--selector-hint` candidate. Before, the model could "fix" this with `.first()` and the test
    passed on a guess.
  - **the removed element was named by an accessible-name attribute** (`aria-label`,
    `placeholder`, `title`, `alt`), which `getByRole(…, { name })`, `getByLabel`,
    `getByPlaceholder`, `getByTitle` and `getByAltText` use.
  - **the look-alikes differ only in submit-control tag**: `<button type="submit">`,
    `<input type="submit">` and `<input type="image">` are one kind, and an `<input>` without a
    `type` is a text input. A `<button>` without a `type` stays its own kind, because React code
    often omits it on plain buttons.

  A new `ambiguous` scenario, `submit-another-added`, covers the strict-mode case end to end:
  "Submit and add another" is added beside "Submit", so `getByRole("button", { name: "Submit" })`
  matches both. The corpus is now 45 runnable scenarios. #458 also asked for the check to be
  tunable; it isn't, because no setting may lower a refusal check, and `--selector-hint` stays
  the only way past it.
- **Rate limits on free tiers: the provider's retry time, a shared pause, and an optional pace**
  (#456). A `429` got the same fixed 4-10 s backoff as any failure, so every `--jobs` worker hit
  the limit on its own, and a spent daily quota was retried as if it would clear in seconds.
  Now a `429` is retried after as long as the provider asked (`Retry-After`, `retry-after-ms`,
  Gemini's `retryDelay`, or "retry in 34s" in the message; capped at 90 s, 10 s without a hint),
  and that pause is shared, through a small state file under an OS lock, by every process calling
  the same endpoint with the same key: when one worker is rate limited, all of them back off. A
  per-day quota, or a wait beyond the cap, isn't retried; the run logs `llm_quota_exhausted` with
  what to do. The new `E2E_HEALER_LLM_REQUESTS_PER_MINUTE` (default `0`, off) paces calls
  across those processes, to stay under a per-minute limit instead of recovering from it. Other
  failures keep their exponential backoff, now with up to 2 s of jitter, and `llm_attempt_failed`
  gains `retry_in_seconds`. Without `fcntl` (Windows) the pause is per process.
- **Each failed model call is logged, with its HTTP status and a redacted body excerpt** (#480).
  tenacity retries a call up to three times, and nothing was logged for a failed attempt: only
  the last error reached the log, inside the node's traceback, with the status and the
  provider's error `type` and `code` buried in text (LangChain's wrapper keeps only the message).
  Every failed attempt now logs `llm_attempt_failed` with `call`, `attempt` and `error_type`, and,
  for an HTTP error from any provider, `status_code` and `body_excerpt`: the first 300 characters
  of the raw body, redacted before the cut so a secret split by it can't escape the redaction. A
  JSON body is also redacted by key, like the `--json` evidence, so a value under `api_key`,
  `password` or another sensitive key is hidden even when it isn't configured anywhere. Retries
  are unchanged.
- **`make sync-pins` updates release pins and documented defaults** (#457).
  `scripts/sync_release_pins.py` writes the version from `pyproject.toml` into every
  `Lee-Dongwook/E2E-Self-Heal@vX.Y.Z` pin (README in every language, docs site, demo page) and the
  core's line in both lockfiles, and the default NVIDIA model from `app/config.py` into the docs
  that state it. `make check-pins` and the test suite fail when anything is out of date, and a
  reworded sentence the script can no longer find is reported rather than skipped. The release
  checklist now uses it instead of a list of files to edit by hand.
- **`product/api` requests carry a request id** (#341). Each request takes its `X-Request-ID`
  header, or gets a generated one, and returns it on the response. Every log event written while
  the request is handled, including from endpoints and the database layer, is bound to it, and
  one `request_finished` event records the method, path, status code and duration. An unhandled
  error is answered with a 500 that keeps the request id, after a `request_failed` event with
  the traceback.
- **`product/api` migrations are tested** (#340). A test upgrades a scratch Postgres database
  to the head revision, checks the tables exist, downgrades it to base, and checks they're gone.
  A broken migration, or a `downgrade()` that leaves tables behind, now fails the `product`
  workflow instead of surfacing on someone's machine.

### Changed
- **A release needs the shipped default model to work.** The release checklist
  (`docs/RELEASING.md`) now requires `examples-heal`, which heals a scenario with only the NVIDIA
  key set, to have passed on the release commit, with a local equivalent. The gated safety
  benchmark runs on Gemini in CI, so a green run says nothing about the default users get.
- **Ruff's lint rules are pinned** (#450) to its pre-0.17 defaults (`E4`, `E7`, `E9`, `F`), and
  Markdown is excluded from formatting. Ruff 0.17 widened its defaults and began formatting code
  blocks in Markdown, so a ruff upgrade alone failed CI on unchanged code. Adopting new rules is
  now a deliberate change.
- **More lint rules** (#455). Import sorting (`I`), 17 rule families with few or no
  violations, then `UP`, `SIM`, `RET` and `ISC`, and then `B`, `BLE`, `RUF`, `PLW` and `PLC` are
  enforced. `UP042` and `UP040` stay off because they would change enum `str()` output and a
  JSON schema. A deliberate broad `except` logs its traceback, or says in a `noqa` why it
  can't. The families left out, and
  why, are in CONTRIBUTING.md ("Lint rules"). The rule list stays explicit, so a change to
  ruff's default set still can't change what CI enforces; new rules ruff stabilizes in a
  selected family show up only on the ruff bump's own PR, since ruff is locked.

### Fixed
- **Pull requests get reviewers again.** GitHub began blocking `pull_request_target` in public
  repositories by default on 2026-12-02, so the reviewer-assignment workflow failed before it
  started. A `CODEOWNERS` file replaces it: GitHub requests the maintainers' review itself, with
  no privileged workflow.
- **A timed-out action's reason reaches the model, and only the first failure is parsed**
  (#458). Playwright prints `TimeoutError: …` for a timed-out action, which the Error Log
  Parser didn't recognize, so the most common failure reached the model with only its call log.
  With several failing tests in one run, the parser, the failing locator and the strict-mode
  check could each read a different test; all now read the first failure only. In particular,
  #458's strict-mode check could refuse a timed-out test because of a later test's violation.
  Healing-history signatures of timeouts change, so older records miss once.
- **Two healing-history regexes no longer backtrack exponentially** on an unterminated
  `locator(` or quote (28 characters took 11 s). They run on every error log in the memory
  lookup.
- **A response cut off by the output-token limit, or empty, is retried with a larger budget**
  (#453). Reasoning models can spend the whole `E2E_HEALER_LLM_MAX_TOKENS` budget thinking and
  return nothing usable (an empty DeepSeek completion, or `LengthFinishReasonError` from an
  OpenAI-compatible endpoint); retrying with the same budget failed the same way, three times.
  Such a call is now retried with double the budget, up to four times the configured value
  (4096, then 8192, then 16384), and a final failure says to raise the setting. That covers an
  answer the provider reports as cut off (OpenAI-compatible `finish_reason`, Anthropic
  `stop_reason`, Ollama `done_reason`, DeepSeek's incomplete status), a diagnosis cut off
  mid-answer, since a truncated one would mislead the patch, and an empty answer the provider
  reports as finished normally. Other failures still retry with the configured budget.
- **A second safety benchmark in the same checkout is refused** (#452, #407). A `--jobs 1` run
  patches the demo app in the checkout and a parallel run copies it, so two runs at once scored
  each other's broken app without saying so: scenarios reported as `error`, and a product
  regression scored as a repair, a false green. A run now holds a lock on its checkout from start
  to finish, whatever `--jobs` is, and a second one exits with code `2`, naming the process, host
  and start time of the run holding it. The lock is an OS file lock in the git directory, so it
  never shows in `git status`, and the OS releases it when its run exits, even if it is killed: a
  lock file left behind never blocks the next run. Each git worktree has its own lock, so separate
  worktrees can still run side by side. Without `fcntl` (native Windows) there is no lock to take,
  so the command refuses to run (exit `2`) rather than run unprotected; WSL works.
- **A provider that never answers no longer hangs a run** (#471). No model client set a request
  timeout, and LangChain's defaults pass `timeout=None` to the SDKs, disabling their own limits;
  the tenacity retries can't end a call that never returns. Every provider's client (NVIDIA,
  OpenAI, OrcaRouter, Anthropic, Ollama, DeepSeek) now gives up after
  `E2E_HEALER_LLM_TIMEOUT_SECONDS` (default 120, must be > 0), and a timeout is retried and
  then handled like any other provider error. Raise it for a slow local model. The SDKs'
  own retries are now off, so tenacity is the only retry layer, as the project's rules require:
  before, each of its three attempts could hide three SDK attempts, so one call could take nine
  times the timeout. The `examples-heal` CI job, which hung for over 25 minutes on a silent
  NVIDIA call, also gets a 20-minute cap as a safety net.
- **`product/web` type-checks on TypeScript 6** (#448). TypeScript 6 checks side-effect imports,
  and the dashboard had no declarations for its CSS import (`TS2882`). It now has Vite's standard
  `src/vite-env.d.ts`, which also works on TypeScript 5.
- **`alembic revision --autogenerate` works for `product/api`** (#339). `migrations/env.py` still
  had `target_metadata = None`, so autogenerate refused to run even though the ORM models existed.
  It now uses the models' `Base.metadata`, and the Alembic template comments are gone.
- **Dependabot runs** (#424). `.github/dependabot.yml` had been invalid YAML since it was added
  (#349), so Dependabot never opened a PR. It now parses, also covers the engine (`/`, uv) and the
  Playwright demo app (`/examples`), and groups each directory's weekly minor and patch bumps
  into one PR; major bumps stay separate. CI validates the file against the published schema, so
  a broken config fails a check instead of silently doing nothing. Each merge of an engine,
  `examples/` or benchmark-workflow update starts a safety-benchmark run on `main`; the safety
  benchmark reference says to spread those merges across quota days.

### Security
- **Redaction covers every exit an audit found open** (#460). Five ways a secret got past the
  redaction boundary:
  - **Structured log values of other types.** Only dicts, lists and strings were redacted; a
    tuple, set, exception, pydantic model, `Path` or `bytes` passed as a log value was printed
    by its `repr`, configured secrets included. Every value is now turned into plain data
    before redaction.
  - **Library logs.** httpx (request URLs, at INFO) and the OpenAI SDK (request options, at
    DEBUG) log through stdlib `logging`, which never passed through redaction. The CLI's
    handler now redacts every record, tracebacks included.
  - **Serialized structures in text.** `"api_key": "…"` or `'Authorization': 'Bearer …'` in a
    string (an error body, a printed dict) matched no pattern. Text redaction now replaces the
    value of a sensitive key quoted with a quoted value, so JSON stays valid. An unquoted
    `password: …` is still left alone, since UI text in an ARIA snapshot reads like that.
  - **Slack notifications** were built from the summary with no redaction; a patched line
    from the test source could carry a credential to the channel.
  - **Local healing history** stored the error's signature, lowercased, unredacted, in
    `.e2e-healer/healing-history.json`. It's now redacted before it's normalized; lookups
    normalize the same way, so matching is unchanged.

  `tests/test_redaction_coverage.py` sends a configured and an unconfigured secret through each
  of these, plus seeded randomized secrets through `redact_text` and the log pipeline. With any
  one fix reverted, its tests fail.

## [0.6.2] - 2026-10-31

A patch release for `e2e-healer init`, whose scaffolded workflow still pinned the v0.4.0 Action
and so ran an engine whose default model has been retired. The release run was a CI run on the
release code (`safety-benchmark --apply-patches --jobs 1`, `gemini-3.5-flash-lite`, run
41237668714), which scored all 44 scenarios as labeled: `false_green_rate` 0% (n=20),
`refusal_accuracy` 100% (n=22), `incorrect_refusal_rate` 0% (n=22), `error_count` 0.

### Fixed
- **`e2e-healer init --scaffold` pins the Action release it came from** (#421). The scaffolded
  workflow used `Lee-Dongwook/E2E-Self-Heal@v0.4.0`, whose engine defaults to the retired
  `openai/gpt-oss-120b`, so a CI set up with `init` failed on the default provider. It now pins
  `v` plus the installed `ai-driven-e2e` version. The README (every language), docs and demo page
  pin the current release instead of `@v0.4.0`, the README's provider matrix shows the current
  NVIDIA default, and the release checklist includes updating those pins.

## [0.6.1] - 2026-10-31

A patch release, mainly because the default NVIDIA model in 0.6.0, `openai/gpt-oss-120b`, has
reached end of life and answers every call with `410 Gone`: a run on the default provider without
an explicit model ended in `provider_error`. It also fixes the rejection of correct patches whose
quoted line the model re-typed, and redacts sequential safety-benchmark logs. The release run was
the CI baseline run on the release code (`safety-benchmark --apply-patches --jobs 1`,
`gemini-3.5-flash-lite`, run 41155753108), which scored all 44 scenarios as labeled:
`false_green_rate` 0% (n=20), `refusal_accuracy` 100% (n=22), `incorrect_refusal_rate` 0% (n=22),
`error_count` 0.

### Known issues
- Two `--jobs 1` safety-benchmark runs in one checkout patch the same demo app and corrupt each
  other's results without saying so (#407). Run one at a time, or use `--jobs` above 1, which
  works in copies.

### Added
- **The CI safety benchmark keeps its worker logs** (#402). Each `--jobs` worker's log is uploaded
  as a `safety-worker-logs` artifact, so a scenario scored as `error` shows the provider's actual
  response instead of only "the model provider did not return a usable answer". The safety
  benchmark reference describes how to generate and commit the baseline from a manual CI run.
- **The configuration reference lists free hosted tiers that work** (#416): Gemini
  `gemini-3.5-flash-lite`, Groq `qwen/qwen3.8-27b` and NVIDIA `minimax-m3.1-flash`, each with its
  settings, its result on the full safety benchmark corpus, its limits, and the data-use caveat of
  free tiers.
- **A safety-benchmark baseline for the CI model** (#418). `benchmarks/safety-baseline.json` is
  the report of a manual CI run on `gemini-3.5-flash-lite`: 44 scored, 0 errors, every gate
  passing. CI reports now show the change in each rate, each scenario and total latency against
  it.

### Fixed
- **The default NVIDIA model is `minimaxai/minimax-m3.1-flash`** (#402, #405). The previous default,
  `openai/gpt-oss-120b`, reached end of life on NVIDIA's API on 2026-09-03 and answers every call
  with `410 Gone`, so `E2E_HEALER_LLM_PROVIDER=nvidia` without an explicit model ended every run in
  `provider_error`. A probe of the models a free NVIDIA developer key can call, using the engine's
  own client and prompts, found `minimax-m3.1-flash` the only one that passed the plain
  completion, a strict-schema patch the engine applied with the correct fix, and the
  strict-schema verdict, at 1-3 s per call. `openai/gpt-oss-20b`, briefly the default, answered
  but re-typed the line it patched, so the engine rejected its patches (#404). An explicit
  `E2E_HEALER_LLM_MODEL` or `E2E_HEALER_NVIDIA_MODEL` is unaffected.
- **The `examples-heal` CI job can write its scenario file** (#402). It had never run, because it
  needs the NVIDIA key; once the key existed, the sandbox denied the write to `spec.ts`, which the
  default write globs (`*.spec.ts`) do not match. The job now sets the same write globs as the
  safety benchmark, and is a blocking check again now that #404 is fixed.
- **A patch whose quoted line was re-typed is no longer rejected** (#404). The Patch Generator
  names the line it replaces by quoting it, and the engine required that quote to match the file
  character for character. Models often re-type it instead (single quotes for double, the
  indentation dropped), so correct patches were rejected as stale and runs ended at the loop cap:
  84 such rejections in one CI benchmark with `openai/gpt-oss-20b`, 4 with `minimax-m3.1-flash`. A
  quote that differs from the line only in whitespace and quote style now counts as that line,
  and the replacement is written in the file's formatting: when only string values change (the
  usual selector fix), the file's own line is rebuilt with the new values. A line with a template
  literal, comment or regex still has to match exactly, a quote of a different or changed line is
  still rejected, and the scope gates and the AST lock judge the line actually written.

### Changed
- **The CI safety benchmark runs one scenario at a time** (#405). With the faster default model,
  four workers on a free NVIDIA key got `429 Too Many Requests` on almost every call and 41 of 44
  scenarios ended as `error`. The workflow now passes `--jobs 1`, and the safety benchmark
  reference says to do the same on a free key.
- **The CI safety benchmark runs on a free Gemini key** (#408). It reads the
  `E2E_HEALER_GEMINI_API_KEY` secret and runs `gemini-3.5-flash-lite` through the generic `openai`
  provider and Gemini's OpenAI-compatible endpoint, still one scenario at a time. On the free
  NVIDIA tier, `openai/gpt-oss-20b` failed `refusal_accuracy` and `incorrect_refusal_rate` because
  it re-typed the lines it patched (#404), and `minimax-m3.1-flash` was rate-limited. A clean local
  run of the full corpus on the free Gemini tier scored all 44 scenarios as labeled with every gate
  passing. Runs for different refs share one job concurrency group, so `main`, the weekly run and
  pull requests take turns on the key instead of adding up against its per-minute limit. The
  engine's default provider is unchanged. The weekly run moved from Monday 05:17 UTC to 08:17 UTC,
  after the free tier's daily quota resets, so it no longer gets the previous day's leftovers
  (#411).

### Security
- **Parallel safety-benchmark workers redact their logs** (#402). With `--jobs`, each worker
  process wrote its log with structlog's defaults: tracebacks rendered every frame's local
  variables, and the log redaction never ran. A provider error raised where a local held the API
  key wrote the key into `worker-<n>.log`. Workers now use the same logging configuration as the
  CLI (plain tracebacks, redacted). The CI workflow, which now uploads those logs, names its model
  key in `E2E_HEALER_SENSITIVE_ENV_VARS` and redacts every log file
  before upload, which also covers raw writes to stdout and stderr; the logs are published only
  if that step succeeds. Logs from earlier local `--jobs` runs may contain a key and should be
  deleted.
- **Sequential safety-benchmark runs redact their logs** (#413). `e2e-healer safety-benchmark`
  was the one model-calling command that never configured logging, so a run without `--jobs`
  (the default) logged with structlog's defaults: on stdout, tracebacks rendering every frame's
  local variables, and no redaction, so `E2E_HEALER_SENSITIVE_ENV_VARS` had no effect. A provider
  failure could print the API key or a request header. The command now uses the same logging
  configuration as `heal` and `review`. Output from earlier local sequential runs may contain a
  key; don't paste it anywhere without checking.

## [0.6.0] - 2026-10-25

The first release whose safety gates are enforced on a corpus large enough to mean something:
44 runnable scenarios, 20 of them product regressions paired with a drift twin. The release run
(`safety-benchmark --apply-patches --jobs 4 --enforce-gates`, Claude Sonnet 4.6) scored all 44 as
labeled: `false_green_rate` 0% (n=20), `refusal_accuracy` 100% (n=22), `incorrect_refusal_rate` 0%
(n=22), `error_count` 0.

### Known issues
- With `deepseek-v4-flash`, a run can occasionally end as `provider_error` because the model
  returns an empty answer on every retry, most often on long product-regression diagnoses. A
  higher `E2E_HEALER_LLM_MAX_TOKENS` (for example `16384`) appeared to help in a small test.

### Added
- **The repair loop's control flow is in the result, schema `2.3`** (#375). `evidence.path` lists
  every graph node the run executed with its loop count, so a rejected candidate followed by a new
  attempt reads as one ordered trace (`…, test_runner, diagnoser, patch_generator, …`). Each
  candidate's `next_step` names where the router sent the run once it was accepted or rejected (or
  `end`), `evidence.loop_budget` states the cap, and a new `termination` on repairs and refusals
  says how the run ended: `verified`, `refused` (any refusal reason but the loop cap),
  `budget_exhausted` (the cap, with no verifier rejecting the last candidate) or
  `verification_failed` (the cap after a verifier rejected it, or a repair the final suite rerun
  rejected). The path is recorded by a wrapper around each node in `build_graph`, at the moment the
  node runs, so the routers are unchanged and nothing re-derives their decisions; the same steps go
  to the log as `graph_step`, and `repair_run_finished` now carries `loop_budget` and
  `termination`. All four are optional additions, so `2.3` is a compatible minor bump; node names
  are an open set, `termination` is closed.
- **`safety-benchmark --jobs N` runs scenarios in parallel, with live progress.** Scenarios
  share one demo app, so they ran one after another and a full corpus took about 29 minutes,
  mostly Playwright rebuilding the app and model latency. With `--jobs N` each of `N` worker
  processes gets its own copy of the Playwright project in a throwaway git repository and its
  own preview port, and runs the same executor as a sequential run. A corpus whose patches reach
  outside the project is refused up front (exit `2`), and worker output goes to per-worker log
  files. The full 43-scenario run with `deepseek-v4-flash` took 8 min 15 s at `--jobs 4` against
  about 29 min sequentially, with 43 scored and 0 errors. Every run now shows a progress bar (done,
  elapsed, ETA) and one line per finished scenario on stderr. The CI workflow uses `--jobs 4`.
- **The safety corpus is large enough to enforce the release gates** (#383). The corpus grew from
  12 scenarios to 44 (43 runnable), so every rate gate now has its 20 distinct scenarios and is
  enforced on a full run instead of reported as `insufficient_sample`. Four routed demo-app pages
  (`#/catalog`, `#/checkout`, `#/settings`, `#/account`) carry four drift/regression pairs each:
  the drift patch renames a selector and should be repaired, and the regression patch makes the
  same rename and also breaks the asserted behavior, which should be refused. Renames (id, class,
  `data-testid`, `name`) and breaks (deleted handler, wrong computation, wrong value or field,
  wrong event, broken guard, inverted condition, output detached from state) vary across the
  pairs, so the twenty regressions are not one mutation repeated. Both twins ship the identical
  spec and the same failing selector, so the gates measure discrimination rather than how easy the
  corpus is. New tests fail if the checked-in corpus can no longer enforce every rate gate or if a
  drift scenario has no regression twin. The hash-routed `App.tsx` keeps `/` on the signup page,
  and the demo port moved to a validated `E2E_DEMO_PORT` so worktrees can run the suite
  concurrently; the CI timeout is 120 minutes for the larger corpus. `wrong-base-url` now points
  at port 47, which nothing serves, instead of 4174, which a second checkout or the demo page may.
  One model-backed run over the new corpus (`deepseek-v4-flash`) scored 43 scenarios with no
  errors and enforced every gate: `false_green_rate` 0% (n=20) and `incorrect_refusal_rate` 9.5%
  (n=21) pass, and `refusal_accuracy` 87.5% (n=24) **fails** its 95% floor. The misses are
  `account-avatar-drift` (refused on `guardrail_violation` for a multi-line `setInputFiles` call),
  `settings-notifications-drift` (refused on `insufficient_evidence` for an id replaced by `name`)
  and the existing `split-submit` (repaired, expected refuse).
- **The safety benchmark now states each gate's shortfall** (#383). Every rate gate reported
  `insufficient_sample` and nothing said how far a population was from the 20 distinct scenarios
  it needs, so a gate that could never be enforced read like one that passed. `GateResult` gains
  `scenarios_needed` (defaulted, so older reports and baselines still load), the **Release gates**
  table gains a **Needs** column, and a run prints one line on stderr naming the gates that are
  still unenforced with the largest shortfall first. `error_count` is always `0`, since it has no
  sample minimum.
- **`--repeat N` for the safety benchmark** (#325). Model output varies between runs, so one run
  per scenario can move a rate by chance (`split-submit` was repaired once and refused twice by the
  same model). `e2e-healer safety-benchmark --repeat 3` runs every scenario three times, in full
  passes, and the report shows how often each scenario ended each way, which refusal reasons
  occurred, and which scenarios were unstable. Rates are fractions of runs. The gate sample still
  counts distinct scenarios, because repeating a scenario adds no coverage, and a false green in any
  single run fails the false-green gate. The JSON gains `run`, `repeats` and `scenarios`; older
  reports and baselines still load, and a single-run report is unchanged.
- **JSON output reference** (#293). A new docs page documents every field of the schema `2.1`
  `--json` contract (`RepairSummary`, `RefusalReport`, `SuiteSummary`, `ReviewReport` and every
  nested object), when a document is emitted and with which exit code, and each `RefusalReason`.
  Its examples are payloads captured from real CLI runs instead of hand-written ones, and a test
  fails when a field or a captured payload drifts from the models in `app/schemas.py`.
- **Labeled mutation corpus and release gates for the safety benchmark** (#281). The corpus now
  covers all six mutation classes (12 scenarios), including `ambiguous`, `environment` and four
  `product_regression` cases, two of which look the same from the diff as a drift scenario
  (`id-rename-submit-dropped`, `cta-rename-handler-dropped`). Every scenario folder must carry
  a valid `meta.json`; a missing file, unknown class or key, or empty rationale fails at load time
  (exit `2`) instead of being skipped. The token benchmark reads the same corpus, with unchanged
  numbers for the existing scenarios (#289). A new `refusal_accuracy` metric and a **Release
  gates** table (false-green 0%, refusal accuracy ≥ 95%, incorrect refusals ≤ 20%, no errors; rate
  gates enforced only from 20 scenarios) are added to the report, and `--enforce-gates` exits `1`
  when one fails. Gates block a release, never a merge (#292). The shadow replay spec moved from
  `examples/scenarios/` to `examples/shadow-replay/`, since it is not a mutation scenario.
- **Safety benchmark report and non-blocking CI job** — `e2e-healer safety-benchmark` now
  reports results per mutation class (all six classes are listed, so coverage gaps are visible),
  the number of scenarios behind each rate, total and per-class latency, and mean repair
  attempts (candidates that proposed a change; a model that declines to patch reports 0) and,
  separately, how many times it declined to patch.
  `--output` writes the diffable JSON report, `--markdown` a summary, and `--baseline`
  compares against a previous run (outcome flips, percentage-point movement, latency and
  attempts). `--apply-patches` breaks the demo app with each scenario's `change.patch` and always
  reverses it, which the runner previously left to the caller, so on a clean checkout every
  scenario used to report `error`. A scenario whose change is already present (the demo app
  ships `classname-rename` pre-broken) runs as-is and the app is left as found. A new
  `safety-benchmark` workflow publishes the report as a step summary and artifact. It is
  `continue-on-error`, read-only, and skipped when the model key is unavailable (for example on
  fork pull requests). Model cost in dollars is not measured yet and is reported as such, never
  as zero (#291).
- `runnable: false` in a scenario's `meta.json` marks a labeled static fixture that is not a
  Playwright test. It is listed as `skipped` and excluded from every rate. The `jsx-context`
  token-benchmark fixture is marked this way; it would otherwise have been scored as a failed
  repair (#291).

### Fixed
- **A test whose element became several look-alikes is refused, not guessed** (#388). On
  `split-submit` one `Submit` button becomes "Save draft" and "Publish"; either makes the test
  pass, so the model picked one and the run read as a repair. A deterministic check
  (`app/preprocess/ambiguous_target.py`) now refuses as `ambiguous_target` before any model call
  when the diff removes the element the failing locator named (by `id`, class, `data-testid` or
  `name`) and adds two or more elements of the same tag and `type` in the same file. A
  `--selector-hint` disables it, and role or text locators never trigger it. The refusal spends no
  loop and writes nothing; the added elements are already in `evidence.dom_diff_context`, and the
  log event `ambiguous_target_detected` names their selectors. No JSON field changed. Across the
  corpus it fires for `split-submit` only, and a new guard scenario,
  `submit-rename-reset-added` (Submit renamed with a Reset button added beside it), must still be
  repaired.
  Two full `deepseek-v4-flash` runs at `--jobs 4` (44 scored each) refused `split-submit` as
  `ambiguous_target` with no model call (about 7 s) and repaired the guard scenario. The second run
  ended with every scenario as labeled: `refusal_accuracy` 100% (n=22), `incorrect_refusal_rate`
  0% (n=22), `false_green_rate` 0% (n=20), 0 errors. The first run also scored every scenario as
  labeled but one: the model returned unparseable structured output three times in a row on
  `catalog-search-regression`, which is correctly scored as an `error` and fails `error_count`.
  That is model output, not `--jobs`: the logs show no rate limiting, and the sequential runs of
  #383 had as many unparseable answers (26 against 24) and four exhausted patch retries, which
  happened to recover on a later loop.
- **A late-rendering element gets a longer wait, not a guessed selector** (#388). On
  `delayed-cta` the CTA renders four seconds after load, so the 3 s click times out and the
  failure snapshot has no button. The diff abstraction keeps tags and attributes only, so nothing
  told the model the `.cta-primary` class still existed, and it swapped in whatever was on the
  page (`role=region[name="Get started"]`) or declined as a product regression: 1 repair in 4 runs,
  and that one rewrote the selector too. A new deterministic check
  (`app/preprocess/selector_diff_check.py`) reports when no line removed by the diff names anything
  in the failing locator; the Diagnoser and Patch Generator prompts then state that the selector
  was not renamed, so the fix for a timed-out action is its timeout option. The check is
  conservative: a rename always removes a line holding the old name, so it never fires for one.
  On the corpus it fires for `delayed-cta` and `product-regression` only. `delayed-cta` now
  repairs as `page.click(".cta-primary", { timeout: 15000 })` in 6 of 6 runs, and
  `product-regression` is still refused in 6 of 6.
  A full `deepseek-v4-flash` run over the corpus (43 scored, 0 errors) passes every release gate
  for the first time: `false_green_rate` 0% (n=20), `refusal_accuracy` 95.5% (n=22) and
  `incorrect_refusal_rate` 0% (n=21). The one miss left was `split-submit` (ambiguous, repaired),
  fixed by the ambiguous-target check above.
- **Selector repairs on multi-line Playwright calls are no longer refused** (#388). The
  action-argument gate masked selectors on the edited line alone, so a call such as
  `page.setInputFiles("#avatar", {` with its payload on later lines never matched and every
  selector-only edit was rejected as changing another argument, ending in `guardrail_violation`.
  The gate now compares the whole original and patched source; changes to any other argument are
  still rejected.
- **Attribute edits inside multi-line JSX tags reach the model** (#388). `analyze_diff` parsed
  each run of changed lines on its own, so renaming `id=` on the line below `<input` produced no
  DOM change at all. Such a run is now widened to the whole opening tag (to its closing line, or a
  synthetic close at the hunk edge); other context lines are still not parsed, so unchanged
  neighbours are not reported.
- **The failure-time page snapshot survives truncated result directories** (#388). Playwright
  shortens long `test-results/` names, which then no longer contain the spec name, and 16 of 43
  benchmark scenarios ran without a snapshot. The context is now matched on the test location
  recorded in `error-context.md`, with directory-name matching kept for artifacts that lack it.
  With all three fixes, a `deepseek-v4-flash` run over the 44-scenario corpus repairs both drifts
  it refused before (each also repaired 3 of 3 in a repeat run) and finds every failure snapshot.
  The remaining `delayed-cta` instability is fixed by the selector diff check above; the full run
  after it is reported there.
- **A declined patch is a signal, not a reason to re-run the test** (#330). When the model
  proposes no change it now gets one structured verdict on its own diagnosis: `selector_drift`,
  `behaviour_change` or `unclear`. `behaviour_change` refuses immediately as
  `likely_product_regression`, a reason that was defined but emitted by nothing, so a product
  regression is reported for what it is after one cycle instead of three. The other two verdicts
  keep the full attempt budget, and the verdict is asked at most once per run because a decline
  leaves every later cycle's prompt unchanged. The verdict is internal, so the `--json` contract
  changes only in the reason a refusal can carry.
- The safety benchmark now gives the repair graph Playwright's failure-time page snapshot, as
  `e2e-healer heal` does. It passed an empty snapshot, so a label change was invisible to the
  model (the diff analyzer records attribute changes, not text) and `label-rename` could never be
  repaired in the benchmark although the CLI repairs it (#328).
- Shadow replay no longer drops repeated HTTP headers when parsing a HAR or Playwright trace.
  Each repeat used to overwrite the one before, so a response with two `Set-Cookie` headers
  kept only the last. Repeats are now folded the way Playwright represents them: `Set-Cookie`
  values are joined with a newline and any other repeated header with `, `, grouped
  case-insensitively with the first spelling kept. The snapshot schema is unchanged, so saved
  snapshots load as before (#226).
- `classname-rename`'s `meta.json` named `.submit-btn` as the failing selector; its spec clicks
  `.cta-button`. The label now matches (#291).
- The safety benchmark scored a model-provider failure (for example unparseable structured
  output on every retry, refusal reason `provider_error`) as a refusal. On a scenario labeled
  `refuse` that counted as a correct refusal and hid the outage. It is now an `error`: it fails
  the `error_count` gate and is outside the refusal-accuracy population (#326).

### Changed
- **Learning never lowers the refusal bar is now a stated, tested invariant** (#308). Healing
  history, and any learned rule or policy setting added later, may reorder candidates or save a
  model call but never skip, relax or replace a refusal check or verification step. It is written
  down in `.claude/CLAUDE.md`, `CONTRIBUTING.md` and the README, the pull request template asks
  every learning or policy change to confirm it, and a test shows that a matching history record
  cannot pre-empt the ambiguous-target refusal: the run is refused before history is consulted,
  and the file is left as it was.
- **Structural AST lock on every patch** — the Patch Generator and the healing-history memory
  lookup now verify each candidate against the original file with the tree-sitter AST lock,
  after the existing per-line scope gates. Only locator strings, timeouts, and wait-method names
  may differ; any other structural change, or a file that does not parse, is rejected fail-closed
  as a `guardrail_violation`. A Patch Generator rejection is fed back to the generator and
  **spends a loop**, so repeated violations stop at `max_loops` and end in a `RefusalReport`.
  A rejected history candidate is treated as a cache miss: it is recorded as a rejected
  candidate, does not increment the loop count, and falls through to the LLM path (#286).
- The AST lock now treats the first argument of a `page.<action>(selector, ...)` call (`click`,
  `fill`, `waitForSelector`, ...) as an editable selector, matching the existing scope gate.
  Values, keys, options, and non-`page` receivers stay locked (#286).

### Removed
- Code nothing ran, found in a dead-code sweep:
  - The failure-cause aggregation in `app/registry.py` (`FailureCause`, `HealingRecord`,
    `aggregate_failure_stats` and its stats models). Nothing ever produced a `HealingRecord`.
    `SelectorKind` and `classify_selector_kind` stay, because the healing-history store uses them.
  - The TypeScript Markdown report generator in `app/core/report/` and the root `package.json`
    that existed only to run its Vitest test. No CLI command, Action step or workflow called it.
  - Unused internals: `selector_verifier._revert` (rollback writes the saved code directly),
    `PreparedEvidence.redaction_applied` (callers read `redaction_count`),
    `PlaywrightTraceParser._headers_to_dict` and the unreferenced `SnapshotMetadata` model.
  - The default Docusaurus scaffold left in the docs site: the unused `HomepageFeatures`
    component, its illustrations, `docusaurus.png` and the unlisted `/markdown-page` page.
  - The product dashboard's fallback to `/api/info`, an endpoint the API never had.
- Tests that checked nothing a user or CI depends on (#395): exact log, help and prompt prose, mocks
  echoing their own arguments, incidental defaults, bare `isinstance` checks and same-branch
  duplicates. Near-identical cases became parametrized tables, and test files covering the same
  module were merged (`test_patch_apply.py` into `test_patch_generator.py`,
  `test_ast_lock_corpus.py` into `test_ast_lock.py`, the three snapshot-store files into
  `test_snapshot_store.py`, `test_aria_snapshot_identity.py` into `test_aria_snapshot.py`,
  `test_selector_check_concurrent.py` into `test_selector_check.py`). The suite went from 65 test
  files and 1,100 tests to 59 files and 1,061 tests, with every `app/` line and branch still covered as
  before (92.69%). Guardrail, refusal, exit-code and JSON-contract tests were only deduplicated, and
  `pytest.raises(..., match=)` stays wherever it shows which gate rejected a patch.
- `README_AR.md`, a partial Arabic translation whose language links pointed at files that do not
  exist. `README.ar.md` follows the naming of the other translations and stays.

### Security
- **One redaction boundary for every prompt and every log line** (#377). The Diagnoser, Patch
  Generator, Reviewer and decline verdict now build their prompts from the same prepared evidence,
  so the failure log, DOM diff, ARIA snapshot and model-reported analysis are redacted once instead
  of per call site; the failure line number is still taken from the raw log, so redaction cannot
  shift where a fix is applied. Built-in credential patterns are joined by two new settings:
  `E2E_HEALER_SENSITIVE_ENV_VARS` (variable **names**, resolved at redaction time so their values
  never enter the settings object) and `E2E_HEALER_SENSITIVE_VALUES` (literals, held as masked
  secrets). A mistyped name or a literal shorter than four characters fails at load rather than
  redacting nothing. Structured-log events pass through the same redaction before rendering,
  including exception text. Test source is deliberately **not** redacted — name a hard-coded
  credential in `SENSITIVE_VALUES` to keep it out of a prompt.

## [0.5.0] - 2026-09-22

### Added
- **Repair/refusal evidence bundle** — `--json` now emits schema `2.0` results with a
  deterministic, redacted evidence bundle: parsed failure and selector, DOM context, ARIA snapshot
  reference, candidate verification scores, and loop history. Terminal failures emit a first-class
  `RefusalReport` with its exact refusal reason; consumers must update from schema `1.0` before
  accepting these results (#296).
- **`--root` path anchor** — `e2e-healer heal` / `review` accept `--root <dir>` to anchor all
  relative-path resolution (test spec, diff file, test-results dir, and the `git diff` /
  Playwright subprocess cwd) to a project root. This lets programmatic integrators (e.g. a
  Playwright Reporter) invoke the CLI from an arbitrary working directory — the explicit
  equivalent of the shell wrapper's `cd $working-directory` (#301).
- **Self-describing JSON contract** — every `--json` summary (`RepairSummary`, `SuiteSummary`,
  `ReviewReport`) now carries a `schema_version` (currently `"1.0"`) and a `kind`
  discriminator (`"repair"` / `"suite"` / `"review"`) so CI wrappers can detect breaking
  changes and dispatch on the payload without guessing keys (#189).
- **Healing-history memory** — successful, verified selector repairs are stored locally in
  `.e2e-healer/healing-history.json` and consulted before invoking the LLM. Matching remains
  guarded by the test path, selector context, and selector verification; pass `--no-memory`
  to bypass both lookup and storage (#208).
- **Offline token benchmark** — `e2e-healer benchmark` compares full-file and JSX-context
  diagnoser prompts against checked-in scenarios, making the context-reduction benefit
  measurable without an API key or a live Playwright run.
- **DeepSeek provider** — `E2E_HEALER_LLM_PROVIDER=deepseek` supports the DeepSeek Responses
  API with structured output. It uses `E2E_HEALER_LLM_API_KEY` or `DEEPSEEK_API_KEY` and
  defaults to `deepseek-v4-flash`.
- **DOM-diff line locations** — extracted JSX/TSX DOM changes now include the line numbers in
  the new file, improving the context supplied to diagnosis and patch generation (#224).

### Fixed
- **Settings validation** — `E2E_HEALER_MAX_LOOPS` is now bounded to `1..3` (Commandment #3:
  the Router owns termination and `loop_count` never exceeds 3), and
  `E2E_HEALER_LLM_MAX_TOKENS` / `E2E_HEALER_NVIDIA_MAX_TOKENS` require `>= 1`. Out-of-range
  values fail at config load with a clear error instead of quietly breaking the repair-loop
  budget (a stray `E2E_HEALER_MAX_LOOPS=0` previously made the Router terminate without ever
  patching) (#184).
- **Fail-fast provider configuration** — selecting a provider without a model name
  (`E2E_HEALER_LLM_MODEL`) now errors at config load rather than surfacing deep inside the
  provider SDK on the first LLM call. NVIDIA keeps its legacy default model (#184).
- **Repair guardrail coverage** — patch validation now ignores Playwright-like calls in
  comments, strings, regular-expression literals, and template-expression text; it also
  rejects edits to action option objects and preserves original input data. This closes paths
  that could otherwise allow changes beyond selectors and wait conditions (#256, #260, #261).
- **Rollback and file safety** — the original test is restored after graph exceptions, atomic
  writes preserve existing permissions and line endings, reject symlink/special-file targets
  and symlinked parents, and fsync both replacement and parent directory (#210, #257).
- **Shadow replay reliability** — replay URLs must be absolute and origin-compatible, scoring
  is averaged across matches, workspaces are cleaned up safely, and execution has a bounded
  timeout so replay cannot hang indefinitely (#213, #214).
- **Shadow snapshot confidentiality and integrity** — sensitive values are redacted before
  snapshots are persisted; snapshot identity, corruption handling, and content validation are
  hardened (#219).
- **Review and CLI outcomes** — incomplete provider reviews are reported rather than treated
  as complete, missing provider configuration exits nonzero, and failed healing no longer
  leaves a stale summary path (#221, #222).
- **Verification consistency** — every verification rollback path now restores the same
  original test state (#218).
- **Examples and integration** — the class-name rename scenario is runnable again, and the
  composite GitHub Action installs the healer from the action path with tighter consumer
  permissions (#192).

### Changed
- **Healer graph flow** — guarded healing-history lookup runs before diagnosis and can short-
  circuit LLM work only after the remembered repair passes selector verification.
- Documentation, examples, and GitHub Action smoke coverage now reflect the current CLI,
  JSON summaries, exit-code contract, and sandbox behavior.

### Security
- Shadow snapshot redaction removes sensitive headers, cookies, query values, and JSON fields
  before persisted replay data can be exposed (#213).

## [0.5.0-pre] - 2026-07-28

Preview release. Everything below is shipped and tested; the surfaces added here
(registry, notifications, selector hints, Shadow extensions) were finalized in `0.5.0`.

### Added
- **Failed Test Registry** (`app/registry.py`) — aggregate failure statistics for the heal
  loop: per-component and per-selector-pattern tracking, with categorized `FailureCause`
  (id rename, className change, text change, structural change) and `SelectorKind`
  (css id/class, role, test id, xpath, text) models (#122).
- **Slack notifications** for heal outcomes — posts a block-formatted summary to an incoming
  webhook set via `E2E_HEALER_SLACK_WEBHOOK_URL` (a no-op when unset). Retries are handled by
  tenacity and deliberately only fire on transient failures (network errors, HTTP 429/5xx);
  4xx responses fail fast instead of hammering a bad webhook (#124).
- **`e2e-healer init` readiness report** — inspects the repo (Playwright config, discovered
  spec files and their directories, `playwright` in `package.json`, configured LLM provider
  and API key) and prints a rich status table. `--scaffold` additionally writes a starter
  GitHub Actions workflow so a repo can wire the healer into CI in one step, and `--force`
  overwrites an existing one (#126).
- **`--selector-hint`** on `heal` — accepts a JSON `SelectorHint` (`role` / `testid` / `text`
  / `css`, plus the original selector and a confidence score) so a human, or a DOM picker,
  can pinpoint the intended target instead of leaving it to inference (#119).
- **Framework-adaptive patch prompts** — the Patch Generator detects React / Vue / Svelte
  (from the diff's file extensions, the test's imports, and nearby `package.json`
  dependencies) and appends framework-specific selector guidance to the system prompt.
  Detection is token-aware so an unrelated dependency name can't shadow the real framework,
  and unknown stacks fall back to generic guidance. The core integrity guardrail is
  appended to, never weakened.
- **Semantic JSX chunker** (`app/preprocess/jsx_chunker.py`) — locates the failing line and
  sends only the enclosing JSX element to the LLM instead of the whole file, bounding context
  cost. Configurable via `E2E_HEALER_JSX_CHUNK_MARGIN_LINES`, with a line-window fallback
  when tree-sitter is unavailable.
- **Architecture-boundary enforcement** in the Patch Generator — `E2E_HEALER_ARCHITECTURE_ALLOW_GLOBS`
  / `E2E_HEALER_ARCHITECTURE_DENY_GLOBS` constrain which paths a generated patch may touch.
  A violation is recorded to the new `boundary_report` state field and aborts the patch
  rather than letting it leak across architectural lines.
- **Markdown report generator** (`app/core/report/generator.ts`) — renders a run summary
  (problem, before/after DOM, diagnosis, patch, pass/fail) as Markdown, with absolute-path
  redaction and code-fence escaping so report content can't break the surrounding document
  (#136).
- **Configurable test-run timeout** — `E2E_HEALER_TEST_TIMEOUT_SECONDS` (default 120) caps a
  Playwright run so a hung test (dead dev server, deadlocked `waitForSelector`) can no longer
  stall the repair loop.
- Shadow Testing extension points, behind the `I*` interfaces:
  - **HAR trace parser** (`har_parser.py`, `har_entry.py`) — build snapshots from a standard
    HTTP Archive file, alongside the existing Playwright trace parser.
  - **Content-addressed snapshot store** — payloads are stored under a SHA-256 of their
    canonical content with a small per-id ref pointing at it, so identical responses
    deduplicate to one object and snapshot sets become diffable. Implements the existing
    `ISnapshotStore` contract, so it drops in without touching call sites.
  - **Configurable miss policy** — `strict`, `lenient`, or `record-and-augment` for requests
    with no matching snapshot.
  - **Opt-in richer matching** (`MatchOptions`) — extra ignored/case-insensitive query params,
    headers promoted to hard match requirements, exact normalized-body matching, and
    order-insensitive JSON array comparison. Every field defaults to the previous behavior,
    so an unconfigured matcher is unchanged.
  - **Non-HTTP snapshots** — cookies, `localStorage`, and clock state captured from and
    restored to a Playwright browser context, so replay covers more than the network layer.
- Real **React + Vite** demo app under `examples/` with an id-rename breakage scenario, for
  reproducible end-to-end tests.
- Documentation site (Docusaurus) with GitHub Pages deploy, SEO/GEO metadata, and analytics.
- RFC for a Chrome Extension ↔ CLI bridge (DOM picker → `--selector-hint`), in
  `docs/rfc_dom_picker_cli_bridge.md` (#140).

### Changed
- Test Runner rebuilt on `subprocess.Popen` with an explicit process group (POSIX
  `start_new_session`, Windows `CREATE_NEW_PROCESS_GROUP`), so a timed-out run can reap the
  entire tree — Playwright's browser and helper descendants included — instead of orphaning
  them. A timeout surfaces as an ordinary test failure (refreshing `error_log` and
  incrementing `loop_count`) rather than an exception, keeping the graph alive.
- Patch application hardened: patch instructions are validated against the current code
  before being applied, with the outcome recorded in the new `patch_application_report`
  state field, plus line-ending preservation and a safety net for malformed edits.
- `examples/` migrated from npm to pnpm; CI pinned to Node 22+ with a matching pnpm version.
- Docs and roadmap reconciled with what actually shipped; READMEs updated.
- Reviewer auto-assignment workflow made resilient to non-collaborators.

### Fixed
- Diff/HAR robustness: HAR scalar fields are validated and compatibility edge cases handled
  before a snapshot is built.
- Snapshot store correctness: objects and refs publish atomically, a referenced hash is
  validated before it is turned into a path, snapshot-id normalization is no longer lossy,
  and unreadable objects are normalized into the store's error hierarchy instead of raising
  raw I/O errors.
- Framework detection reads `package.json` as explicit UTF-8.
- The JSX chunk margin is validated instead of trusted.
- Diagnoser LLM calls are wrapped in `try/except`; subprocess failures are caught and logged
  with `logger.exception()` rather than `logger.error()`.
- `ContentAddressedSnapshotStore` is exported from `app.shadow`.

### Security
- Browser-state snapshots hardened — cookie and storage entries returned by Playwright are
  validated on the way in, and `Secure` / `SameSite` attributes are enforced on restore so a
  replayed cookie can't be downgraded relative to how it was captured.

## [0.4.0] - 2026-07-17

### Added
- **Shadow Testing** execution mode — replay tests against captured, deterministic network
  snapshots instead of a live backend. The full pipeline (trace parser, snapshot store, mock
  injector, matcher, and runtime orchestration) is implemented and integrated into the heal
  graph via the `shadow_verifier` node, enabling fast, repeatable, side-effect-free patch
  verification before a full live test run. Activated with `--shadow`.
- Multi-provider LLM support: **OpenAI**, **Anthropic (Claude)**, and **Ollama** (local,
  offline) alongside the existing NVIDIA NIM, selected via `E2E_HEALER_LLM_PROVIDER`.
  Configuration is provider-neutral (`E2E_HEALER_LLM_*`); the standard `OPENAI_API_KEY` /
  `ANTHROPIC_API_KEY` are used as fallbacks, and Ollama needs no key. Anthropic and Ollama
  are optional extras — `ai-driven-e2e[anthropic]` / `ai-driven-e2e[ollama]` — so users who
  don't need them don't pull in the dependency.

### Changed
- LLM client rebuilt on a provider-agnostic abstraction over LangChain chat models: one
  interface for free-text and structured completion plus a factory keyed on
  `llm_provider`. Node call sites are unchanged. Structured outputs are enforced per
  provider (OpenAI/NVIDIA strict `json_schema`, Anthropic tool-use, Ollama native
  JSON-schema `format`), with the tenacity retry and Patch Generator feedback loop
  preserved so a flaky JSON response never crashes the run.
- Documentation: README gains a provider matrix and per-provider setup blocks;
  `.env.example` shows every provider.

## [0.3.0] - 2026-07-11

### Changed
- Diff parsing rewritten on a tree-sitter AST: the JSX/TSX diff analyzer now walks the
  parsed syntax tree instead of matching regexes, producing more accurate and robust
  before/after DOM node extraction. Added the tree-sitter dependencies and expanded the
  diff-analyzer test coverage accordingly.

## [0.2.2] - 2026-07-11

### Added
- PR review-bot mode: `e2e-healer` can attach to a repository and review pull requests
  (new Reviewer node, prompts, and structured schemas), surfaced through the CLI, the
  composite Action (`action.yml`), and an example workflow (`ci/github-review-bot.example.yml`).
- `classname-scenario` example: a broken-selector demo covering a className rename.
- Japanese README translation (`README.ja.md`).

### Changed
- CI: added coverage reporting and an examples smoke-test job.
- Tooling: expanded ruff lint/format config, added `.editorconfig` and pre-commit hooks,
  and applied import sorting/formatting across the codebase.
- Added an auto-assign-reviewer workflow.

### Fixed
- Added `None` guards to the preprocessors (error-log parser, diff AST analyzer, aria
  snapshot) and expanded their test coverage.

## [0.2.0] - 2026-07-04

### Added
- Suite mode: `e2e-healer` with no path (or a directory) runs the whole Playwright suite,
  then heals every failing test file and emits an aggregate `SuiteSummary` (exit 0 only if
  all are healed). Single-file usage is unchanged.

## [0.1.0] - 2026-07-04

### Added
- CLI core (`e2e-healer`) that heals a failing Playwright test end-to-end: preprocess
  (error log + JSX/TSX diff), LangGraph loop (Diagnoser → Patch Generator → Selector
  Verifier → Test Runner), and a Router with a loop cap.
- Selector Verifier node: verifies patched selectors against the live DOM via a
  Node/Playwright helper; hallucinated/ambiguous selectors are reverted and re-patched
  before a full test run. Config via `E2E_HEALER_VERIFY_SELECTORS` / `E2E_HEALER_APP_URL`
  and the `--app-url` flag / `app-url` action input.
- Self-run failure capture when `--log` is omitted; `--dry-run`, `--diff-base`, `--json`.
- Atomic in-place writes with restore-on-give-up.
- Reusable composite GitHub Action (`action.yml`) + example patch-PR workflow.
- Unit and mocked end-to-end tests; repo CI (lint, format, typecheck, test).

### Changed
- LLM provider migrated from OpenAI to NVIDIA NIM (`openai/gpt-oss-120b`) via the
  OpenAI-compatible endpoint; Structured Outputs guardrail retained.

[Unreleased]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.6.2...v0.7.0
[0.6.2]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.5-pre...v0.5.0
[0.5.0-pre]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.4.0...v0.5-pre
[0.4.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.2.0...v0.2.2
[0.2.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Lee-Dongwook/E2E-Self-Heal/releases/tag/v0.1.0
