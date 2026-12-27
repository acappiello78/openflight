"""New bay measures reach the running board: windows, ball fit, tracker, trigger."""

from __future__ import annotations

import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest

import openflight.server as server_module
from openflight.iwr6843.board_calibration import BoardCalibration
from openflight.iwr6843.calibration import Calibration
from openflight.iwr6843.lcmf import LCMFResult
from openflight.iwr6843.monitor import (
    DEFAULT_IWR6843_CONFIG,
    IWR6843CaptureMonitor,
    self_trigger_from_flags,
)
from openflight.iwr6843.runtime import IWR6843Runtime
from tests.test_iwr6843_monitor import FakeButton, FakeRadar, _raw_dump

DEPTH_M = 0.027


class Radar(FakeRadar):
    """Records the commands and heights the board receives."""

    def __init__(self):
        super().__init__(_raw_dump())
        self.commands = []
        self.heights = []

    def send_config(self, path, lines=None):
        super().send_config(path, lines)
        self.commands.append(next(x for x in lines if x.startswith("phaseCaptureCfg")))

    def cmd(self, command, *_args, **_kwargs):
        self.commands.append(command)
        return "Done"

    def set_ball_fit_heights(self, radar_height_m, ball_height_m):
        self.heights.append((radar_height_m, ball_height_m))
        return True

    def wait_trigger_notice(self, buffered=b"", *_args, **_kwargs):
        threading.Event().wait(0.005)
        return False, buffered


def _trigger(tape_m):
    return self_trigger_from_flags(
        enabled=True,
        tee_from_front_m=tape_m,
        config_path=DEFAULT_IWR6843_CONFIG,
        array_depth_m=DEPTH_M,
        range_bias_m=0.066,
    )


@pytest.fixture(name="rig", params=[True, False], ids=["self-trigger", "sound"])
def _rig(request, tmp_path, monkeypatch):
    radar = Radar()
    calibration = Calibration.identity()
    calibration.tee_range_m = 1.575 + DEPTH_M
    calibration.tee_ball_height_m = 0.04
    calibration.meta["radar_height_m"] = 0.054
    trigger = _trigger(1.575) if request.param else None
    monitor = IWR6843CaptureMonitor(
        config_path=DEFAULT_IWR6843_CONFIG,
        output_dir=tmp_path,
        radar=radar,
        button_factory=FakeButton,
        self_trigger=trigger,
        tee_range_m=calibration.tee_range_m,
        board_calibration=replace(BoardCalibration.from_calibration(calibration), pitch_deg=10.2),
    )
    runtime = IWR6843Runtime(
        capture_monitor=monitor, calibration=calibration, net_range_m=4.6 + DEPTH_M
    )
    monitor.start(onboard_track_config=runtime.track_config_command())
    monkeypatch.setattr(server_module, "iwr6843_runtime", runtime)
    monkeypatch.setattr(
        server_module, "iwr6843_runtime_config", {"enabled": True, "array_depth_m": DEPTH_M}
    )
    monkeypatch.setattr(server_module, "camera_capture_config", {})
    monkeypatch.setattr(server_module, "iwr6843_setup_poller", None)
    monkeypatch.setattr(server_module, "_iwr6843_geometry_revision", 0)
    monkeypatch.setattr(server_module, "_iwr6843_setup_confirmed", False)
    monkeypatch.setattr(server_module, "_iwr6843_shots_since_setup", 0)
    monkeypatch.setattr(server_module, "ball_speed_correction_distance_ft", 0.0)
    monkeypatch.setattr(server_module, "ball_speed_correction_ball_above_radar_ft", 0.0)
    monkeypatch.setattr(server_module, "get_session_logger", lambda: None)
    monkeypatch.setattr(server_module.socketio, "emit", lambda *_a, **_k: None)
    yield SimpleNamespace(radar=radar, monitor=monitor, runtime=runtime)
    monitor.stop()


def test_new_measures_reach_the_board(rig):
    rig.radar.commands.clear()
    tee_m = 1.9 + DEPTH_M

    result = server_module.handle_set_iwr6843_geometry(
        {"tee_m": tee_m, "ball_height_m": 0.021, "mat_offset_m": -0.02, "net_m": 9.0}
    )

    assert result["ok"], result
    assert rig.monitor.tee_range_m == rig.runtime.calibration.tee_range_m == tee_m
    assert rig.monitor.board_calibration.pitch_deg == 10.2
    assert rig.radar.heights[-1] == (pytest.approx(0.074), 0.021)
    sent = rig.radar.commands
    assert sent[0].startswith("phaseCaptureCfg")
    assert rig.runtime.track_config_command() in sent
    config = server_module.iwr6843_runtime_config
    assert config["tee_slant_range_m"] == pytest.approx(1.9)
    if rig.monitor.self_trigger is not None:
        expected = _trigger(1.9)
        assert expected.command in sent
        assert expected.command != _trigger(1.575).command
        assert config["trigger_aim"] == expected.aim.as_dict()


def test_confirming_the_same_measures_does_not_restart_the_board(rig):
    rig.radar.commands.clear()
    assert server_module.handle_set_iwr6843_geometry({})["ok"]
    assert not rig.radar.commands


def test_a_tee_outside_the_capture_window_changes_nothing(rig):
    rig.radar.commands.clear()
    result = server_module.handle_set_iwr6843_geometry({"tee_m": 4.0, "net_m": 9.0})
    assert not result["ok"]
    assert not rig.radar.commands
    assert rig.runtime.calibration.tee_range_m == 1.575 + DEPTH_M


def test_a_board_that_refuses_keeps_the_old_setup(rig):
    old = (rig.monitor.tee_range_m, rig.monitor.board_calibration, rig.monitor.self_trigger)
    rig.radar.config_errors.append(RuntimeError("no answer"))
    result = server_module.handle_set_iwr6843_geometry({"tee_m": 1.9})
    assert not result["ok"]
    assert old == (
        rig.monitor.tee_range_m,
        rig.monitor.board_calibration,
        rig.monitor.self_trigger,
    )
    assert rig.runtime.calibration.tee_range_m == 1.575 + DEPTH_M
    assert server_module.handle_set_iwr6843_geometry({"tee_m": 1.9})["ok"]


def test_self_trigger_refuses_a_ball_too_close(rig):
    result = server_module.handle_set_iwr6843_geometry({"tee_m": 1.35})
    assert result["ok"] is (rig.monitor.self_trigger is None)


@pytest.mark.parametrize("wanted", [True, False])
@pytest.mark.parametrize("with_board", [True, False])
def test_host_angles_are_shown_only_when_asked(monkeypatch, wanted, with_board):
    shot = server_module.Shot(
        ball_speed_mph=95.0, timestamp=server_module.datetime.now(), impact_timestamp=1.0
    )
    measurement = LCMFResult(
        status="accepted",
        angle_deg=23.5,
        component_std_deg=1.0,
        horizontal_deg=2.0,
        horizontal_confidence=0.8,
    )
    capture = SimpleNamespace(
        valid=True,
        onboard_only=False,
        sequence=1,
        trigger_timestamp=1.0,
        raw=b"x",
        path=None,
        dump_duration_s=7.0,
        error=None,
        vetoed=False,
        outward=None,
    )
    result = SimpleNamespace(capture=capture, measurement=measurement, club_path=None, onboard=None)
    if with_board:
        # A board launch already on the shot gives way to the Pi's accepted one.
        shot.launch_angle_vertical = 30.0
    runtime = SimpleNamespace(
        process_shot=lambda **_k: result, self_trigger_enabled=False, azimuth_offset_deg=0.0
    )
    monkeypatch.setattr(server_module, "iwr6843_runtime", runtime)
    monkeypatch.setattr(server_module, "iwr6843_runtime_config", {"host_angles": wanted})
    monkeypatch.setattr(server_module, "get_session_logger", lambda: None)
    monkeypatch.setattr(server_module.socketio, "emit", lambda *_a, **_k: None)

    server_module._process_iwr6843_angle(shot)

    before = 30.0 if with_board else None
    assert shot.launch_angle_vertical == (23.5 if wanted else before)
    assert shot.launch_angle_horizontal == (2.0 if wanted else None)
