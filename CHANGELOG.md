# Changelog

A change to the public API, to what a call returns, or to the cache format is a breaking
change, and gets a minor version bump while the version is 0.x.

## 0.1.0

The first release.

- `heights()`: heights of mainland Norway on a fixed 10 m grid, in UTM zone 32, 33 or 35, from
  Kartverket's national height model.
- A cache of 10 km patches on disk, format `v1`, with `max_age` and a stale-patch fallback.
- Patches outside Norway are 0.0 without a request.
