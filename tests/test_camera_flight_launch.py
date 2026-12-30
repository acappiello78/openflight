"""Launch angles from the ball's flight in a camera clip."""

from datetime import datetime
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from openflight import server as server_module
from openflight.camera.flight_launch import FlightGeometry, _pixels, estimate_flight_launch
from openflight.launch_monitor import Shot

GEOMETRY = FlightGeometry(0.10, 1.83, 0.021, 520.0, center_y_px=160.0)
STEP_NS = 2_320_000
TRIGGER = 67
SPEED_MPH = 94.0
TEE_PX = (162.0, 150.0)


def _clip(vertical=24.0, horizontal=3.0, ball=40, sky=170, shaft=False, flies=True):
    """A still scene, a ball that leaves the tee and, if asked, a moving shaft."""
    noise = np.random.default_rng(3)
    stamps = np.arange(91, dtype=np.int64) * STEP_NS
    impact_s = stamps[TRIGGER + 1] / 1e9
    frames = []
    for index in range(91):
        image = np.full((200, 320), sky, dtype=np.float32)
        image[165:] = 110
        after = stamps[index] / 1e9 - impact_s
        if after <= 0:
            cv2.circle(image, (162, 150), 6, 230.0, -1)
        elif flies:
            x, y = _pixels(
                np.array(after), vertical, horizontal, SPEED_MPH / 2.23694, TEE_PX, GEOMETRY
            )
            depth = 1.83 + SPEED_MPH / 2.23694 * after
            radius = 520.0 * 0.04267 / depth / 2
            cv2.circle(
                image,
                (int(round(float(x) * 16)), int(round(float(y) * 16))),
                int(round(radius * 16)),
                float(ball),
                -1,
                cv2.LINE_AA,
                4,
            )
        if shaft and index > TRIGGER - 6:
            left = 100 + 9 * (index - TRIGGER)
            cv2.line(image, (left, 0), (left + 60, 150), 60.0, 2)
        frames.append(np.clip(image + noise.normal(0, 1.5, image.shape), 0, 255))
    return np.asarray(frames, dtype=np.uint8), stamps


def _estimate(frames, stamps, speed=SPEED_MPH):
    return estimate_flight_launch(
        frames,
        stamps,
        trigger_ns=int(stamps[TRIGGER]),
        geometry=GEOMETRY,
        ball_speed_mph=speed,
    )


@pytest.mark.parametrize("ball", [40, 250])
@pytest.mark.parametrize("shaft", [False, True])
def test_follows_a_dark_or_a_bright_ball(ball, shaft):
    launch = _estimate(*_clip(ball=ball, shaft=shaft))

    assert launch.status == "accepted"
    assert launch.vertical_deg == pytest.approx(24.0, abs=1.0)
    assert launch.horizontal_deg == pytest.approx(3.0, abs=1.0)


@pytest.mark.parametrize(("vertical", "horizontal"), [(12.0, -6.0), (30.0, 15.0)])
def test_reads_low_and_wide_shots(vertical, horizontal):
    launch = _estimate(*_clip(vertical=vertical, horizontal=horizontal))

    assert launch.accepted
    assert launch.vertical_deg == pytest.approx(vertical, abs=1.0)
    assert launch.horizontal_deg == pytest.approx(horizontal, abs=1.0)


@pytest.mark.parametrize("shaft", [False, True])
def test_withholds_when_no_ball_flies(shaft):
    assert not _estimate(*_clip(flies=False, shaft=shaft)).accepted


def test_withholds_without_a_usable_speed():
    assert not _estimate(*_clip(), speed=None).accepted


@pytest.fixture(name="live")
def _live(monkeypatch, tmp_path):
    frames, stamps = _clip()
    np.savez(
        tmp_path / "frames.npz",
        frames=frames,
        host_timestamp_ns=stamps,
        trigger_host_timestamp_ns=stamps[TRIGGER],
        pre_trigger_count=np.int32(TRIGGER),
    )
    config = {"mount_height_m": 0.10, "flight_focal_px": 520.0}
    monkeypatch.setattr(server_module, "camera_capture_config", config)
    monkeypatch.setattr(server_module, "iwr6843_runtime_config", {"array_depth_m": 0.027})
    monkeypatch.setattr(
        server_module,
        "iwr6843_runtime",
        SimpleNamespace(calibration=SimpleNamespace(tee_range_m=1.857, tee_ball_height_m=0.021)),
    )
    monkeypatch.setattr(
        server_module,
        "camera_capture_runtime",
        SimpleNamespace(
            vertical_crop_status=lambda: {"vertical_offset_px": -60},
            camera_analysis_eligible=False,
        ),
    )
    return config, SimpleNamespace(valid=True, path=tmp_path, metadata={})


def _radar_shot():
    return Shot(
        ball_speed_mph=SPEED_MPH,
        timestamp=datetime.now(),
        launch_angle_vertical=40.5,
        launch_angle_vertical_source="radar",
        launch_angle_horizontal=9.0,
        launch_angle_horizontal_source="radar",
        angle_source="radar",
    )


def test_camera_angles_replace_the_radars_even_in_poor_club_light(live):
    _config, capture = live
    shot = _radar_shot()

    server_module._fuse_camera_measurements(shot, capture)

    assert shot.launch_angle_vertical == pytest.approx(24.0, abs=1.0)
    assert shot.launch_angle_horizontal == pytest.approx(3.0, abs=1.0)
    assert shot.launch_angle_vertical_source == "camera"
    assert shot.launch_angle_horizontal_source == "camera"
    assert shot.angle_source == "camera"
    assert shot.experimental_fused_status == "rejected_lighting_quality"


def test_radar_stays_when_the_option_is_off_or_the_flight_unclear(live, tmp_path):
    config, capture = live
    config["flight_focal_px"] = None
    shot = _radar_shot()
    assert not server_module._apply_camera_flight_launch(shot, capture)

    config["flight_focal_px"] = 520.0
    frames, stamps = _clip(flies=False)
    np.savez(
        tmp_path / "frames.npz",
        frames=frames,
        host_timestamp_ns=stamps,
        trigger_host_timestamp_ns=stamps[TRIGGER],
        pre_trigger_count=np.int32(TRIGGER),
    )
    assert not server_module._apply_camera_flight_launch(shot, capture)

    assert (shot.launch_angle_vertical, shot.launch_angle_vertical_source) == (40.5, "radar")
    assert (shot.launch_angle_horizontal, shot.launch_angle_horizontal_source) == (9.0, "radar")
