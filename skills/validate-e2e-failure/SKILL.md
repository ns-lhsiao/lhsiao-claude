---
name: validate-e2e-failure
description: Decide whether a vanguard E2E failure is a valid test-side issue (Phase 1 verdict), and if VALID, fix it in a worktree, open a draft PR, and prove the fix with same-tenant before/after run-any-tenant dispatches (Phase 2). Input is a pasted pytest trace, a GH Actions run URL, a Report Portal launch URL, a triage issue, or nodeid + tenant. Triggers on "/validate-e2e-failure", "is this e2e failure valid", "is this test failure the test's fault", "validate this nightly failure", "e2e 失敗是不是 valid".
---

# Validate an E2E failure

**VALID = the failure is the E2E test's own fault** (locator drift, wrong
assertion, fixture/data coupling, missing sync on a mutation/response — races
included). Product bugs and environment problems are NOT_VALID. `FLAKY` means
false alert and is allowed only after a test-side race was ruled out.

Two phases with hard stops. Never cross a ⛔ gate without the user's explicit
"yes" in this conversation.

Load references on demand:
- `references/verdict-rules.md` — taxonomy, stage table, rooting checklist
- `references/reproduce.md` — dispatch commands, N selection, pass criteria
- `references/report-templates.md` — Phase 1 report, PR body, Phase 2 table
- `references/samples.md` — two worked samples (VALID race, NOT_VALID_ENV mount)

Helper (stdlib + `gh`): `~/.claude/skills/validate-e2e-failure/scripts/e2e_evidence.py`
— run with `python3 -I`; it targets `netskope-qe/vanguard` via `gh -R`, so any
cwd works.

**Working copies.** This is a global skill, not shipped in vanguard. Repo-relative
paths below (`.github/nightly/...`, `src/vanguard/...`, `tests/...`) are inside
the vanguard primary checkout `~/ns/git/vanguard` (`git fetch origin main`
first; read with `git show origin/main:<path>` — never edit the primary checkout).
Product source: `~/ns/git/webui2` (`origin/master`); MF repos under `~/ns/git/`
when cloned, else `gh api repos/netSkope/<repo>/contents/<path>`.

---

## Phase 1 — Verdict

### 1. Intake
Resolve the input to: **nodeid**, **failing frame** (deepest vanguard frame:
`src/vanguard/...` or `tests/...`), **error line**, and when available
**tenant / stack / product area / artifacts**.

| Input | How |
|---|---|
| Pasted trace | Parse first `tests/...py:<line>: in <test>` + `E ` lines. Artifacts = unavailable (note it). |
| GH run URL | `gh run view <id> --json jobs,headBranch,displayTitle`; `gh run download <id> -n failure-evidence-any-tenant-<id>` (or nightly `leg-<area>-*`) into a fresh `$TMPDIR/e2e-<id>/`; read `junit.xml`, screenshots, `trace.zip` |
| Nightly red (from `history`) | `gh api repos/netskope-qe/vanguard/actions/runs/<id>/artifacts` → `gh run download <id> -n leg-<area>-<id>-<shard>-attempt<N>` into a fresh dir. Often **junit + coverage only, no screenshots** (`output/test-results/` absent) — then use junit `<failure>` text, sibling-test results in the same leg (did other tests using the same mount/fixture pass?), and the row's `rp_url` for RP attachments |
| RP launch URL | `RP_API_TOKEN=… PYTHONPATH=.github/scripts uv run python -m triage_v3 fetch --launch-id <id> --product-area <area>` |
| Triage issue | `gh issue view <n>` — read the `<!-- triage-metadata -->` block and any v4 diagnosis; treat v4 as a hypothesis, not a verdict |
| nodeid + tenant | Use as given |

Tenant URL: `.github/nightly/product-areas/<team>.yml` → `product_areas.<area>.tenant`
(`stack:name`, schedule override under `schedule.<name>.tenant`) →
`.github/nightly/config.yml` `stacks.<stack>.tenants.<name>.base_url`.

### 2. History
```bash
python3 -I ~/.claude/skills/validate-e2e-failure/scripts/e2e_evidence.py history --test <nodeid> --limit 10
```
Record per-run status/commit/env, `failure_rate_p`, `intermittent_same_commit`,
`recommended.n`. Same failure excerpt across runs → deterministic signal.
Each failed run carries `night_health` (leg + whole-run fail ratio): a single
red on a night where the leg/run was broadly red is an ENV/FLAKY signal
(`verdict-rules.md` §1 co-failure).

### 3. Stage triage
Classify the failing frame with the stage table (`verdict-rules.md` §2). The
stage gives a **prior** only.

### 4. Rooting
Follow the rooting checklist (`verdict-rules.md` §3): test intent → page
object → locator → owning source file at the deployed version (webui2 default
branch is **`master`**; MF pages live in their `mf-*` repo), plus flag /
renderer state, plus recent commits on both sides. Every claim cites
`repo:path:line`, a commit SHA, or a run URL. Read source with `git show
origin/<branch>:<path>` / `git grep` — do not check out other repos' branches.

### 5. Reproduce (only if rooting is not conclusive)
Propose the `--ref main` dispatch from `reproduce.md` §1 with N from step 2.

⛔ **Gate A — dispatch.** Show the exact `gh workflow run` command, tenant, N,
and estimated time (~3 min × N + ~5 min overhead). Dispatch only on "yes".
Then wait (`gh run watch <id> --exit-status` in background / Monitor) and
score with `e2e_evidence.py run-count --expect N`. A run that did not execute
the test N times is **no evidence**.

### 6. Phase 1 report → STOP
Emit the Phase 1 report (`report-templates.md` §1). Then stop.

⛔ **Gate B — enter Phase 2.** Offer Phase 2 only when verdict = `VALID`.
`NOT_VALID_PRODUCT` → suggest Jira bug + `@pytest.mark.known_bug("ENG-…", reason)`
and end. `NOT_VALID_ENV` / `FLAKY` → name the rerun/tenant action and end.
`INCONCLUSIVE` → name the missing evidence and end.

---

## Phase 2 — Fix + self-validate (VALID only, after Gate B "yes")

### 7. Worktree
```bash
git fetch origin main
git worktree add -b pr/<TICKET>/<slug> ../vanguard-<slug> origin/main   # or pr/<slug>
```
All edits inside the worktree. Repo `CLAUDE.md` non-negotiables apply.

### 8. Fix
- Reuse the fix patterns in `wb:debug-e2e-test`'s `rules.md` and the shared UI
  ops (`NSToast.wait_for_mutation_result`, `NSDialog.confirm`,
  `NSDeleteConfirmDialog`, `walk_until_row_visible`, `page.expect_response`).
- **Assertion strength MUST NOT decrease** (`verdict-rules.md` §4 banned list).
  If the only green-making change is a bigger timeout or a weaker assert, stop
  and report back — the verdict was probably wrong.
- Pre-push, all green:
  ```bash
  uv run ruff check src/ tests/ && uv run ruff format --check src/ tests/ && uv run mypy src/
  uv run pytest <touched test files> --collect-only -q
  ```

### 9. Draft PR
Commit (Conventional Commits, body = why), push, open **draft** PR with the
body template (`report-templates.md` §2), `## Validation` = Pending.
```bash
gh pr create --draft --title "fix(<area>): <summary>" --body-file <file>
```

### 10. Validate
⛔ **Gate C — validation dispatch.** Show both commands (`reproduce.md` §2):
same tenant, same args, `--ref main` baseline and `--ref <branch>`. Dispatch
on "yes", wait, score both with `run-count --expect N`. Apply the proof rules
in `reproduce.md` §3.

### 11. Write back
Replace the PR's Pending section with the result table
(`report-templates.md` §2 Validation block) via `gh pr edit --body-file`.
PR-branch red → stay draft, write the red result back, return to step 4.

⛔ **Gate D — ready.** On proof pass, ask before `gh pr ready <n>`.

### 12. Phase 2 summary
Print the summary table (`report-templates.md` §3). Every row filled.

---

## Rules
- Never pass `tenant_admin_password` / `api_token` / `tenant_admin_username`
  dispatch inputs — stack secrets + minted token cover it.
- Never add `smoke`, `pdv`, `flaky`, `skip`, `xfail` to go green; never
  hand-write `tc_ids`.
- Downloaded artifacts go into a fresh empty directory; read them, never execute
  from inside it.
- Don't re-dispatch silently after a guard/lock block — report it.
