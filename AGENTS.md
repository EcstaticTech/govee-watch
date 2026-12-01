# AGENTS.md — ronlab-standards

Entry point for any agent (IDE extension, CLI harness, MCP, or road tooling) working on
EcstaticTech projects. Everything here is environment-agnostic: no machine paths, no
personal directories. Machine-specific locations live in `LOCAL.md` (not committed).

## Read order

1. `STYLE-DESIGN.md` — the monolithic design guide: tokens, required sections, surface map, slug rule.
2. `STYLE-WRITING.md` — voice and writing rules for all reports, docs, and commit messages.
3. `GLOSSARY.md` — shared vocabulary. Use these terms; do not invent synonyms.
4. `TRIAGE.md` — five-question rubric for routing any incoming item.
5. `SKILL-INDEX.md` — open skills you may suggest, never bulk-install.

## Hard rules

- **Defer ambiguity.** If a decision from the owner would change the outcome, worker
  agents report the question to their manager agent for batched resolution. Only the
  manager writes to the open-questions section of the relevant project `AGENTS.md` or
  asks the owner directly. Do not guess.
- **One governance file per project.** A project carries exactly one `AGENTS.md`
  (one-page budget, ~60 lines). Content that outgrows it belongs here, in the standards repo.
- **Point, do not restate.** Project `AGENTS.md` files reference this repo by URL.
  Never copy rules into projects; fix the rule here once.
- **Reference, suggest, adopt.** Skills from external catalogs are suggested from the index
  and adopted only on owner approval, one skill at a time. Never download catalogs in bulk.
- **Relative asset paths.** Pages under `dev.ronlab.site/<repo>/` use strictly relative
  paths (`./styles.css`, `./theme.js`) and static data files. See `STYLE-DESIGN.md` §6.
- **Licensing.** Projects initialized by EcstaticTech are Apache 2.0 (see `LICENSE`).
  Forks inherit the upstream license. No warranty; credit is welcome; forking is allowed.
- **Identity.** Use the moniker **ron** or the handle **EcstaticTech**. No real names in
  any standard, doc, or page. See `STYLE-WRITING.md` §1.

## Versioning

This repo follows SemVer. Every behavior change to a standard is one line in
`CHANGELOG.md` and a version bump. Projects record which standards version they were
built against in their own `AGENTS.md`.
