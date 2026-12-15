# lotusd — agent contract

Last verified: 2026-12-15

Structure, findings, and the remediation plan live in `REPO.md`. Regenerate it with
`repo-blueprint report .`; never hand-edit.

## Commands

```bash
make configure   # cmake configure, gcc-14/g++-14 pinned, Ninja, RelWithDebInfo
make build       # cmake --build build
make test        # functional suite, same invocation as CI
```

## Non-obvious facts

- This tree builds only with gcc-14/g++-14. GCC 15/16 and Boost 1.92 fail; the README build
  section lists the failures and workarounds.
- The functional runner is `test/functional/test_runner.py`. The configured copy under
  `build/test/` (symlink plus `config.ini`) exists only after `make build`.
- `make test` runs the suite with CI's exclusion list and matches the release-gate job in
  `.github/workflows/build.yml`.
- Full builds are the release pipeline's job; PR CI (`ci.yml`) runs lint only.

## Boundaries

- Always: cap builds at `ninja -j2` and link `test_lotus` with `-j1` on this host; memory is the
  limit. Never parallelize test jobs.
- Never: change consensus rules as part of docs or tooling work. Consensus changes state their
  activation point and cover both sides of the boundary.
- Never: hand-edit `REPO.md`; regenerate with the repo-blueprint report verb.
- Ask first: edits to `COPYING`, `.github/workflows/`, or the test config generation.

## AgentiveStack workflow

Domain boundaries and vocabulary live in `docs/CONTEXT_MAP.md` and `docs/UBIQUITOUS_LANGUAGE.md`;
per-context contracts in `docs/contexts/*/CONTEXT.md`. Workflow: spec, domain, then optional slice
and tdd.

## Accepted findings

- finding RB004 · path . · reason detector blind spot; functional, fuzz, lint, and unit suites exist; the real gap was the missing single task entry point (RB003), now added · owner recorded 2026-12-15
