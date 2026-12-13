# Downloads and the cache

## Patches

hoyde downloads heights in 10 km x 10 km patches, with edges on multiples of 10 km in the zone's
coordinates. A call downloads every patch its bbox overlaps, so even a small bbox costs at least
one whole patch. A download takes 0.5 to 2.5 s.

Only patches that touch Norway are downloaded. The rest are filled with 0.0 without a request.
"Norway" here means the kommuner, which reach one nautical mile beyond the outermost islands
and skerries. So a coastal patch that holds only sea is still downloaded.

A download that fails raises `hoyde.ServiceError` at once. There are no retries, and a request
times out after 180 s.

## Caching

- **Without `cache_path`**, nothing is kept. Every call downloads every patch it needs.
- **With `cache_path`**, each patch is stored the first time it is downloaded and never
  downloaded again. The same bbox gives the same values every time.
- **With `max_age`** as well, a patch whose file is older than `max_age` is downloaded again.
  If that fails, the old patch is used and a warning is logged.

Kartverket updates the model as new surveys come in. Patches downloaded far apart in time may
come from different surveys, so the edge between them can show. Use `max_age` to limit that.

The values are the same with or without a cache.

## On disk

Each patch is one file, named after its south-west corner in km:

```text
<cache_path>/v1/<epsg>/<x>_<y>.zlib     e.g. v1/25833/160_6640.zlib
```

A patch is 0.4 to 0.9 MB, or a few KB if it is all sea. You can delete any patch file; it is
downloaded again when it is needed. If a file is damaged, reading it raises an error that names
it: delete it.

`v1` is the cache format. If a later version of hoyde changes the format, it starts a new
directory beside the old one and never reads the old one. Delete the old one by hand.

## Several processes

Any number of processes can share a cache. A patch file is written whole or not at all, so a
process killed mid-write leaves no damaged patch, at most a `.partial-*` file, which is ignored
and can be deleted. Two processes that need the same missing patch both download it.

On Windows, a patch cannot be replaced while another process is reading it. hoyde then keeps the
old file, logs a warning, and returns the new values.

## Filling a cache in advance

There is no prefetch function. Call `heights()` over the area you want:

```python
from pathlib import Path

from hoyde import heights

cache = Path("/var/lib/hoyde")
# Southern Norway, zone 33. Patches outside Norway, or already cached, cost nothing.
for x in range(-100_000, 400_000, 10_000):
    for y in range(6_440_000, 7_000_000, 10_000):
        heights(x, y, x + 10_000, y + 10_000, cache_path=cache)
```

All of mainland Norway in zone 33 is 5030 patches: 1 to 3.5 hours and about 21 GB to download,
and about 3 GB on disk. Zone 32 has 3017 patches, zone 35 has 1071.

## In a web server

hoyde asks Kartverket for every patch a call needs that is not in the cache, from the machine it
runs on. Kartverket asks for no key or registration and publishes no limit on requests, but like
any service it can throttle or block an address that asks for too much. The cache is what keeps
a server's traffic down:

- **Pass a `cache_path`.** Without one, every call downloads its patches again, about 4 MB each.
  With one, each patch is downloaded once, so the traffic grows with the area you serve, not
  with the number of visitors. A short `max_age` downloads each patch it needs again that often.
- **Fill the cache in advance**, one patch at a time as above, so that no visitor waits for a
  download.
- **Limit concurrency yourself.** A call downloads its patches one after another, but hoyde does
  not limit how many calls download at once: ten workers on ten uncached areas make ten
  requests at a time. Two that need the same missing patch both download it.

Each request names hoyde and its version in the `User-Agent` header, with a link to its
repository. Nothing about your program or its users is sent.

## Logging

hoyde logs on the `hoyde` logger:

- `DEBUG`: one record per request to Kartverket, logged as it is sent, so a request that
  fails is counted too.
- `WARNING`: an old patch used because downloading it again failed, or (on Windows) a patch
  that could not be replaced.
