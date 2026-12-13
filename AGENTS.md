# AGENTS.md

`hoyde`: heights of mainland Norway on a fixed 10 m grid, from Kartverket's
national height model, cached in 10 km patches. One public function,
`heights()`. Published on PyPI.

## Purpose

hoyde has one purpose: easy download of Norwegian height data, with compact
caching. Every feature must serve it.

- Before implementing a feature, say how it serves the purpose. If it does
  not, say so and why, and let the user decide before writing code. This
  holds for what you would add unasked, too: options, helpers, conveniences.
- A commit that adds a feature says in its body how it serves the purpose.
- Out of scope: anything done with the heights once `heights()` returns them
  (terrain analysis, plotting, export to other formats), and other countries.
- The purpose bounds the package: what ships to PyPI. `tools/` is for
  developing hoyde, such as rebuilding the Norway list or checking
  downloads and the cache by hand. A tool may plot, map or use any dev
  dependency, but it is not a way to ship a feature the package would not
  have.
- In a review, check the target against the purpose first. Anything that
  does not serve it is the most important finding.

## Rules

- Everything goes through uv: `uv run pytest`, `uv run ruff check`,
  `uv run ruff format`, `uv run ty check`. Never `pip install`; add a dependency
  with `uv add`.
- The only runtime dependencies are numpy, httpx and tifffile. No GDAL, no
  rasterio: any new runtime dependency needs a strong reason.
- A runtime dependency's floor is the lowest version the tests pass with, not
  the latest that `uv add` writes. CI's `lowest` job runs the tests with them.
- The public API is what `hoyde/__init__.py` exports; everything else is
  private. A change to the public API, to what a call returns, or to the cache
  format is a breaking change: it gets a line in CHANGELOG.md and a minor
  version bump while the version is 0.x.
- A change to the encoding, the patch size, the grid or the source bumps the
  cache format version (`v1` in the cache's path).
- Fail fast. A patch that cannot be downloaded raises `ServiceError`; never
  fill in data to hide a failure. The one fallback is a stale patch whose
  refetch failed.
- The tests never touch the network, or a disk they did not write. The fake
  service is in `tests/conftest.py`; `uv run pytest -m live` asks the real one.
- Reasons live in the code, beside what they explain. What is known about
  Kartverket's service is in `docs/service.md`.
- Keep it small: no options nobody asked for, and no abstraction but the
  `Store` interface.

## Documentation

- Write all documentation concise and direct.
- One source of truth: each fact is written in one place; elsewhere, link to
  it instead of restating it, since copies drift apart. README.md may sum up
  what `docs/` explains, without the details and numbers that would have to
  change with it.
- README.md is for people: users first, developers second. No implementation
  details; those belong in the code.
- Change README.md only when:
  - it is wrong or outdated,
  - the user asks you to, or
  - you think something belongs there and the user confirms it does. Ask
    first; don't edit.
- `docs/` is for users who want more detail than README.md without reading the
  code: what the values mean, how downloads and the cache behave, and what is
  known about Kartverket's service. It describes behaviour, not how the code
  works.
- A change in behaviour updates `docs/` in the same commit.
- README.md links to `docs/` with absolute GitHub URLs, so the links work on
  PyPI.

## Commits

Commit straight to main, without a branch, unless the user says otherwise.

Imperative style ("Add", not "Added"). A title of at most 50 characters,
a blank line, then a body wrapped at 70 columns.

## Releasing

`uv version --bump minor` (or `patch`), a line in CHANGELOG.md, commit, tag
`v<version>`, push the tag. The publish workflow tests the package, builds it
and publishes it to PyPI.

## The Norway list

`uv run --group tools tools/build_norway.py` rebuilds it; run it when a
kommune boundary at sea moves.
