from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtGui, QtWidgets

from h9control.app.theme import apply_theme, detect_system_theme


def _ensure_qapplication() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def test_dark_palette_has_readable_tooltip_and_surface() -> None:
    app = _ensure_qapplication()
    apply_theme(app, "dark")
    try:
        palette = app.palette()
        tooltip_base = palette.color(QtGui.QPalette.ColorRole.ToolTipBase)
        tooltip_text = palette.color(QtGui.QPalette.ColorRole.ToolTipText)
        assert tooltip_base.lightness() < 100
        assert tooltip_text.lightness() > 200
        assert tooltip_base != tooltip_text
        # Muted text must stay readable on the dark window surface.
        mid = palette.color(QtGui.QPalette.ColorRole.Mid)
        window = palette.color(QtGui.QPalette.ColorRole.Window)
        assert mid.lightness() > window.lightness() + 60
    finally:
        apply_theme(app, "system")


def test_light_palette_has_dark_muted_text_and_dark_tooltip_text() -> None:
    app = _ensure_qapplication()
    apply_theme(app, "light")
    try:
        palette = app.palette()
        assert palette.color(QtGui.QPalette.ColorRole.Window).lightness() > 200
        assert palette.color(QtGui.QPalette.ColorRole.WindowText).lightness() < 50
        mid = palette.color(QtGui.QPalette.ColorRole.Mid)
        window = palette.color(QtGui.QPalette.ColorRole.Window)
        assert window.lightness() - mid.lightness() > 60
        tooltip_base = palette.color(QtGui.QPalette.ColorRole.ToolTipBase)
        tooltip_text = palette.color(QtGui.QPalette.ColorRole.ToolTipText)
        assert tooltip_base.lightness() > tooltip_text.lightness() + 100
    finally:
        apply_theme(app, "system")


def test_theme_choice_survives_style_reapplication() -> None:
    app = _ensure_qapplication()
    apply_theme(app, "darker")
    try:
        assert app.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 40
        apply_theme(app, "darker")
        assert app.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 40
    finally:
        apply_theme(app, "system")


def test_detect_system_theme_reads_gtk_theme(monkeypatch) -> None:
    monkeypatch.setenv("GTK_THEME", "Adwaita-dark")
    assert detect_system_theme() == "dark"
    monkeypatch.setenv("GTK_THEME", "Adwaita")
    assert detect_system_theme() == "light"


def test_system_theme_honours_detected_dark_theme(monkeypatch) -> None:
    app = _ensure_qapplication()
    monkeypatch.setenv("GTK_THEME", "Adwaita-dark")
    apply_theme(app, "system")
    try:
        assert app.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 100
    finally:
        monkeypatch.delenv("GTK_THEME", raising=False)
        apply_theme(app, "system")


def test_system_theme_sets_readable_muted_roles_for_any_os_palette(
    monkeypatch,
) -> None:
    app = _ensure_qapplication()
    monkeypatch.setenv("GTK_THEME", "Adwaita")
    apply_theme(app, "system")
    try:
        palette = app.palette()
        window = palette.color(QtGui.QPalette.ColorRole.Window)
        mid = palette.color(QtGui.QPalette.ColorRole.Mid)
        # Muted text must contrast with the window surface, never blend in.
        assert abs(window.lightness() - mid.lightness()) > 40
    finally:
        apply_theme(app, "system")


def test_system_mode_does_not_stick_to_a_previous_dark_palette(
    monkeypatch,
) -> None:
    app = _ensure_qapplication()
    monkeypatch.setenv("GTK_THEME", "Adwaita")
    apply_theme(app, "dark")
    apply_theme(app, "system")
    palette = app.palette()
    assert palette.color(QtGui.QPalette.ColorRole.Window).lightness() > 200
    assert palette.color(QtGui.QPalette.ColorRole.Mid).lightness() < 150
