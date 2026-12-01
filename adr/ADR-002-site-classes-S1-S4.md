# ADR-002: Site classes are S1-S4 (replaces P/E/X/D in the Site schema)

Status: accepted by explicit user instruction (Phase P2 request)

## Context
Blueprint Module 3a defines `Site.cls` as P/E/X/D. The P2 request defines the
scanner classes as S1 (explicit panic/assert/unwrap), S2 (segmented-stack prologue
`svc 255`), S3 (bounds/division/overflow helpers), S4 (expect or drop-path panics).
The patched `core` in this toolchain has no DWARF in our ELFs (link uses
`--strip-debug`), so E (compiler-inserted) vs X (source `panic!`) cannot be told
apart from call sites alone.

## Decision
`SiteClass = S1..S4`; `site_id` is `S<n>:0x<addr>`. `region` is `"unassigned"` until
specs/regions.yaml exists. `src` is None (no DWARF).

## Consequences
- Blueprint text (Module 3a, Point/Site examples) still says P/E/X/D and is stale.
- `core::result::unwrap_failed` serves both `Result::unwrap` and `Result::expect`; the
  ELF cannot separate them, so Result::expect sites are S1, not S4.
- Folded helpers (FACT-SINKS) make a sink address ambiguous across classes (B0: 0x08009556
  holds S1 `option::unwrap_failed` and S3 `panic_const_div_by_zero`/`slice_*_overflow_fail`).
  The scanner does not guess: it assigns the lowest class label (S1 < S3 < S4) as a fixed
  tie-break and keeps ALL aliases in `Site.panic_target`, `|`-joined. A site is class-ambiguous
  only when its aliases span classes (B0: the 2 sites calling 0x08009556); a `|` alone
  (e.g. the three S3 `slice_*_len_fail` aliases) is not ambiguity.
