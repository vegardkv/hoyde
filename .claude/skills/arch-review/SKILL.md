---
name: arch-review
description: Architecture review of the uncommitted diff, or of a named commit, range, branch, path or the whole repo.
argument-hint: "[commit | range | branch | path | repo]"
---

Review the target with respect to architecture. Default target: the uncommitted
diff (`HEAD` if clean); otherwise what the arguments name.

Check scope first. hoyde has one purpose: easy download of Norwegian height
data, with compact caching (AGENTS.md). Anything in the package that does not
serve it is the first finding, and the change it calls for is removal. Code
under `tools/` only needs to help develop hoyde.

This package is young, and published on PyPI at 0.x. Its internals have no
compatibility to keep: refactoring toward a cleaner structure is encouraged,
and the old shape should simply go. The public API (what `hoyde/__init__.py`
exports, and what a call returns) and the cache format are different. Say so
whenever the target changes either of them, and whether the change is worth a
breaking release. Keep it simple: no speculative abstraction or flexibility
(YAGNI). A recommendation should leave the code simpler, not just different.

Report only findings worth acting on, most important first, each with its
location and a concrete change. Don't edit anything; offer to apply what the
user picks.
