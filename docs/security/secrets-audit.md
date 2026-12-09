# Secrets audit: git history + current tree

| | |
|---|---|
| **Date** | 2026-12-08 |
| **Status** | **INCOMPLETE: the git-history scan has NOT been run.** The supplied snapshot contains no `.git` directory (no commits, refs or packfiles). See §1. |
| **Acceptance** | **Not met.** The task requires every genuine finding to be rotated and confirmed. No history was scanned, so no finding can be classified or rotated, and credentials can only be rotated by whoever holds the provider accounts. |
| **Done so far** | Tool selection and verification; command validation; a scan of the current tree (3 findings, all false positives); a pre-commit hook; this runbook for finishing the job. |

## 1. What was and was not scanned

| Scope | Scanned? | Result |
|---|---|---|
| Full git history, all branches/tags/PR refs | **No: nothing to scan** | Unknown. This is the point of the task and remains open. |
| Current tree, `gitleaks dir` (737 files, default ruleset) | Yes | 3 findings, all false positives (§4) |
| Current tree, manual sweep (private keys, provider token prefixes, JWTs, key/cert/dump/env file types, credential-shaped config) | Yes | Nothing found; all secrets are read from env with empty defaults |
| Deployed environments, CI logs and variables, container images, forks, other clones, chat/tickets | No | Out of reach |

A clean current tree says nothing about history. Worked proof on a throwaway repo (§3): a token committed and then removed is **invisible** to a tree scan and a HEAD-only scan, and found only by the full-history scan.

## 2. Tool choice

| | Release | State (checked 2026-12) |
|---|---|---|
| **gitleaks** | v8.30.1 | README states it is *"feature complete… future releases will be security patches only"*; maintainer moved to **Betterleaks**. Still widely used, regex-based default ruleset, official pre-commit hook. |
| **trufflehog** | v3.100.1 | Actively developed; can verify whether a found credential is live (sends it to the provider). |
| Betterleaks | not evaluated | Named successor; not assessed here. |

**Chosen: gitleaks, pinned to v8.30.1**, for both the audit and the pre-commit hook: detection is regex-based, so maintenance-mode is low risk, and one tool keeps audit and prevention consistent. Revisit when Betterleaks matures. **Run trufflehog as a second opinion on the real history** (different rules; §6). Both binaries were checksum-verified against the published `checksums.txt`.

**The task's command is deprecated.** `gitleaks detect` has been deprecated since v8.19.0 (hidden from `--help`, still works). Use `gitleaks git`. (`detect --log-opts="--all"` was also tested and still finds the secret.)

## 3. Commands validated (synthetic repo, fake `ghp_` token committed, then deleted)

| Command | Found it? | Note |
|---|---|---|
| `gitleaks dir .` | **No** (exit 0) | what a snapshot audit sees |
| `gitleaks git . --log-opts=-1` (HEAD only) | **No** (exit 0) | the mistake the task warns about |
| `gitleaks git . --log-opts="--all"` | **Yes** (exit 1) | reports rule, file, line, commit, fingerprint |
| `gitleaks detect --source . --log-opts="--all"` | Yes | deprecated form |
| `trufflehog git file://… --no-verification` | Yes | both the removed file and a later commit |

`git show <commit>:<file>` still returned the "removed" token, confirming that deleting a file does not remove it from history.

## 4. Findings: current tree

| # | Rule | Location | Disposition |
|---|---|---|---|
| 1 | generic-api-key | `frontend/src/__tests__/ConfirmEmail.test.jsx:89` | **False positive.** `'abc123verificationkey'` is a mock of a one-time email-verification URL parameter in a test; not a credential. |
| 2 | generic-api-key | `frontend/src/__tests__/ConfirmEmail.test.jsx:103` | **False positive.** Same literal. |
| 3 | generic-api-key | `backend/shipping/tests/test_alopeyk.py:45` | **False positive.** `order_token` in a mocked Alopeyk create-order response. It is a per-order delivery identifier, not an account credential. I cannot prove from a snapshot that it was not copied from a real response; even if it was, there is nothing to rotate. |

Manual sweep, no findings, with these observations:

| Item | Disposition |
|---|---|
| `backend/Dockerfile` `ARG SECRET_KEY=build-time-placeholder`, `DATABASE_PASSWORD=placeholder` | Placeholders for `collectstatic`; visible in `docker history` but worthless. Not a leak. |
| `docker-compose.dev.yml` `POSTGRES_PASSWORD: postgres` | Dev default; not a real credential. |
| **`docker-compose.dev.yml` publishes `"5432:5432"`** | **Hygiene issue (not a leaked secret):** binds all interfaces, so the `postgres/postgres` superuser is reachable from the LAN (or the internet on a cloud VM). Change to `"127.0.0.1:5432:5432"`. Not changed here. |
| `ads.txt` | Public by design. |
| No `.env*` files; `.gitignore` excludes `.env*` | Good. Note it would also ignore a committed `.env.example`; none exists. |

## 5. Credentials this project uses (rotation reference)

All are read from environment variables in `core/settings` (no committed values). If **any** appears in history, treat it as exposed:

| Variable | Rotate at | Blast radius of rotating |
|---|---|---|
| `SECRET_KEY` | generate a new random value | `SIGNING_KEY = SECRET_KEY`, so **all JWTs invalid (everyone logged out)**, plus password-reset/email-confirm links and session auth hashes |
| `DATABASE_PASSWORD` / `DATABASE_USER` | `ALTER USER` in Postgres **and** the env, together | brief outage if the two are not changed in step |
| `EMAIL_HOST_PASSWORD` / `_USER` | mail provider (app password) | outgoing mail fails until updated |
| `KAVENEGAR_API_KEY`, `KAVENEGAR_SENDER_LINE` | Kavenegar panel | OTP SMS fails until updated |
| `ZARINPAL_MERCHANT_ID`, `ZIBAL_MERCHANT_ID`, `IDPAY_API_KEY` | gateway panel / support | payments fail until updated; check each gateway's procedure |
| `TIPAX_ACCOUNT_*`, `SNAPBOX_API_KEY`, `ALOPEYK_API_KEY` | carrier panel | shipping calls fail until updated |

I have not verified each provider's rotation procedure; confirm in their docs. Rotation is complete only when the old value is **revoked at the provider** *and* the new one is **deployed**: removing it from a later commit does neither.

## 6. Runbook: finish the audit (needs the real repository)

```bash
# 1. Mirror clone: gets every branch, tag and PR ref, not just what you have checked out
git clone --mirror <repo-url> repo.git && cd repo.git

# 2. Full-history scan (current syntax). Keep the unredacted report PRIVATE: it contains secrets.
gitleaks git . --log-opts="--all" -v --report-format json --report-path ../gitleaks-history.json

# 3. Second opinion, verification OFF (sends nothing to providers):
trufflehog git file://$PWD --no-update --no-verification --results=verified,unverified,unknown --json > ../trufflehog-history.json
```

Triage every finding with one of: **false positive** (test/placeholder, state why), **real, rotated**, **real, not yet rotated** (blocks completion). For each real one: rotate (§5), record date and who, and confirm the old value is dead (e.g. a request with it is refused). Also check provider-side logs for use of the exposed value from unfamiliar sources.

After triage, save the report as a baseline so CI flags only new findings: `gitleaks git --baseline-path gitleaks-history.json`. Add `.gitleaksignore` fingerprints only for confirmed false positives. Do not allowlist before triaging.

## 7. Rotate vs. rewrite history

**Rotation is mandatory and sufficient to neutralise a credential.** Rewriting history is not a substitute: anyone who ever cloned, every fork, CI caches, and GitHub's cached views and `refs/pull/*` keep the old commits.

Rewriting (`git filter-repo --replace-text` / `--invert-paths`) is disruptive: new commit hashes, every collaborator re-clones, open PRs and branches break, a force-push is required, and GitHub support must be asked to purge cached refs. Do it only if there is a reason beyond tidiness:

* the exposed data **cannot be rotated** (personal data, customer records, a licence key, a private key bound to a certificate you cannot reissue), or
* the repository is, or is about to become, **public** and the history contains anything sensitive even after rotation, or
* a compliance requirement demands removal.

Otherwise rotate, document, and leave history alone.

## 8. Prevention added

* **`.pre-commit-config.yaml`** (repo root): gitleaks v8.30.1, scans staged changes on every commit. No hook convention existed before. Install once per clone: `pip install pre-commit && pre-commit install`.
  * Tested: a clean multi-file commit passes; a commit with a token is blocked (rule `github-pat`) and nothing enters history; a secret among several staged files is still caught.
  * **Test caveat:** the official `gitleaks` hook builds with Go from `go.dev`, unreachable from my sandbox. I tested the same pinned repo's `gitleaks-system` hook, which has the identical command, with `pass_filenames: false` added. As published at v8.30.1 `gitleaks-system` lacks that line and **fails on any commit touching more than one file** (`accepts at most 1 arg(s)`). The committed config uses the official `gitleaks` id, which I did not run.
  * Hooks are client-side: `--no-verify` or `SKIP=gitleaks` bypasses them and an uninstalled hook does nothing. A `SKIP`ped commit was still caught by the history scan.
* **Recommended (not done: CI file unavailable):** add `gitleaks git --log-opts="origin/main..HEAD"` (or the baseline form above) to the CI backend job as the enforcing backstop.

## 9. Open actions (in order)

1. **Run §6 on the real repository** and attach the triaged results here. Until then this audit is incomplete.
2. Rotate every real finding (§5) and record confirmation; none is complete until then.
3. Change the dev compose Postgres port to `127.0.0.1:5432:5432`.
4. Add the CI backstop (§8); consider an `.env.example` template (needs a `.gitignore` exception).
5. Revisit the tool choice once Betterleaks matures.
