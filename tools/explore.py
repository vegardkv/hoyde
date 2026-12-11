"""Try hoyde by hand: pick a bbox, fetch it a number of times, and look at what comes back.

    uv run streamlit run tools/explore.py

Each browser session has its own cache in a temporary directory, so every run of the app starts
with an empty one. "Reset session" deletes it and starts a new one; the rest are deleted when
the app stops.

Downloads are counted by the DEBUG record hoyde logs for each one, and the patches a bbox
touches come from hoyde's private modules, so this tool moves with them.
"""

import hashlib
import json
import logging
import math
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

import folium
import numpy as np
import plotly.graph_objects as go
import pyproj
import streamlit as st
from folium.plugins import Draw
from numpy.typing import NDArray
from streamlit_folium import st_folium

from hoyde import RESOLUTION_M, Heights, ServiceError, heights
from hoyde._norway import in_norway
from hoyde._patch import EPSG, PATCH_M, Patch, patches
from hoyde._store import DirectoryStore

Bbox = tuple[float, float, float, float]
BBOX_KEYS = ("xmin", "ymin", "xmax", "ymax")

# Around Galdhøpiggen, as in the README.
DEFAULT_ZONE = 33
DEFAULT_BBOX: Bbox = (143_000.0, 6_849_000.0, 149_000.0, 6_855_000.0)
DEFAULT_CALLS = 3

# What the bbox inputs accept: all three zones' coverage, with room to spare, and no more, so
# that a typing slip cannot ask for millions of patches.
X_RANGE = (-1_000_000.0, 2_000_000.0)
Y_RANGE = (6_000_000.0, 8_500_000.0)

WGS84 = 4326
WEB_MERCATOR = 3857
CELL_M = int(RESOLUTION_M)

MANY_DOWNLOADS = 25  # warn before a call that downloads more patches than this
MAX_MAP_PATCHES = 2000  # draw no more patches than this; the browser slows down
OVERLAY_PX = 1024  # longest side of the overlay on the map
HEATMAP_PX = 600  # longest side of the heatmap: plotly sends every cell as JSON
HISTOGRAM_BINS = 100

KARTVERKET = (
    "https://cache.kartverket.no/v1/wmts/1.0.0/{layer}/default/webmercator/{{z}}/{{y}}/{{x}}.png"
)

# Heights: one hue, light (low) to dark (high).
RAMP = [
    "#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
    "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e",
]  # fmt: skip
RAMP_RGB = np.array([[int(c[i : i + 2], 16) for i in (1, 3, 5)] for c in RAMP], np.float32)
SERIES = "#257de0"
INK = "#191919"
GRID = "rgba(102, 102, 102, 0.6)"
NAN_RGB = (0xDC, 0x3C, 0x3D)  # NaN is not expected anywhere: make it stand out
OUTSIDE, DOWNLOAD, CACHED = "outside Norway", "to download", "cached"
PATCH_COLOURS = {OUTSIDE: "#666666", DOWNLOAD: "#f47230", CACHED: "#00b894"}

# Hillshade: lit from the north-west, 45° up. On the map, a slope facing away from the light is
# darkened to SHADE_FLOOR of its colour.
SUN_AZIMUTH_DEG = 315.0
SUN_ALTITUDE_DEG = 45.0
SHADE_FLOOR = 0.4


@dataclass(frozen=True)
class Plan:
    """What a call for a bbox will do, from the patches it touches and the cache."""

    rows: int
    cols: int
    outside: tuple[Patch, ...]
    download: tuple[Patch, ...]
    cached: tuple[Patch, ...]

    @property
    def patches(self) -> tuple[Patch, ...]:
        return self.outside + self.download + self.cached


@dataclass(frozen=True)
class Call:
    number: int
    seconds: float
    downloads: int
    digest: str


@dataclass(frozen=True)
class Stats:
    lowest: float
    highest: float
    land_mean: float | None
    zero_share: float
    nans: int
    negatives: int
    peak: tuple[float, float] | None
    """The centre of the highest cell, in the zone's coordinates."""
    scale: tuple[float, float]
    """The range of the colour scale: the lowest and highest cell that is not 0.0."""


@dataclass(frozen=True)
class Views:
    """Pictures of the heights, made once after a fetch, since reruns are frequent."""

    overlay: NDArray[np.uint8]
    overlay_bounds: list[list[float]]
    shade: NDArray[np.float32]
    heatmap: NDArray[np.float32]
    heatmap_step: int
    histogram: tuple[NDArray[np.int64], NDArray[np.float64]]


@dataclass(frozen=True)
class Result:
    bbox: Bbox
    zone: int
    cache_path: Path | None
    heights: Heights
    calls: list[Call]
    warnings: list[str]
    stats: Stats
    views: Views


# --- The grid and projections ---------------------------------------------------------------


@cache
def transformer(src: int, dst: int) -> pyproj.Transformer:
    return pyproj.Transformer.from_crs(src, dst, always_xy=True)


def snap(bbox: Bbox) -> tuple[int, int, int, int]:
    """The bbox rounded outward to the grid, as heights() rounds it."""
    xmin, ymin, xmax, ymax = bbox
    return (
        math.floor(xmin / RESOLUTION_M) * CELL_M,
        math.floor(ymin / RESOLUTION_M) * CELL_M,
        math.ceil(xmax / RESOLUTION_M) * CELL_M,
        math.ceil(ymax / RESOLUTION_M) * CELL_M,
    )


def reproject(bbox: Bbox, src: int, dst: int) -> Bbox:
    """The smallest bbox on the grid in `dst` that holds `bbox` in `src`."""
    box = transformer(src, dst).transform_bounds(*bbox, densify_pts=21)
    x0, y0, x1, y1 = snap(box)
    return float(x0), float(y0), float(x1), float(y1)


def ring(bounds: Bbox, epsg: int, per_edge: int = 1) -> list[list[float]]:
    """The outline of a bbox as [lat, lon] points, `per_edge` of them along each edge."""
    x0, y0, x1, y1 = bounds
    t = np.linspace(0.0, 1.0, per_edge, endpoint=False)
    up, down = t, 1 - t
    xs = np.concatenate(
        [x0 + (x1 - x0) * up, np.full_like(t, x1), x0 + (x1 - x0) * down, np.full_like(t, x0)]
    )
    ys = np.concatenate(
        [np.full_like(t, y0), y0 + (y1 - y0) * up, np.full_like(t, y1), y0 + (y1 - y0) * down]
    )
    lon, lat = transformer(epsg, WGS84).transform(xs, ys)
    return [[float(a), float(o)] for a, o in zip(lat, lon, strict=True)]


def make_plan(bbox: Bbox, zone: int, store: DirectoryStore | None) -> Plan:
    x0, y0, x1, y1 = snap(bbox)
    outside: list[Patch] = []
    download: list[Patch] = []
    cached: list[Patch] = []
    for patch in patches(zone, x0, y0, x1, y1):
        if not in_norway(patch):
            outside.append(patch)
        elif store is not None and store.path(patch).exists():
            cached.append(patch)
        else:
            download.append(patch)
    rows, cols = (y1 - y0) // CELL_M, (x1 - x0) // CELL_M
    return Plan(rows, cols, tuple(outside), tuple(download), tuple(cached))


# --- Fetching -------------------------------------------------------------------------------


class Downloads(logging.Handler):
    """Counts hoyde's DEBUG records, one per download, and keeps its warnings.

    Only records from the thread that made it count, so that other sessions' calls do not.
    """

    def __init__(self, on_download: Callable[[int], None]) -> None:
        super().__init__(logging.DEBUG)
        self._thread = threading.get_ident()
        self._on_download = on_download
        self.count = 0
        self.warnings: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread:
            return
        if record.levelno == logging.DEBUG:
            self.count += 1
            self._on_download(self.count)
        elif record.levelno >= logging.WARNING:
            self.warnings.append(record.getMessage())


def digest(values: NDArray[np.float32]) -> str:
    return hashlib.blake2b(np.ascontiguousarray(values).data, digest_size=8).hexdigest()


def fetch(bbox: Bbox, zone: int, count: int, cache_path: Path | None) -> Result | None:
    """Call heights() `count` times, showing progress; None if a call failed."""
    store = None if cache_path is None else DirectoryStore(cache_path)
    calls: list[Call] = []
    expected = [0]  # downloads the current call will make

    with st.status(f"Fetching {count} times", expanded=True) as status:
        progress = st.empty()

        def on_download(n: int) -> None:
            progress.caption(f"Call {len(calls) + 1}: downloading patch {n} of {expected[0]}")

        logger = logging.getLogger("hoyde")
        handler = Downloads(on_download)
        level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            h = None
            for number in range(1, count + 1):
                expected[0] = len(make_plan(bbox, zone, store).download)
                progress.caption(f"Call {number}")
                handler.count = 0
                start = time.perf_counter()
                h = heights(*bbox, utmzone=zone, cache_path=cache_path)
                seconds = time.perf_counter() - start
                calls.append(Call(number, seconds, handler.count, digest(h.values)))
                st.write(f"Call {number}: {seconds:.3f} s, {handler.count} downloads")
        except (ServiceError, ValueError, OSError) as e:
            status.update(label=f"Call {len(calls) + 1} failed", state="error", expanded=True)
            st.exception(e)
            return None
        finally:
            logger.removeHandler(handler)
            logger.setLevel(level)
        assert h is not None
        progress.caption("Making the views")
        stats = make_stats(h)
        views = make_views(h, stats)
        progress.empty()
        total = sum(c.seconds for c in calls)
        status.update(label=f"Fetched {count} times in {total:.2f} s", state="complete")
    return Result(bbox, zone, cache_path, h, calls, handler.warnings, stats, views)


# --- Making sense of the heights ------------------------------------------------------------


def make_stats(h: Heights) -> Stats:
    v = h.values
    finite = np.isfinite(v)
    land = finite & (v != 0)
    peak = None
    if finite.any():
        row, col = np.unravel_index(np.nanargmax(v), v.shape)
        peak = (h.xmin + (col + 0.5) * RESOLUTION_M, h.ymax - (row + 0.5) * RESOLUTION_M)
    scale = (float(v[land].min()), float(v[land].max())) if land.any() else (0.0, 1.0)
    if scale[0] == scale[1]:
        scale = (scale[0], scale[0] + 1)
    return Stats(
        lowest=float(np.nanmin(v)) if finite.any() else math.nan,
        highest=float(np.nanmax(v)) if finite.any() else math.nan,
        land_mean=float(v[land].mean()) if land.any() else None,
        zero_share=float((v == 0).mean()),
        nans=int((~finite).sum()),
        negatives=int((v < 0).sum()),
        peak=peak,
        scale=scale,
    )


def strided(values: NDArray[np.float32], max_px: int) -> tuple[NDArray[np.float32], int]:
    """Every n-th cell in both directions, so that the longest side is at most `max_px`.

    Picks cells rather than averaging them, so every value shown is one that was returned.
    """
    step = max(1, math.ceil(max(values.shape) / max_px))
    return values[::step, ::step], step


def hillshade(z: NDArray[np.float32], cell_m: float) -> NDArray[np.float32]:
    """1 where the ground faces the sun, 0 where it faces away."""
    if min(z.shape) < 2:  # noqa: PLR2004 - np.gradient needs two cells
        return np.ones_like(z)
    d_row, d_col = np.gradient(z, cell_m)
    east, north = d_col, -d_row  # rows run south
    azimuth, altitude = math.radians(SUN_AZIMUTH_DEG), math.radians(SUN_ALTITUDE_DEG)
    sun_east = math.sin(azimuth) * math.cos(altitude)
    sun_north = math.cos(azimuth) * math.cos(altitude)
    sun_up = math.sin(altitude)
    shade = (sun_up - east * sun_east - north * sun_north) / np.sqrt(1 + east**2 + north**2)
    return np.nan_to_num(np.clip(shade, 0, 1), nan=1.0).astype(np.float32)


def colourize(z: NDArray[np.float32], scale: tuple[float, float]) -> NDArray[np.float32]:
    """RGB, 0 to 255, on the ramp; z must be finite."""
    lo, hi = scale
    t = np.clip((z - lo) / (hi - lo), 0, 1) * (len(RAMP) - 1)
    i = np.minimum(t.astype(np.int64), len(RAMP) - 2)
    f = (t - i)[..., np.newaxis]
    return RAMP_RGB[i] * (1 - f) + RAMP_RGB[i + 1] * f


def make_views(h: Heights, stats: Stats) -> Views:
    preview, step = strided(h.values, OVERLAY_PX)
    shade = hillshade(preview, RESOLUTION_M * step)
    overlay, bounds = make_overlay(h, preview, step, shade, stats.scale)
    heatmap, heatmap_step = strided(h.values, HEATMAP_PX)
    land = h.values[np.isfinite(h.values) & (h.values != 0)]
    if land.size:
        counts, edges = np.histogram(land, bins=HISTOGRAM_BINS)
    else:
        counts, edges = np.zeros(0, np.int64), np.zeros(0)
    return Views(overlay, bounds, shade, heatmap, heatmap_step, (counts, edges))


def make_overlay(
    h: Heights,
    preview: NDArray[np.float32],
    step: int,
    shade: NDArray[np.float32],
    scale: tuple[float, float],
) -> tuple[NDArray[np.uint8], list[list[float]]]:
    """The heights resampled to web mercator, as RGBA, and its bounds as [[lat, lon], ...].

    Leaflet stretches an image overlay linearly in web mercator, and the UTM grid is turned
    against it by up to several degrees, so each pixel is looked up in the grid by its centre.
    0.0 is transparent, so the map underneath shows the sea and other countries.
    """
    epsg = EPSG[h.utmzone]
    mx0, my0, mx1, my1 = transformer(epsg, WEB_MERCATOR).transform_bounds(
        h.xmin, h.ymin, h.xmax, h.ymax, densify_pts=21
    )
    long_side = min(OVERLAY_PX, max(256, 2 * max(preview.shape)))
    aspect = (my1 - my0) / (mx1 - mx0)
    width = long_side if aspect <= 1 else max(1, round(long_side / aspect))
    height = long_side if aspect > 1 else max(1, round(long_side * aspect))
    mx = mx0 + (np.arange(width) + 0.5) * (mx1 - mx0) / width
    my = my1 - (np.arange(height) + 0.5) * (my1 - my0) / height
    x, y = transformer(WEB_MERCATOR, epsg).transform(*np.meshgrid(mx, my))
    inside = (x >= h.xmin) & (x < h.xmax) & (y > h.ymin) & (y <= h.ymax)
    cell = RESOLUTION_M * step
    rows = np.clip(((h.ymax - y[inside]) // cell).astype(np.int64), 0, preview.shape[0] - 1)
    cols = np.clip(((x[inside] - h.xmin) // cell).astype(np.int64), 0, preview.shape[1] - 1)
    z = preview[rows, cols]
    finite = np.isfinite(z)
    rgb = np.empty((z.size, 3), np.float32)
    lit = SHADE_FLOOR + (1 - SHADE_FLOOR) * shade[rows, cols][finite]
    rgb[finite] = colourize(z[finite], scale) * lit[:, np.newaxis]
    rgb[~finite] = NAN_RGB
    rgba = np.zeros((height, width, 4), np.uint8)
    rgba[inside, :3] = rgb.astype(np.uint8)
    rgba[inside, 3] = np.where(z == 0, 0, 255)
    lon, lat = transformer(WEB_MERCATOR, WGS84).transform([mx0, mx1], [my0, my1])
    return rgba, [[lat[0], lon[0]], [lat[1], lon[1]]]


# --- Session --------------------------------------------------------------------------------


def new_cache() -> tempfile.TemporaryDirectory[str]:
    # Deleted by cleanup(), or when the app stops.
    return tempfile.TemporaryDirectory(prefix="hoyde-explore-", ignore_cleanup_errors=True)


def init_state() -> None:
    ss = st.session_state
    defaults: dict[str, Any] = {
        "zone": DEFAULT_ZONE,
        "zone_before": DEFAULT_ZONE,
        "calls": DEFAULT_CALLS,
        "use_cache": True,
        "opacity": 0.8,
        "applied_drawing": None,
        "result": None,
    }
    for key, value in defaults.items():
        if key not in ss:
            ss[key] = value
    if "cache_dir" not in ss:
        ss.cache_dir = new_cache()
    if "xmin" not in ss:
        set_bbox(DEFAULT_BBOX)
    # A drawing arrives after the bbox inputs are made, when they can no longer be changed, so
    # it is put here and applied at the start of the next run.
    if "pending_bbox" in ss:
        set_bbox(ss.pop("pending_bbox"))


def current_bbox() -> Bbox:
    ss = st.session_state
    return ss.xmin, ss.ymin, ss.xmax, ss.ymax


def set_bbox(bbox: Bbox) -> None:
    for key, value in zip(BBOX_KEYS, bbox, strict=True):
        lo, hi = X_RANGE if key.startswith("x") else Y_RANGE
        st.session_state[key] = min(max(float(value), lo), hi)


def valid(bbox: Bbox) -> bool:
    xmin, ymin, xmax, ymax = bbox
    return xmin < xmax and ymin < ymax


def cache_path() -> Path:
    return Path(st.session_state.cache_dir.name)


def on_zone_change() -> None:
    """Keep the same place on the ground when the zone changes."""
    ss = st.session_state
    if valid(current_bbox()):
        set_bbox(reproject(current_bbox(), EPSG[ss.zone_before], EPSG[ss.zone]))
    ss.zone_before = ss.zone


def reset_session() -> None:
    ss = st.session_state
    ss.cache_dir.cleanup()
    ss.cache_dir = new_cache()
    ss.result = None


# --- Page -----------------------------------------------------------------------------------


def sidebar() -> tuple[bool, Any, Any]:
    """The controls; returns whether Fetch was clicked, and slots to fill in after a fetch."""
    ss = st.session_state
    with st.sidebar:
        st.header("Extent")
        st.selectbox("UTM zone", sorted(EPSG), key="zone", on_change=on_zone_change)
        west, east = st.columns(2)
        west.number_input("xmin (west)", *X_RANGE, step=1000.0, format="%.0f", key="xmin")
        east.number_input("xmax (east)", *X_RANGE, step=1000.0, format="%.0f", key="xmax")
        south, north = st.columns(2)
        south.number_input("ymin (south)", *Y_RANGE, step=1000.0, format="%.0f", key="ymin")
        north.number_input("ymax (north)", *Y_RANGE, step=1000.0, format="%.0f", key="ymax")
        st.caption(f"Metres in EPSG:{EPSG[ss.zone]}. Or draw a rectangle on the map.")
        plan_slot = st.container()

        st.header("Fetch")
        st.number_input("Calls", min_value=1, max_value=100, step=1, key="calls")
        st.checkbox("Use the cache", key="use_cache", help="Off: cache_path=None")
        clicked = st.button(
            "Fetch", type="primary", width="stretch", disabled=not valid(current_bbox())
        )
        st.button(
            "Reset session",
            on_click=reset_session,
            width="stretch",
            help="Delete the cache and start a new, empty one",
        )
        cache_slot = st.container()

        st.header("Map")
        st.slider("Overlay opacity", 0.0, 1.0, step=0.05, key="opacity")
    return clicked, plan_slot, cache_slot


def show_plan(plan: Plan | None) -> None:
    if plan is None:
        st.error("The bbox needs xmin < xmax and ymin < ymax.")
        return
    st.markdown(
        f"**{plan.rows:,} × {plan.cols:,} cells**, {plan.rows * plan.cols * 4 / 1e6:,.1f} MB\n\n"
        f"{len(plan.patches)} patches: {len(plan.download)} to download, "
        f"{len(plan.cached)} cached, {len(plan.outside)} outside Norway"
    )
    if len(plan.download) > MANY_DOWNLOADS:
        st.warning(f"{len(plan.download)} downloads, at 0.5 to 2.5 s each.")


def show_cache(path: Path) -> None:
    files = list(path.rglob("*.zlib"))
    size = sum(f.stat().st_size for f in files)
    st.caption(f"Cache: {len(files)} patches, {size / 1e6:.2f} MB, in")
    st.code(str(path), language=None)


def patch_layer(state: str, members: tuple[Patch, ...]) -> folium.FeatureGroup:
    colour = PATCH_COLOURS[state]
    name = f'<span style="color:{colour}">■</span> Patches {state} ({len(members)})'
    group = folium.FeatureGroup(name=name)
    for patch in members:
        folium.Polygon(
            ring(patch.bounds, patch.epsg),
            color=colour,
            weight=1,
            fill=True,
            fill_opacity=0.08,
            tooltip=f"{patch}: {state}",
        ).add_to(group)
    return group


def show_map(bbox: Bbox, zone: int, plan: Plan | None, result: Result | None) -> None:
    epsg = EPSG[zone]
    m = folium.Map(tiles=None, control_scale=True)
    folium.TileLayer(
        KARTVERKET.format(layer="topograatone"), attr="© Kartverket", name="Kartverket, grey"
    ).add_to(m)
    folium.TileLayer(
        KARTVERKET.format(layer="topo"), attr="© Kartverket", name="Kartverket", show=False
    ).add_to(m)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", show=False).add_to(m)

    if result is not None:
        folium.raster_layers.ImageOverlay(
            result.views.overlay,
            bounds=result.views.overlay_bounds,
            opacity=st.session_state.opacity,
            name="Heights, last fetch",
        ).add_to(m)
        if result.stats.peak is not None:
            lon, lat = transformer(EPSG[result.zone], WGS84).transform(*result.stats.peak)
            peak = folium.FeatureGroup(name="Highest cell").add_to(m)
            folium.CircleMarker(
                [lat, lon],
                radius=6,
                color=INK,
                weight=2,
                fill=True,
                fill_color="#ffffff",
                fill_opacity=1,
                tooltip=f"Highest cell: {result.stats.highest:.1f} m",
            ).add_to(peak)

    if plan is not None:
        if len(plan.patches) <= MAX_MAP_PATCHES:
            for state, members in (
                (OUTSIDE, plan.outside),
                (DOWNLOAD, plan.download),
                (CACHED, plan.cached),
            ):
                if members:
                    patch_layer(state, members).add_to(m)
        outline = ring(bbox, epsg, per_edge=20)
        folium.Polygon(outline, color=INK, weight=2, fill=False, tooltip="The bbox").add_to(
            folium.FeatureGroup(name="The bbox").add_to(m)
        )
        lats, lons = [p[0] for p in outline], [p[1] for p in outline]
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(30, 30))

    Draw(
        draw_options={
            "rectangle": {"shapeOptions": {"color": INK, "weight": 2}},
            **dict.fromkeys(["polyline", "polygon", "circle", "marker", "circlemarker"], False),
        },
        edit_options={"edit": False, "remove": False},
    ).add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)

    out = st_folium(
        m, key="map", height=600, use_container_width=True, returned_objects=["last_active_drawing"]
    )
    if plan is not None and len(plan.patches) > MAX_MAP_PATCHES:
        st.caption(f"{len(plan.patches):,} patches: too many to draw.")
    drawing = (out or {}).get("last_active_drawing")
    if drawing:
        key = json.dumps(drawing["geometry"], sort_keys=True)
        if key != st.session_state.applied_drawing:
            st.session_state.applied_drawing = key
            corners = np.array(drawing["geometry"]["coordinates"][0])
            (lon0, lat0), (lon1, lat1) = corners.min(axis=0), corners.max(axis=0)
            st.session_state.pending_bbox = reproject((lon0, lat0, lon1, lat1), WGS84, epsg)
            st.rerun()


def show_calls(r: Result) -> None:
    first, later = r.calls[0], r.calls[1:]
    tiles = st.columns(4)
    tiles[0].metric("First call", f"{first.seconds:.3f} s")
    if later:
        median = float(np.median([call.seconds for call in later]))
        tiles[1].metric("Later calls, median", f"{median:.3f} s")
        tiles[2].metric("First / later", f"{first.seconds / median:,.0f}×" if median > 0 else "–")
    tiles[3].metric("Downloads, all calls", sum(call.downloads for call in r.calls))

    if all(call.digest == first.digest for call in r.calls):
        st.success(f"Every call returned the same values (blake2b {first.digest}).")
    else:
        st.error("The calls returned different values: see the digests below.")
    for warning in r.warnings:
        st.warning(warning)

    chart, table = st.columns([3, 2])
    fig = go.Figure(
        go.Scatter(
            x=[c.number for c in r.calls],
            y=[c.seconds for c in r.calls],
            mode="lines+markers",
            line={"color": SERIES, "width": 2},
            marker={"color": SERIES, "size": 9},
            customdata=[c.downloads for c in r.calls],
            hovertemplate="Call %{x}: %{y:.3f} s, %{customdata} downloads<extra></extra>",
        )
    )
    fig.update_layout(
        title="Seconds per call (log scale)",
        xaxis={"title": "Call", "dtick": 1},
        yaxis={"title": "s", "type": "log"},
        height=320,
        margin={"t": 50, "b": 40, "l": 50, "r": 10},
    )
    chart.plotly_chart(fig)
    zero_filled = len(make_plan(r.bbox, r.zone, None).outside)
    table.dataframe(
        [
            {
                "call": c.number,
                "seconds": round(c.seconds, 4),
                "downloads": c.downloads,
                "zero-filled": zero_filled,
                "digest": c.digest,
            }
            for c in r.calls
        ],
        hide_index=True,
    )


def show_heights(r: Result) -> None:
    h, s, v = r.heights, r.stats, r.views
    rows, cols = h.values.shape
    tiles = st.columns(4)
    tiles[0].metric("Cells", f"{rows:,} × {cols:,}", help=f"{h.values.nbytes / 1e6:,.1f} MB")
    tiles[1].metric("Lowest / highest", f"{s.lowest:.1f} / {s.highest:.1f} m")
    tiles[2].metric("Mean, without 0.0", "–" if s.land_mean is None else f"{s.land_mean:.1f} m")
    tiles[3].metric(
        "0.0", f"{s.zero_share:.1%}", help="The sea, outside Norway, holes in the model"
    )
    tiles = st.columns(4)
    tiles[0].metric("NaN", f"{s.nans:,}", help="Not seen so far: shown in red on the map")
    tiles[1].metric("Below 0", f"{s.negatives:,}", help="Down to -0.4 m at the coast is expected")
    if s.peak is not None:
        tiles[2].metric("Highest cell at", f"{s.peak[0]:,.0f}, {s.peak[1]:,.0f}")
    tiles[3].metric("Zone", f"{h.utmzone} (EPSG:{EPSG[h.utmzone]})")
    cache_arg = "None" if r.cache_path is None else f'Path(r"{r.cache_path}")'
    st.code(
        f"heights({', '.join(f'{x:.0f}' for x in r.bbox)}, utmzone={r.zone}, "
        f"cache_path={cache_arg})\n"
        f"# returned bounds: {h.xmin:.0f}, {h.ymin:.0f}, {h.xmax:.0f}, {h.ymax:.0f}",
        language="python",
    )

    heat, shade, histogram = st.tabs(["Heatmap", "Hillshade", "Histogram"])
    with heat:
        st.plotly_chart(heatmap_figure(h, v, s))
        note = f"Every {v.heatmap_step}. cell in each direction. " if v.heatmap_step > 1 else ""
        st.caption(f"{note}Grey lines: the edges of the 10 km patches.")
    with shade:
        st.image((v.shade * 255).astype(np.uint8), width="stretch")
        st.caption(
            "Lit from the north-west. Seams between patches, stripes or steps would show here."
        )
    with histogram:
        st.plotly_chart(histogram_figure(v))


def heatmap_figure(h: Heights, v: Views, s: Stats) -> go.Figure:
    z, step = v.heatmap, v.heatmap_step
    # The centre of each cell shown, so that hovering gives a cell's true place and value.
    xs = h.xmin + (np.arange(z.shape[1]) * step + 0.5) * RESOLUTION_M
    ys = h.ymax - (np.arange(z.shape[0]) * step + 0.5) * RESOLUTION_M
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=xs,
            y=ys,
            zmin=s.scale[0],
            zmax=s.scale[1],
            colorscale=[[i / (len(RAMP) - 1), c] for i, c in enumerate(RAMP)],
            colorbar={"title": "m"},
            hovertemplate="x %{x:.0f}, y %{y:.0f}: %{z:.1f} m<extra></extra>",
        )
    )
    for x in range(math.ceil(h.xmin / PATCH_M) * PATCH_M, int(h.xmax), PATCH_M):
        if x > h.xmin:
            fig.add_vline(x=x, line={"color": GRID, "width": 1})
    for y in range(math.ceil(h.ymin / PATCH_M) * PATCH_M, int(h.ymax), PATCH_M):
        if y > h.ymin:
            fig.add_hline(y=y, line={"color": GRID, "width": 1})
    fig.update_layout(
        title="Heights",
        xaxis={"title": f"x (EPSG:{EPSG[h.utmzone]})", "tickformat": "d"},
        yaxis={"title": "y", "tickformat": "d", "scaleanchor": "x", "scaleratio": 1},
        height=700,
        margin={"t": 50, "b": 40, "l": 70, "r": 10},
    )
    return fig


def histogram_figure(v: Views) -> go.Figure:
    counts, edges = v.histogram
    fig = go.Figure(
        go.Bar(
            x=(edges[:-1] + edges[1:]) / 2 if len(edges) else [],
            y=counts,
            marker={"color": SERIES, "line": {"width": 0}},
            hovertemplate="%{x:.1f} m: %{y:,} cells<extra></extra>",
        )
    )
    fig.update_layout(
        title="Cells by height, 0.0 left out",
        xaxis={"title": "m"},
        yaxis={"title": "Cells"},
        bargap=0.1,
        height=400,
        margin={"t": 50, "b": 40, "l": 60, "r": 10},
    )
    return fig


def main() -> None:
    st.set_page_config(page_title="hoyde explorer", layout="wide")
    init_state()
    ss = st.session_state
    clicked, plan_slot, cache_slot = sidebar()

    st.title("hoyde explorer")
    st.caption(f"hoyde {version('hoyde')}. Heights © Kartverket, CC BY 4.0.")
    bbox, zone = current_bbox(), ss.zone
    if clicked:
        ss.result = fetch(bbox, zone, ss.calls, cache_path() if ss.use_cache else None)

    store = DirectoryStore(cache_path()) if ss.use_cache else None
    plan = make_plan(bbox, zone, store) if valid(bbox) else None
    with plan_slot:
        show_plan(plan)
    with cache_slot:
        show_cache(cache_path())

    show_map(bbox, zone, plan, ss.result)
    result: Result | None = ss.result
    if result is not None:
        st.header("Calls")
        show_calls(result)
        st.header("Heights")
        show_heights(result)


if __name__ == "__main__":
    main()
