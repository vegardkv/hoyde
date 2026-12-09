"""Heights of mainland Norway on a fixed 10 m grid, from Kartverket's national height model, cached.

The whole public API is what this module exports; everything else is private.
"""

from hoyde._heights import Heights, heights
from hoyde._patch import RESOLUTION_M
from hoyde._wcs import ServiceError

__all__ = ["RESOLUTION_M", "Heights", "ServiceError", "heights"]
