# Architecture Decision Records

Short, permanent records of decisions that are expensive to reverse or that many files
depend on. One file per decision: `NNNN-short-title.md` (zero-padded, never renumbered).

**Statuses:** `Proposed` (written, awaiting review) -> `Accepted` (implement it verbatim)
-> optionally `Superseded by NNNN`. An accepted ADR is not edited to change the decision;
write a new ADR that supersedes it. Typo/clarification fixes are fine.

**Sections used:** Context, Decision, Invariants, Alternatives considered, Consequences,
Open questions, and — for decisions that drive a migration — an explicit checklist of
everything affected, so the implementing task does not rediscover scope mid-flight.

| # | Title | Status |
|---|-------|--------|
| [0001](0001-currency-storage.md) | Currency storage: whole-Toman amounts held as integer Rial | Accepted |
| [0002](0002-slug-strategy.md) | Slug strategy: Latin-script slugs for Persian-named catalog and blog content | Proposed |
| [0003](0003-hreflang-deferred.md) | hreflang: self-reference only; multi-language support deferred | Accepted |
| [0004](0004-robots-txt-build-time.md) | robots.txt: generated at build time, blocked unless explicitly opted in | Accepted |
| [0005](0005-content-security-policy.md) | Content-Security-Policy: Django pages via django-csp, storefront via nginx | Accepted (report-only) |
| [0006](0006-account-lockout.md) | Account lockout (django-axes), scoped to password login | Accepted |
| [0007](0007-admin-ip-allowlist.md) | Admin access restriction by network origin (IP allowlist), off by default | Accepted |
