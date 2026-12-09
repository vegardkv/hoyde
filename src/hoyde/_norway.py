"""Whether a patch touches Norway.

`norway_<epsg>.txt` lists, one name per line, the patches of each zone that touch Norway's
territory: the kommuner, which reach one nautical mile beyond the baseline at sea. A patch not
on the list is filled with 0.0 without a request, which is what the service would have
answered for the sea or another country. The lists are built by `tools/build_norway.py` from
Kartverket's data (CC BY 4.0, © Kartverket).
"""

from functools import cache
from importlib.resources import files

from hoyde._patch import Patch


def in_norway(patch: Patch) -> bool:
    return patch.name in _names(patch.epsg)


@cache
def _names(epsg: int) -> frozenset[str]:
    return frozenset(files("hoyde").joinpath(f"norway_{epsg}.txt").read_text().split())
