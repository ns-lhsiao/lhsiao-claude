# Report templates

Reply prose follows the user's language setting; keep identifiers, paths, and
verdict tokens verbatim.

## 1. Phase 1 report

```markdown
## Phase 1 — <test_name>

| Field | Value |
|---|---|
| Verdict | `VALID` / `NOT_VALID_PRODUCT` / `NOT_VALID_ENV` / `FLAKY` / `INCONCLUSIVE` |
| Confidence | high / medium / low (+ why: e.g. "default-branch assumption") |
| Stage | auth / mount / locate / act / assert / fixture |
| History | p=<x> over <k> runs; intermittent on <sha> (<run links>) |
| Next step | Phase 2: fix + draft PR / Jira + known_bug / rerun on <tenant> / need <artifact> |

**Summary** (2–4 sentences): what failed, where the cause is, why it is / isn't the test's fault.

**Evidence**
- `<repo>:<path>:<line>` — <what it shows>
- <commit sha> — <what changed>
- <run url> — <result>
```

## 2. Draft PR body

```markdown
<1–2 sentences: test, failure symptom, history (e.g. "2 of last 4 nightly red on same commit")>

## Root cause (<owning repo> source)

- <cited cause 1: `repo:path:line`>
- <cited cause 2>

<one line: why the old test logic let this through>

## Fix

- <change 1 and the sync/assertion it adds>
- <scope: which pages/methods are affected; opt-in or global>

Assertion strength: <tightened|unchanged> — <justification>

## Validation

Pending: `Run Tests (any tenant)` on `<stack>:<tenant>`, `-k <test> --count=<N>`, before (`main`) and after (this branch).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
```

Validation block after write-back:

```markdown
## Validation

Tenant `<stack>:<tenant>`, `-k <test> --count=<N> -p no:randomly`, `workers=1`.

| Ref | Run | Executed | Passed | Failed | Result |
|---|---|---|---|---|---|
| `main` (before) | <url> | N | x | y | RED |
| `<branch>` (after) | <url> | N | N | 0 | GREEN |

Proof: `<same-tenant revert-proof | history + code argument[, statistical-weak]>` — <one line>.
```

## 3. Phase 2 summary table

```markdown
## Phase 2 — <test_name>

| Item | Value |
|---|---|
| Issue | `<nodeid>` — <original failure link> |
| Verdict | VALID (<stage>) |
| Root cause | <one line> — `<repo:path:line>` |
| Fix logic | <one line> |
| Files | `<path>`, `<path>` |
| Assertion strength | tightened / unchanged — <why> |
| PR | <url> (draft → ready) |
| Before | <run url> — x/N passed |
| After | <run url> — N/N passed |
| Proof | <type> |
```
