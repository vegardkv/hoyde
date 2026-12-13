"""Whether a patch touches Norway.

`norway.txt` lists, one name per line, the patches that touch Norway's territory: the kommuner,
which reach one nautical mile beyond the baseline at sea. A patch not on the list is filled with
0.0 without a request: it is sea or another country, and other countries are out of scope, even
where the service has heights for them (docs/service.md). So across the border, a call has the
neighbour's heights up to the edge of a patch on the list, and 0.0 beyond it. The rectangle the
service declares is about 20 000 patches; the list is a quarter of that. It is built by
`tools/build_norway.py` from Kartverket's data (CC BY 4.0, © Kartverket).
"""

from functools import cache
from importlib.resources import files

from hoyde._patch import Patch


def in_norway(patch: Patch) -> bool:
    return patch.name in _names()


@cache
def _names() -> frozenset[str]:
    return frozenset(files("hoyde").joinpath("norway.txt").read_text().split())
