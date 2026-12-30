"""Camera-only vertical and horizontal launch from the ball's flight in the clip.

The ball is followed as whatever differs from the still background, darker or
brighter: against the sky it is a dark dot, against trees or turf it can be
either. A physical flight (known OPS speed, measured tee distance) is searched
for in those dots, so branches, the club and turf spray do not have to be told
apart one by one: they do not fly like a ball from the tee.

One pixel of image is worth less than the lens scale: ``focal_px`` fixes how
many degrees a pixel is, and an error there moves every launch angle together.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

MPH_PER_MS = 2.23694
BALL_DIAMETER_M = 0.04267
GRAVITY_MS2 = 9.81
# Share of its speed a ball loses per second right after impact.
DRAG_PER_S = 0.35
MIN_POINTS = 7
MATCH_PX = 3.0
SIDE_COST_PER_DEG = 0.05


@dataclass(frozen=True)
class FlightGeometry:
    """Where the camera and the ball are, in metres, and the lens scale."""

    camera_height_m: float
    tee_forward_m: float
    ball_height_m: float
    focal_px: float
    # Image row and column of the lens axis; a moved sensor crop moves the row.
    center_x_px: float = 160.0
    center_y_px: float = 100.0


@dataclass(frozen=True)
class FlightLaunch:
    """Launch angles seen by the camera, or why there are none."""

    status: str
    vertical_deg: float | None = None
    horizontal_deg: float | None = None
    points: int = 0
    span_frames: int = 0
    residual_px: float | None = None
    vertical_spread_deg: float | None = None
    impact_frame: float | None = None
    track: tuple[tuple[int, float, float], ...] = ()

    @property
    def accepted(self) -> bool:
        """Whether both angles can be shown."""
        return self.status == "accepted"


def find_tee_ball(
    frames: np.ndarray, trigger_frame: int, geometry: FlightGeometry
) -> tuple[float, float] | None:
    """The ball at rest: the ball-sized patch near the tee that is gone afterwards."""
    before = np.median(frames[: max(5, trigger_frame - 45)], axis=0)
    after = np.median(frames[-5:], axis=0)
    diameter = geometry.focal_px * BALL_DIAMETER_M / geometry.tee_forward_m
    size = 2 * int(round(diameter / 2)) + 1
    yy, xx = np.mgrid[:size, :size] - size // 2
    disc = (np.hypot(xx, yy) <= diameter / 2).astype(np.float32)
    ring_size = size + 6
    ry, rx = np.mgrid[:ring_size, :ring_size] - ring_size // 2
    radius = np.hypot(rx, ry)
    ring = ((radius > diameter / 2 + 1) & (radius <= diameter / 2 + 3)).astype(np.float32)
    change = np.abs(before - after).astype(np.float32)
    score = cv2.filter2D(change, -1, disc / disc.sum()) - cv2.filter2D(
        change, -1, ring / ring.sum()
    )
    height, width = change.shape
    top, bottom = int(0.55 * height), int(0.93 * height)
    left, right = int(0.3 * width), int(0.7 * width)
    window = score[top:bottom, left:right]
    row, col = np.unravel_index(int(np.argmax(window)), window.shape)
    if window[row, col] < 8.0:
        return None
    y0, x0 = row + top, col + left
    half = size // 2 + 1
    patch = np.clip(change[y0 - half : y0 + half + 1, x0 - half : x0 + half + 1] - 6.0, 0, None)
    if patch.sum() <= 0:
        return float(x0), float(y0)
    py, px = np.mgrid[y0 - half : y0 + half + 1, x0 - half : x0 + half + 1]
    return float((patch * px).sum() / patch.sum()), float((patch * py).sum() / patch.sum())


def _dots(frame: np.ndarray, background: np.ndarray, largest_area: float) -> np.ndarray:
    """(x, y, diameter) of small compact patches that differ from the background."""
    found = []
    change = frame.astype(np.float32) - background
    for signed in (change, -change):
        for threshold in (10.0, 22.0):
            count, _labels, stats, centers = cv2.connectedComponentsWithStats(
                (signed > threshold).astype(np.uint8)
            )
            for index in range(1, count):
                _x, _y, width, height, area = stats[index]
                if not 3 <= area <= largest_area:
                    continue
                if max(width, height) > 2.2 * min(width, height) + 1 or area < 0.4 * width * height:
                    continue
                found.append((*centers[index], math.sqrt(4.0 * area / math.pi)))
    return np.asarray(found, dtype=float).reshape(-1, 3)


def _ball_sized(
    dots: np.ndarray, after_s: float, speed_ms: float, geometry: FlightGeometry
) -> np.ndarray:
    """The dots a ball could be that long after impact: pieces of shaft are too thin."""
    if not len(dots):
        return dots
    depth = geometry.tee_forward_m + 0.9 * speed_ms * max(after_s, 0.0)
    expected = geometry.focal_px * BALL_DIAMETER_M / depth
    return dots[(dots[:, 2] >= 0.45 * expected) & (dots[:, 2] <= 1.7 * expected + 1.0)]


def _pixels(
    seconds: np.ndarray,
    vertical_deg: np.ndarray,
    horizontal_deg: np.ndarray,
    speed_ms: float,
    tee_px: tuple[float, float],
    geometry: FlightGeometry,
) -> tuple[np.ndarray, np.ndarray]:
    """Image position of a ball ``seconds`` after impact (arrays broadcast)."""
    focal = geometry.focal_px
    tee = geometry.tee_forward_m
    drop = geometry.ball_height_m - geometry.camera_height_m
    pitch = math.atan2(drop, tee) + math.atan((tee_px[1] - geometry.center_y_px) / focal)
    lateral = (tee_px[0] - geometry.center_x_px) / focal * tee
    vertical = np.radians(vertical_deg)
    horizontal = np.radians(horizontal_deg)
    # OPS reads the part of the speed along its own line to the ball.
    along = np.cos(np.clip(vertical - math.radians(9.0), 0.0, None)) * np.cos(horizontal)
    path = speed_ms / along * (seconds - 0.5 * DRAG_PER_S * seconds**2)
    side = lateral + path * np.cos(vertical) * np.sin(horizontal)
    forward = tee + path * np.cos(vertical) * np.cos(horizontal)
    up = drop + path * np.sin(vertical) - 0.5 * GRAVITY_MS2 * seconds**2
    depth = forward * math.cos(pitch) + up * math.sin(pitch)
    rise = -forward * math.sin(pitch) + up * math.cos(pitch)
    return geometry.center_x_px + focal * side / depth, geometry.center_y_px - focal * rise / depth


def _least_squares(residual, start: np.ndarray, steps: np.ndarray) -> np.ndarray:
    """Small damped Gauss-Newton with soft weights; keeps the Pi free of SciPy."""
    values = start.astype(float)
    damping = 1e-3
    current = residual(values)

    def cost(errors: np.ndarray) -> float:
        return float(np.sum(np.sqrt(1.0 + errors**2) - 1.0))

    for _ in range(40):
        jacobian = np.stack(
            [(residual(values + step) - current) / step.sum() for step in np.diag(steps)], axis=1
        )
        weight = 1.0 / np.sqrt(1.0 + current**2)
        normal = jacobian.T @ (weight[:, None] * jacobian)
        gradient = jacobian.T @ (weight * current)
        move = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-9), -gradient)
        trial = residual(values + move)
        if cost(trial) < cost(current):
            values, current, damping = values + move, trial, max(damping / 4.0, 1e-6)
            if np.all(np.abs(move) < 1e-3):
                break
        else:
            damping *= 6.0
            if damping > 1e6:
                break
    return values


def estimate_flight_launch(  # pylint: disable=too-many-locals
    frames: np.ndarray,
    timestamps_ns: np.ndarray,
    *,
    trigger_ns: int,
    geometry: FlightGeometry,
    ball_speed_mph: float | None,
) -> FlightLaunch:
    """Vertical and horizontal launch from the clip, the tee distance and OPS speed."""
    if frames.ndim != 3 or len(frames) < 30 or len(timestamps_ns) != len(frames):
        return FlightLaunch("rejected_invalid_camera_frames")
    if ball_speed_mph is None or not 35.0 <= ball_speed_mph <= 220.0:
        return FlightLaunch("withheld_ball_speed_out_of_bounds")
    stamps = np.asarray(timestamps_ns, dtype=np.int64)
    seconds = (stamps - int(trigger_ns)) / 1e9
    trigger_frame = int(np.argmin(np.abs(seconds)))
    tee_px = find_tee_ball(frames, trigger_frame, geometry)
    if tee_px is None:
        return FlightLaunch("withheld_reference_ball_not_found")
    speed_ms = ball_speed_mph / MPH_PER_MS
    background = np.median(frames[: max(5, trigger_frame - 45)], axis=0).astype(np.float32)
    diameter = geometry.focal_px * BALL_DIAMETER_M / geometry.tee_forward_m
    first = max(0, trigger_frame - 4)
    dots = {
        index: _dots(frames[index], background, 1.3 * diameter**2)
        for index in range(first, len(frames))
    }
    height, width = frames.shape[1:]

    def distance_map(index: int, after_s: float) -> np.ndarray:
        """How far each pixel is from the nearest dot a ball could be."""
        points = _ball_sized(dots[index], after_s, speed_ms, geometry)
        if not len(points):
            return np.full((height, width), 99.0, dtype=np.float32)
        empty = np.full((height, width), 255, dtype=np.uint8)
        columns = np.clip(np.rint(points[:, 0]).astype(int), 0, width - 1)
        rows = np.clip(np.rint(points[:, 1]).astype(int), 0, height - 1)
        empty[rows, columns] = 0
        return cv2.distanceTransform(empty, cv2.DIST_L2, 5)

    vertical_grid, horizontal_grid = np.meshgrid(np.arange(2.0, 56.0, 1.0), np.arange(-26.0, 27.0))
    vertical_grid, horizontal_grid = vertical_grid.ravel(), horizontal_grid.ravel()
    best = (-1.0, 0.0, 0.0, 0.0)
    for impact in np.arange(trigger_frame - 4.0, trigger_frame + 13.0):
        impact_s = float(np.interp(impact, np.arange(len(frames)), seconds))
        # The first two frames are hidden by the club and the turf.
        wanted = [i for i in range(first, len(frames)) if i >= impact + 2]
        after = (seconds[wanted] - impact_s)[:, None]
        x, y = _pixels(after, vertical_grid, horizontal_grid, speed_ms, tee_px, geometry)
        inside = (x >= 0) & (x < width - 0.5) & (y >= 0) & (y < height - 0.5)
        columns = np.clip(np.rint(x), 0, width - 1).astype(int)
        rows = np.clip(np.rint(y), 0, height - 1).astype(int)
        maps = np.stack([distance_map(i, float(seconds[i]) - impact_s) for i in wanted])
        near = maps[np.arange(len(wanted))[:, None], rows, columns]
        gain = np.where(inside, np.clip(1.0 - near / 4.0, 0.0, 1.0), 0.0).sum(axis=0)
        # Between two equal tracks the straighter one is the likelier.
        gain = gain - SIDE_COST_PER_DEG * np.abs(horizontal_grid)
        top = int(np.argmax(gain))
        if gain[top] > best[0]:
            best = (
                float(gain[top]),
                float(vertical_grid[top]),
                float(horizontal_grid[top]),
                float(impact_s),
            )
    if best[0] < 3.0:
        return FlightLaunch("withheld_no_ball_flight")

    def follow(values: np.ndarray, reach: float) -> dict[int, np.ndarray]:
        track = {}
        for index in range(first, len(frames)):
            after = seconds[index] - values[2]
            if after < 0.004:
                continue
            points = _ball_sized(dots[index], float(after), speed_ms, geometry)
            if not len(points):
                continue
            x, y = _pixels(np.array(after), values[0], values[1], speed_ms, tee_px, geometry)
            gap = np.hypot(points[:, 0] - x, points[:, 1] - y)
            nearest = int(np.argmin(gap))
            if gap[nearest] <= reach:
                track[index] = points[nearest, :2]
        return track

    def fit(track: dict[int, np.ndarray], start: np.ndarray) -> np.ndarray:
        order = np.array(sorted(track))
        seen = np.stack([track[i] for i in order])

        def residual(values: np.ndarray) -> np.ndarray:
            x, y = _pixels(
                seconds[order] - values[2], values[0], values[1], speed_ms, tee_px, geometry
            )
            return np.concatenate([x - seen[:, 0], y - seen[:, 1]])

        return _least_squares(residual, start, np.array([0.05, 0.05, 5e-5]))

    values = np.array(best[1:])
    track: dict[int, np.ndarray] = {}
    for reach in (5.0, 4.0, MATCH_PX):
        track = follow(values, reach)
        if len(track) < 4:
            return FlightLaunch("withheld_insufficient_track", points=len(track))
        values = fit(track, values)
    track = follow(values, MATCH_PX)
    order = np.array(sorted(track))
    if len(order) < MIN_POINTS:
        return FlightLaunch("withheld_insufficient_track", points=len(order))
    x, y = _pixels(seconds[order] - values[2], values[0], values[1], speed_ms, tee_px, geometry)
    seen = np.stack([track[i] for i in order])
    residual_px = float(np.sqrt(np.mean((x - seen[:, 0]) ** 2 + (y - seen[:, 1]) ** 2)))
    halves = [
        fit({i: track[i] for i in order[part::2]}, values)[0]
        for part in (0, 1)
        if len(order[part::2]) >= 3
    ]
    spread = float(max(halves) - min(halves)) if len(halves) == 2 else math.inf
    impact_frame = float(np.interp(values[2], seconds, np.arange(len(frames))))
    # Frames where the ball should be in view: a real flight is seen in most.
    expected = 0
    for index in range(first, len(frames)):
        after = seconds[index] - values[2]
        if after < 0.004:
            continue
        px, py = _pixels(np.array(after), values[0], values[1], speed_ms, tee_px, geometry)
        expected += bool(0 <= px < width and 0 <= py < height)
    checks = (
        (residual_px <= 1.5, "track_residual"),
        (len(order) >= 0.5 * expected, "sparse_track"),
        (spread <= 3.0, "unstable_vertical"),
        (0.0 <= values[0] <= 55.0 and abs(values[1]) <= 25.0, "angle_out_of_bounds"),
        (-5.0 <= impact_frame - trigger_frame <= 13.0, "impact_time"),
    )
    failure = next((reason for passed, reason in checks if not passed), None)
    return FlightLaunch(
        status="accepted" if failure is None else f"withheld_{failure}",
        vertical_deg=float(values[0]),
        horizontal_deg=float(values[1]),
        points=len(order),
        span_frames=int(order[-1] - order[0]),
        residual_px=residual_px,
        vertical_spread_deg=spread,
        impact_frame=impact_frame,
        track=tuple((int(i), float(track[i][0]), float(track[i][1])) for i in order),
    )


__all__ = ["FlightGeometry", "FlightLaunch", "estimate_flight_launch", "find_tee_ball"]
