from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from h9control.app.config import ConfigManager
from h9control.app.ui import qt_settings
from h9control.app.ui.qt_settings import SettingsWidget, TouchScrollHandler


def _ensure_qapplication() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _make_widget(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> SettingsWidget:
    monkeypatch.setattr(
        qt_settings.sd, "query_devices", lambda device=None, kind=None: []
    )
    app = _ensure_qapplication()
    widget = SettingsWidget(config)
    widget.deleteLater()
    app.processEvents()
    return widget


def test_raising_min_bpm_pushes_max_above_it(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    widget = _make_widget(monkeypatch, config)
    assert widget._bpm_min_spin.value() == 90
    assert widget._bpm_max_spin.value() == 150

    widget._bpm_min_spin.setValue(150)

    assert widget._bpm_min_spin.value() == 150
    assert widget._bpm_max_spin.value() == 160
    assert config.audio_min_bpm == 150.0
    assert config.audio_max_bpm == 160.0
    widget.deleteLater()


def test_bpm_range_stays_valid_at_upper_boundary(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    widget = _make_widget(monkeypatch, config)

    widget._bpm_min_spin.setValue(230)

    assert widget._bpm_min_spin.value() == 230
    assert widget._bpm_max_spin.value() == 240
    assert config.audio_min_bpm < config.audio_max_bpm
    widget.deleteLater()


def test_lowering_max_bpm_pushes_min_below_it(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    widget = _make_widget(monkeypatch, config)

    widget._bpm_max_spin.setValue(90)

    assert widget._bpm_min_spin.value() == 80
    assert widget._bpm_max_spin.value() == 90
    assert config.audio_min_bpm == 80.0
    assert config.audio_max_bpm == 90.0
    widget.deleteLater()


def test_bpm_range_stays_valid_at_lower_boundary(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    widget = _make_widget(monkeypatch, config)

    widget._bpm_max_spin.setValue(50)

    assert widget._bpm_min_spin.value() == 40
    assert widget._bpm_max_spin.value() == 50
    assert config.audio_min_bpm < config.audio_max_bpm
    widget.deleteLater()


def _mock_devices(monkeypatch: pytest.MonkeyPatch, devices: list[dict]) -> None:
    def query_devices(device=None, kind=None):
        if device is None:
            return devices
        return devices[device]

    monkeypatch.setattr(qt_settings.sd, "query_devices", query_devices)


def test_selecting_mono_device_saves_valid_channels(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    _mock_devices(
        monkeypatch,
        [
            {"name": "USB Stereo", "max_input_channels": 2, "hostapi": 0},
            {"name": "USB Mono", "max_input_channels": 1, "hostapi": 0},
        ],
    )
    config.audio_input_device_id = 0
    app = _ensure_qapplication()
    widget = SettingsWidget(config)
    try:
        widget._device_combo.setCurrentIndex(1)
        assert config.audio_input_device_id == 1
        assert config.audio_selected_channels == [0, 0]
    finally:
        widget.deleteLater()
        app.processEvents()


def test_loading_settings_does_not_schedule_a_config_save(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"lock_delay": True, "theme_mode": "dark"}), encoding="utf-8"
    )
    manager = ConfigManager(path)
    assert manager._dirty is False
    _mock_devices(monkeypatch, [])
    app = _ensure_qapplication()
    widget = SettingsWidget(manager)
    try:
        assert widget._lock_delay_checkbox.isChecked() is True
        assert manager._dirty is False
        assert manager._save_timer is None
    finally:
        widget.deleteLater()
        app.processEvents()


def test_touch_scroll_handler_stops_dragging_without_left_button(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    _mock_devices(monkeypatch, [])
    app = _ensure_qapplication()
    widget = SettingsWidget(config)
    try:
        scroll_area = widget._scroll_area
        assert scroll_area is not None
        handler = TouchScrollHandler(scroll_area)
        viewport = scroll_area.viewport()
        press = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseButtonPress,
            QtCore.QPointF(10, 10),
            QtCore.QPointF(10, 10),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        hover_move = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove,
            QtCore.QPointF(10, 20),
            QtCore.QPointF(10, 20),
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        handler.eventFilter(viewport, press)
        assert handler._dragging is True
        handler.eventFilter(viewport, hover_move)
        assert handler._dragging is False
    finally:
        widget.deleteLater()
        app.processEvents()


def test_populate_channels_preserves_outer_signal_block(
    monkeypatch: pytest.MonkeyPatch, config: ConfigManager
) -> None:
    devices = [
        {"name": "USB Input", "max_input_channels": 2, "hostapi": 0},
    ]

    def query_devices(device=None, kind=None):
        if device is None:
            return devices
        return devices[device]

    monkeypatch.setattr(qt_settings.sd, "query_devices", query_devices)
    app = _ensure_qapplication()
    widget = SettingsWidget(config)
    try:
        combo = widget._channel_left_combo
        assert combo is not None
        combo.blockSignals(True)
        try:
            widget._populate_channels(0)
            assert combo.signalsBlocked() is True
        finally:
            combo.blockSignals(False)
        assert combo.count() == 2
    finally:
        widget.deleteLater()
        app.processEvents()
