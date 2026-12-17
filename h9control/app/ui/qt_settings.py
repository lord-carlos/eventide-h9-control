from __future__ import annotations

import logging
from typing import Any

import sounddevice as sd
from PySide6 import QtCore, QtGui, QtWidgets

from h9control.app.config import ConfigManager
from h9control.hardware.backlight import BacklightController

# Touch-friendly sizing constants
COMBOBOX_MIN_HEIGHT = 50  # Minimum height for dropdown selectors
COMBOBOX_MIN_WIDTH = 400  # Minimum width for better touch targets
CHECKBOX_MIN_HEIGHT = 44  # Minimum height for checkbox containers
RADIO_BUTTON_MIN_HEIGHT = 44  # Minimum height for radio button containers
TOUCH_SPACING = 24  # Spacing between form rows for touch accuracy
CONTROL_FONT_SIZE = 14  # Font size for interactive controls (increased from 12)

# Stylesheet for larger checkbox and radio button indicators
# Inline status-label colors shared by the status lines on this page.
STATUS_COLOR_ERROR = "#b00020"  # Red: failures (config load, device refresh)
STATUS_COLOR_INFO = "#777777"  # Gray: neutral status messages

CHECKBOX_STYLESHEET = """
    QCheckBox::indicator {
        width: 24px;
        height: 24px;
    }
"""

RADIO_BUTTON_STYLESHEET = """
    QRadioButton::indicator {
        width: 24px;
        height: 24px;
    }
"""


def _ui_font(point_size: int, *, bold: bool = False) -> QtGui.QFont:
    """Build a font from the application default family (not hard-coded Arial)."""
    font = QtGui.QFont()
    font.setPointSize(point_size)
    font.setBold(bold)
    return font


def configure_combobox_for_touch(combo: QtWidgets.QComboBox) -> None:
    """Configure a combo box for touch-friendly dropdown interaction."""
    # Larger arrow button
    combo.setStyleSheet("""
        QComboBox::drop-down {
            width: 40px;
        }
    """)

    # Set larger font for dropdown items - this works across all platforms
    view_font = _ui_font(24)
    combo.setFont(view_font)

    # Configure the popup view for larger items
    view = combo.view()
    if view:
        view.setFont(view_font)
        # Set minimum row height for touch targets
        view.setMinimumHeight(300)  # Make popup taller overall


class TouchScrollHandler(QtCore.QObject):
    """Handles touch/mouse drag scrolling for QScrollArea."""

    def __init__(self, scroll_area: QtWidgets.QScrollArea) -> None:
        super().__init__(scroll_area)
        self._scroll_area = scroll_area
        self._dragging = False
        self._last_y: float = 0.0

        # Install event filter on the viewport
        viewport = scroll_area.viewport()
        if viewport:
            viewport.installEventFilter(self)

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        """Filter touch/mouse events to implement drag scrolling."""
        try:
            if watched != self._scroll_area.viewport():
                return False
        except RuntimeError:
            # Scroll area has been deleted
            return False

        if event.type() == QtCore.QEvent.Type.MouseButtonPress:
            # PySide6 mouse events work with direct attribute access
            if event.button() == QtCore.Qt.MouseButton.LeftButton:  # type: ignore
                self._dragging = True
                self._last_y = event.globalPosition().y()  # type: ignore
                return True

        elif event.type() == QtCore.QEvent.Type.MouseMove:
            if self._dragging:
                buttons = event.buttons()  # type: ignore[attr-defined]
                if not (buttons & QtCore.Qt.MouseButton.LeftButton):
                    # Release happened outside the viewport; stop dragging
                    # instead of scrolling on subsequent hover moves.
                    self._dragging = False
                    return False
                current_y = event.globalPosition().y()  # type: ignore
                delta = self._last_y - current_y

                # Scroll by the delta
                try:
                    scrollbar = self._scroll_area.verticalScrollBar()
                    if scrollbar:
                        scrollbar.setValue(scrollbar.value() + int(delta))
                except RuntimeError:
                    # Scroll area has been deleted
                    self._dragging = False
                    return False

                self._last_y = current_y
                return True

        elif event.type() == QtCore.QEvent.Type.MouseButtonRelease:
            if event.button() == QtCore.Qt.MouseButton.LeftButton:  # type: ignore
                self._dragging = False
                return True

        return False


class SettingsWidget(QtWidgets.QWidget):
    back_requested = QtCore.Signal()
    settings_changed = QtCore.Signal()  # Emitted when settings change that affect UI
    audio_devices_refresh_requested = QtCore.Signal()
    audio_settings_changed = (
        QtCore.Signal()
    )  # Emitted when audio device/channel settings change

    def __init__(self, config: ConfigManager) -> None:
        super().__init__()
        self.config = config
        self._channel_left_combo: QtWidgets.QComboBox | None = None
        self._channel_right_combo: QtWidgets.QComboBox | None = None
        self._brightness_slider: QtWidgets.QSlider | None = None
        self._backlight = BacklightController()
        self._scroll_area: QtWidgets.QScrollArea | None = None

        self._init_ui()
        self._load_settings()
        self._refresh_config_status()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        # Re-check on show in case the config was reloaded since construction.
        self._refresh_config_status()

    def _init_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # Title
        title = QtWidgets.QLabel("Settings")
        font = QtGui.QFont()
        font.setPointSize(24)
        font.setBold(True)
        title.setFont(font)
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        # Scroll area for form content
        self._scroll_area = QtWidgets.QScrollArea()
        scroll_area = self._scroll_area
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll_area.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        # Enable touch events and gestures for grab-and-scroll behavior
        scroll_area.setAttribute(QtCore.Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        scroll_area.viewport().setAttribute(
            QtCore.Qt.WidgetAttribute.WA_AcceptTouchEvents, True
        )
        scroll_area.grabGesture(QtCore.Qt.GestureType.PanGesture)

        # Install drag-to-scroll handler for mouse drags, and native touch
        # scrolling via QScroller (which handles real touch events).
        self._scroll_handler = TouchScrollHandler(scroll_area)
        QtWidgets.QScroller.grabGesture(
            scroll_area.viewport(),
            QtWidgets.QScroller.ScrollerGestureType.TouchGesture,
        )
        scroll_area.setStyleSheet("""
            QScrollArea {
                border: none;
            }
            QScrollBar:vertical {
                width: 24px;
                background: transparent;
            }
            QScrollBar::handle:vertical {
                background: #888888;
                border-radius: 12px;
                min-height: 40px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        # Form widget and layout inside scroll area
        form_widget = QtWidgets.QWidget()
        form_layout = QtWidgets.QFormLayout(form_widget)
        form_layout.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        form_layout.setFormAlignment(
            QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop
        )
        form_layout.setSpacing(TOUCH_SPACING)

        # TODO: Add knob_order to settings UI (configurable list of which knobs to display and in what order)

        # Config load status: hidden unless config.json failed to load
        self._config_status = QtWidgets.QLabel()
        self._config_status.setWordWrap(True)
        self._config_status.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._config_status.hide()

        # Audio Device
        self._device_combo = QtWidgets.QComboBox()
        self._device_combo.setMinimumWidth(COMBOBOX_MIN_WIDTH)
        self._device_combo.setMinimumHeight(COMBOBOX_MIN_HEIGHT)
        configure_combobox_for_touch(self._device_combo)
        self._device_refresh_status = QtWidgets.QLabel()
        self._device_refresh_status.setWordWrap(True)
        self._device_refresh_status.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._device_refresh_status.setStyleSheet("color: #777777;")
        try:
            self._populate_devices()
        except Exception as exc:
            logging.exception("Error listing audio devices")
            self.show_device_refresh_error(str(exc))
        self._device_combo.currentIndexChanged.connect(self._on_device_changed)

        self._btn_refresh_devices = QtWidgets.QPushButton("Refresh")
        self._btn_refresh_devices.setMinimumHeight(COMBOBOX_MIN_HEIGHT)
        self._btn_refresh_devices.setMinimumWidth(120)
        self._btn_refresh_devices.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._btn_refresh_devices.clicked.connect(
            self.audio_devices_refresh_requested.emit
        )

        device_row = QtWidgets.QHBoxLayout()
        device_row.addWidget(self._device_combo, stretch=1)
        device_row.addWidget(self._btn_refresh_devices)

        lbl_device = QtWidgets.QLabel("Audio Input Device:")
        lbl_device.setFont(_ui_font(14))
        form_layout.addRow("", self._config_status)
        form_layout.addRow(lbl_device, device_row)
        form_layout.addRow("", self._device_refresh_status)

        # Channel Selection - Left Channel
        self._channel_left_combo = QtWidgets.QComboBox()
        self._channel_left_combo.setMinimumWidth(COMBOBOX_MIN_WIDTH)
        self._channel_left_combo.setMinimumHeight(COMBOBOX_MIN_HEIGHT)
        configure_combobox_for_touch(self._channel_left_combo)
        self._channel_left_combo.currentIndexChanged.connect(self._on_channel_changed)

        lbl_channel_left = QtWidgets.QLabel("Left Channel:")
        lbl_channel_left.setFont(_ui_font(14))
        form_layout.addRow(lbl_channel_left, self._channel_left_combo)

        # Channel Selection - Right Channel
        self._channel_right_combo = QtWidgets.QComboBox()
        self._channel_right_combo.setMinimumWidth(COMBOBOX_MIN_WIDTH)
        self._channel_right_combo.setMinimumHeight(COMBOBOX_MIN_HEIGHT)
        configure_combobox_for_touch(self._channel_right_combo)
        self._channel_right_combo.currentIndexChanged.connect(self._on_channel_changed)

        lbl_channel_right = QtWidgets.QLabel("Right Channel:")
        lbl_channel_right.setFont(_ui_font(14))
        form_layout.addRow(lbl_channel_right, self._channel_right_combo)

        # Auto BPM Send
        self._bpm_mode_group = QtWidgets.QButtonGroup(self)
        self._bpm_mode_manual = QtWidgets.QRadioButton("Manual (Current)")
        self._bpm_mode_continuous = QtWidgets.QRadioButton("Continuous")

        self._bpm_mode_manual.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._bpm_mode_continuous.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._bpm_mode_manual.setMinimumHeight(RADIO_BUTTON_MIN_HEIGHT)
        self._bpm_mode_continuous.setMinimumHeight(RADIO_BUTTON_MIN_HEIGHT)
        self._bpm_mode_manual.setStyleSheet(RADIO_BUTTON_STYLESHEET)
        self._bpm_mode_continuous.setStyleSheet(RADIO_BUTTON_STYLESHEET)

        self._bpm_mode_group.addButton(self._bpm_mode_manual)
        self._bpm_mode_group.addButton(self._bpm_mode_continuous)

        self._bpm_mode_group.buttonClicked.connect(self._on_bpm_mode_changed)

        bpm_layout = QtWidgets.QHBoxLayout()
        bpm_layout.addWidget(self._bpm_mode_manual)
        bpm_layout.addWidget(self._bpm_mode_continuous)
        bpm_layout.addStretch()

        lbl_bpm = QtWidgets.QLabel("Auto BPM Send:")
        lbl_bpm.setFont(_ui_font(14))
        form_layout.addRow(lbl_bpm, bpm_layout)

        # BPM Detection Range (min/max)
        self._bpm_min_spin = QtWidgets.QSpinBox()
        # Keep a valid gap possible at the edges: min can reach 230, max 240.
        self._bpm_min_spin.setRange(40, 230)
        self._bpm_min_spin.setSingleStep(5)
        self._bpm_min_spin.setMinimumHeight(RADIO_BUTTON_MIN_HEIGHT)
        self._bpm_min_spin.setMinimumWidth(120)
        self._bpm_min_spin.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._bpm_min_spin.valueChanged.connect(self._on_bpm_range_changed)

        self._bpm_max_spin = QtWidgets.QSpinBox()
        self._bpm_max_spin.setRange(50, 240)
        self._bpm_max_spin.setSingleStep(5)
        self._bpm_max_spin.setMinimumHeight(RADIO_BUTTON_MIN_HEIGHT)
        self._bpm_max_spin.setMinimumWidth(120)
        self._bpm_max_spin.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._bpm_max_spin.valueChanged.connect(self._on_bpm_range_changed)

        bpm_range_layout = QtWidgets.QHBoxLayout()
        bpm_range_layout.addWidget(self._bpm_min_spin)
        lbl_bpm_dash = QtWidgets.QLabel("-")
        lbl_bpm_dash.setFont(_ui_font(14))
        bpm_range_layout.addWidget(lbl_bpm_dash)
        bpm_range_layout.addWidget(self._bpm_max_spin)
        bpm_range_layout.addStretch()

        lbl_bpm_range = QtWidgets.QLabel("BPM Range:")
        lbl_bpm_range.setFont(_ui_font(14))
        form_layout.addRow(lbl_bpm_range, bpm_range_layout)

        # Lock Delay Checkbox
        self._lock_delay_checkbox = QtWidgets.QCheckBox("Lock Delay A/B Together")
        self._lock_delay_checkbox.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._lock_delay_checkbox.setMinimumHeight(CHECKBOX_MIN_HEIGHT)
        self._lock_delay_checkbox.setStyleSheet(CHECKBOX_STYLESHEET)
        self._lock_delay_checkbox.stateChanged.connect(self._on_lock_delay_changed)

        lbl_lock_delay = QtWidgets.QLabel("Delay Lock:")
        lbl_lock_delay.setFont(_ui_font(14))
        form_layout.addRow(lbl_lock_delay, self._lock_delay_checkbox)

        # Lock Feedback Checkbox
        self._lock_feedback_checkbox = QtWidgets.QCheckBox("Lock Feedback A/B Together")
        self._lock_feedback_checkbox.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._lock_feedback_checkbox.setMinimumHeight(CHECKBOX_MIN_HEIGHT)
        self._lock_feedback_checkbox.setStyleSheet(CHECKBOX_STYLESHEET)
        self._lock_feedback_checkbox.stateChanged.connect(
            self._on_lock_feedback_changed
        )

        lbl_lock_feedback = QtWidgets.QLabel("Feedback Lock:")
        lbl_lock_feedback.setFont(_ui_font(14))
        form_layout.addRow(lbl_lock_feedback, self._lock_feedback_checkbox)

        # Lock Pitch Checkbox
        self._lock_pitch_checkbox = QtWidgets.QCheckBox("Lock Pitch A/B Together")
        self._lock_pitch_checkbox.setFont(_ui_font(CONTROL_FONT_SIZE))
        self._lock_pitch_checkbox.setMinimumHeight(CHECKBOX_MIN_HEIGHT)
        self._lock_pitch_checkbox.setStyleSheet(CHECKBOX_STYLESHEET)
        self._lock_pitch_checkbox.stateChanged.connect(self._on_lock_pitch_changed)

        lbl_lock_pitch = QtWidgets.QLabel("Pitch Lock:")
        lbl_lock_pitch.setFont(_ui_font(14))
        form_layout.addRow(lbl_lock_pitch, self._lock_pitch_checkbox)

        # Theme Selection
        self._theme_combo = QtWidgets.QComboBox()
        self._theme_combo.setMinimumWidth(COMBOBOX_MIN_WIDTH)
        self._theme_combo.setMinimumHeight(COMBOBOX_MIN_HEIGHT)
        configure_combobox_for_touch(self._theme_combo)
        self._theme_combo.addItem("System", userData="system")
        self._theme_combo.addItem("Light", userData="light")
        self._theme_combo.addItem("Dark", userData="dark")
        self._theme_combo.addItem("Darker", userData="darker")
        self._theme_combo.addItem("Crazy", userData="crazy")
        self._theme_combo.currentIndexChanged.connect(self._on_theme_changed)

        lbl_theme = QtWidgets.QLabel("Theme:")
        lbl_theme.setFont(_ui_font(14))
        form_layout.addRow(lbl_theme, self._theme_combo)

        # Display Brightness Slider
        self._brightness_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self._brightness_slider.setRange(10, 100)
        self._brightness_slider.setMinimumWidth(500)
        self._brightness_slider.setMinimumHeight(60)
        self._brightness_slider.setStyleSheet("""
            QSlider::groove:horizontal {
                border: 1px solid #999999;
                height: 20px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, 
                    stop:0 #333333, stop:1 #888888);
                border-radius: 10px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 2px solid #666666;
                width: 40px;
                height: 50px;
                margin: -15px 0;
                border-radius: 8px;
            }
            QSlider::sub-page:horizontal {
                background: #0078d4;
                border-radius: 10px;
            }
        """)
        # Debounce brightness writes: coalesce slider ticks into one sysfs
        # write per drag instead of one per pixel of movement.
        self._brightness_timer = QtCore.QTimer(self)
        self._brightness_timer.setSingleShot(True)
        self._brightness_timer.setInterval(250)
        self._brightness_timer.timeout.connect(self._apply_pending_brightness)
        self._pending_brightness: int | None = None
        self._brightness_slider.valueChanged.connect(self._on_brightness_changed)

        lbl_brightness = QtWidgets.QLabel("Brightness:")
        lbl_brightness.setFont(_ui_font(14))
        form_layout.addRow(lbl_brightness, self._brightness_slider)

        # Add the form widget to scroll area
        scroll_area.setWidget(form_widget)
        layout.addWidget(scroll_area, stretch=1)

        # Back Button
        self._btn_back = QtWidgets.QPushButton("Back")
        self._btn_back.setMinimumHeight(50)
        self._btn_back.setFont(_ui_font(16))
        self._btn_back.clicked.connect(self.back_requested.emit)
        layout.addWidget(self._btn_back)

    def _populate_devices(self) -> int:
        """Populate input devices and return the number discovered."""
        devices = sd.query_devices()
        input_devices = [
            (device_id, device)
            for device_id, device in enumerate(devices)
            if int(device.get("max_input_channels", 0)) > 0
        ]

        self._device_combo.clear()
        for device_id, device in input_devices:
            name = device.get("name", f"Device {device_id}")
            self._device_combo.addItem(name, userData=device_id)
            self._device_combo.setItemData(
                self._device_combo.count() - 1,
                device.get("hostapi"),
                QtCore.Qt.ItemDataRole.UserRole + 1,
            )

        return len(input_devices)

    def _device_identity(self, index: int) -> tuple[str, int | None] | None:
        if index < 0 or index >= self._device_combo.count():
            return None

        host_api = self._device_combo.itemData(
            index, QtCore.Qt.ItemDataRole.UserRole + 1
        )
        return (
            self._device_combo.itemText(index),
            int(host_api) if host_api is not None else None,
        )

    def _find_device_by_identity(
        self, identity: tuple[str, int | None] | None
    ) -> int:
        if identity is None:
            return -1

        for index in range(self._device_combo.count()):
            if self._device_identity(index) == identity:
                return index
        return -1

    def _restore_channel_selection(self, channels: list[int]) -> None:
        """Restore channels when supported, falling back to available channels."""
        if self._channel_left_combo is None or self._channel_right_combo is None:
            return
        if self._channel_left_combo.count() == 0 or self._channel_right_combo.count() == 0:
            return

        left_index = (
            self._channel_left_combo.findData(channels[0]) if channels else -1
        )
        right_index = (
            self._channel_right_combo.findData(channels[1]) if len(channels) > 1 else -1
        )
        if left_index < 0:
            left_index = 0
        if right_index < 0:
            right_index = min(1, self._channel_right_combo.count() - 1)

        left_was_blocked = self._channel_left_combo.blockSignals(True)
        right_was_blocked = self._channel_right_combo.blockSignals(True)
        try:
            self._channel_left_combo.setCurrentIndex(left_index)
            self._channel_right_combo.setCurrentIndex(right_index)
        finally:
            self._channel_left_combo.blockSignals(left_was_blocked)
            self._channel_right_combo.blockSignals(right_was_blocked)

        selected_channels = [
            int(self._channel_left_combo.currentData()),
            int(self._channel_right_combo.currentData()),
        ]
        if selected_channels != self.config.audio_selected_channels:
            self.config.audio_selected_channels = selected_channels

    def _populate_channels(self, device_id: int | None) -> None:
        """Populate channel combo boxes based on selected device's capabilities."""
        if self._channel_left_combo is None or self._channel_right_combo is None:
            return

        # Block signals to prevent triggering _on_channel_changed during
        # population, preserving any outer block state.
        left_was_blocked = self._channel_left_combo.blockSignals(True)
        right_was_blocked = self._channel_right_combo.blockSignals(True)

        try:
            self._channel_left_combo.clear()
            self._channel_right_combo.clear()

            if device_id is None:
                return

            try:
                info = sd.query_devices(device_id)
                max_channels = int(info.get("max_input_channels", 2))

                for i in range(max_channels):
                    self._channel_left_combo.addItem(f"Channel {i}", userData=i)
                    self._channel_right_combo.addItem(f"Channel {i}", userData=i)

            except Exception as e:
                logging.error(f"Error getting device info: {e}")
        finally:
            self._channel_left_combo.blockSignals(left_was_blocked)
            self._channel_right_combo.blockSignals(right_was_blocked)

    def _restore_audio_selection(self) -> None:
        """Restore the saved device/channel selection into the combo boxes."""
        device_was_blocked = self._device_combo.blockSignals(True)
        current_device_id = self.config.audio_input_device_id
        try:
            if current_device_id is not None:
                index = self._device_combo.findData(current_device_id)
                if index >= 0:
                    self._device_combo.setCurrentIndex(index)
                elif self._device_combo.count() > 0:
                    fallback_device_id = self._device_combo.itemData(0)
                    logging.warning(
                        f"Saved device {current_device_id} not found, "
                        f"falling back to device {fallback_device_id}"
                    )
                    self._device_combo.setCurrentIndex(0)
                    if fallback_device_id is not None:
                        self.config.audio_input_device_id = int(fallback_device_id)
                        self.config.audio_selected_channels = [0, 1]
                else:
                    self._device_combo.setCurrentIndex(-1)

            selected_device_id = self._device_combo.currentData()
            if selected_device_id is not None:
                self._populate_channels(int(selected_device_id))
                self._restore_channel_selection(self.config.audio_selected_channels)
        finally:
            self._device_combo.blockSignals(device_was_blocked)

    def refresh_devices(self) -> int:
        """Re-query devices while preserving the current physical selection."""
        previous_index = self._device_combo.currentIndex()
        previous_device_id = self._device_combo.currentData()
        previous_identity = self._device_identity(previous_index)
        previous_channels = list(self.config.audio_selected_channels)

        device_was_blocked = self._device_combo.blockSignals(True)
        left_was_blocked = (
            self._channel_left_combo.blockSignals(True)
            if self._channel_left_combo
            else False
        )
        right_was_blocked = (
            self._channel_right_combo.blockSignals(True)
            if self._channel_right_combo
            else False
        )
        try:
            device_count = self._populate_devices()

            new_index = self._find_device_by_identity(previous_identity)
            if (
                new_index < 0
                and previous_identity is None
                and previous_device_id is not None
            ):
                new_index = self._device_combo.findData(previous_device_id)
            if new_index < 0 and previous_index >= 0 and device_count > 0:
                new_index = 0
            elif previous_index < 0:
                # Keep an unselected list unselected so newly found devices are
                # available for an explicit user choice.
                new_index = -1
            self._device_combo.setCurrentIndex(new_index)

            selected_device_id = self._device_combo.currentData()
            selected_identity = self._device_identity(
                self._device_combo.currentIndex()
            )
            if selected_device_id is None:
                if self.config.audio_input_device_id is not None:
                    self.config.audio_input_device_id = None
            elif (
                self.config.audio_input_device_id is not None
                and int(selected_device_id) != self.config.audio_input_device_id
            ):
                # Device indices can shift after a hot-plug. Persist the new
                # index for the same device identified above.
                self.config.audio_input_device_id = int(selected_device_id)
            elif (
                previous_identity is not None
                and selected_identity != previous_identity
                and self.config.audio_input_device_id is None
            ):
                self.config.audio_input_device_id = int(selected_device_id)

            self._populate_channels(
                int(selected_device_id) if selected_device_id is not None else None
            )
            self._restore_channel_selection(previous_channels)
        finally:
            self._device_combo.blockSignals(device_was_blocked)
            if self._channel_left_combo:
                self._channel_left_combo.blockSignals(left_was_blocked)
            if self._channel_right_combo:
                self._channel_right_combo.blockSignals(right_was_blocked)

        if device_count == 0:
            self._set_device_refresh_status("No audio input devices found.")
        else:
            noun = "device" if device_count == 1 else "devices"
            self._set_device_refresh_status(
                f"Audio devices refreshed: {device_count} input {noun}."
            )
        logging.info("Refreshed audio input device list: %d device(s)", device_count)
        return device_count

    def _apply_status(
        self, label: QtWidgets.QLabel, text: str, color: str
    ) -> None:
        """Set a status label's text and color (single styling source)."""
        label.setText(text)
        label.setStyleSheet(f"color: {color};")

    def show_device_refresh_error(self, message: str) -> None:
        self._apply_status(
            self._device_refresh_status,
            f"Audio device refresh failed: {message}",
            STATUS_COLOR_ERROR,
        )

    def _set_device_refresh_status(self, message: str) -> None:
        self._apply_status(
            self._device_refresh_status, message, STATUS_COLOR_INFO
        )

    def _refresh_config_status(self) -> None:
        """Surface config.json save/load failures; silence when all is well."""
        if self.config.save_error:
            self._apply_status(
                self._config_status,
                (
                    f"Settings could not be saved ({self.config.save_error}). "
                    "Changes are kept in memory and will be retried; check "
                    "disk space/permissions."
                ),
                STATUS_COLOR_ERROR,
            )
            self._config_status.show()
            return
        error = self.config.load_error
        if not error:
            self._config_status.hide()
            return
        backup = self.config.config_path.with_suffix(".json.bak").name
        self._apply_status(
            self._config_status,
            (
                f"config.json could not be loaded ({error}). Using defaults. "
                f"Your original file was saved as {backup} — fix or remove "
                "the file, then reload the app."
            ),
            STATUS_COLOR_ERROR,
        )
        self._config_status.show()

    def _load_settings(self) -> None:
        self._restore_audio_selection()

        # BPM Mode
        mode = self.config.auto_bpm_mode
        if mode == "continuous":
            self._bpm_mode_continuous.setChecked(True)
        else:
            self._bpm_mode_manual.setChecked(True)

        # BPM Range (block signals to avoid saving/restarting during load)
        self._bpm_min_spin.blockSignals(True)
        self._bpm_max_spin.blockSignals(True)
        self._bpm_min_spin.setValue(int(self.config.audio_min_bpm))
        self._bpm_max_spin.setValue(int(self.config.audio_max_bpm))
        self._bpm_min_spin.blockSignals(False)
        self._bpm_max_spin.blockSignals(False)

        # Lock settings and theme: block signals while restoring so loading
        # an existing config does not schedule a redundant startup save.
        for checkbox, value in (
            (self._lock_delay_checkbox, self.config.lock_delay),
            (self._lock_feedback_checkbox, self.config.lock_feedback),
            (self._lock_pitch_checkbox, self.config.lock_pitch),
        ):
            was_blocked = checkbox.blockSignals(True)
            try:
                checkbox.setChecked(value)
            finally:
                checkbox.blockSignals(was_blocked)

        theme_mode = self.config.theme_mode
        theme_idx = self._theme_combo.findData(theme_mode)
        if theme_idx >= 0:
            was_blocked = self._theme_combo.blockSignals(True)
            try:
                self._theme_combo.setCurrentIndex(theme_idx)
            finally:
                self._theme_combo.blockSignals(was_blocked)

        # Brightness - read from hardware and gray out if not available
        if self._brightness_slider:
            if self._backlight.is_available():
                current = self._backlight.get_brightness_percent()
                if current is not None:
                    # Block signals so restoring the hardware value does not
                    # schedule a redundant debounced write.
                    slider_was_blocked = self._brightness_slider.blockSignals(True)
                    self._brightness_slider.setValue(current)
                    self._brightness_slider.blockSignals(slider_was_blocked)
                self._brightness_slider.setEnabled(True)
            else:
                self._brightness_slider.setEnabled(False)
                # Find the label for brightness and gray it out
                # The label is at index -2 in the form layout (row before last)
                # We can't easily get it, so we just disable the slider

    def _on_device_changed(self, index: int) -> None:
        device_id = self._device_combo.itemData(index)
        if device_id is None:
            return
        self.config.audio_input_device_id = int(device_id)
        logging.info(f"Selected audio device: {device_id}")

        # Populate channels for the new device (signals already blocked inside)
        self._populate_channels(int(device_id))

        left = self._channel_left_combo
        right = self._channel_right_combo
        if left is None or right is None:
            self.audio_settings_changed.emit()
            return

        # Block signals while setting default channels to prevent duplicate saves
        left_was_blocked = left.blockSignals(True)
        right_was_blocked = right.blockSignals(True)
        try:
            # Reset to the first channels the device actually exposes: mono
            # devices must save [0, 0], not an invalid [0, 1].
            if left.count() > 0:
                left.setCurrentIndex(0)
            if right.count() > 0:
                right.setCurrentIndex(1 if right.count() > 1 else 0)
            left_data = left.currentData()
            right_data = right.currentData()
            if left_data is not None and right_data is not None:
                self.config.audio_selected_channels = [
                    int(left_data),
                    int(right_data),
                ]
        finally:
            left.blockSignals(left_was_blocked)
            right.blockSignals(right_was_blocked)

        # Signal that audio settings changed, requiring beat detector restart
        self.audio_settings_changed.emit()

    def _on_bpm_mode_changed(self, button: QtWidgets.QAbstractButton) -> None:
        if button == self._bpm_mode_continuous:
            self.config.auto_bpm_mode = "continuous"
        else:
            self.config.auto_bpm_mode = "manual"
        logging.info(f"BPM mode changed to: {self.config.auto_bpm_mode}")

    @staticmethod
    def _set_spin_value_silently(spin: QtWidgets.QSpinBox, value: int) -> None:
        was_blocked = spin.blockSignals(True)
        try:
            spin.setValue(value)
        finally:
            spin.blockSignals(was_blocked)

    def _on_bpm_range_changed(self) -> None:
        """Save BPM detection range, keeping min < max at both boundaries."""
        min_bpm = self._bpm_min_spin.value()
        max_bpm = self._bpm_max_spin.value()

        if min_bpm >= max_bpm:
            # Push the counterpart out (without re-triggering this handler).
            # The ranges guarantee room on the other side: min <= 230 and
            # max >= 50, so min + 10 <= 240 and max - 10 >= 40 always hold.
            sender = self.sender()
            if sender is self._bpm_max_spin:
                min_bpm = max(max_bpm - 10, self._bpm_min_spin.minimum())
                self._set_spin_value_silently(self._bpm_min_spin, min_bpm)
            else:
                max_bpm = min(min_bpm + 10, self._bpm_max_spin.maximum())
                self._set_spin_value_silently(self._bpm_max_spin, max_bpm)

        self.config.audio_min_bpm = float(min_bpm)
        self.config.audio_max_bpm = float(max_bpm)
        logging.info(f"BPM range changed to: {min_bpm} - {max_bpm}")
        self.audio_settings_changed.emit()

    def _on_channel_changed(self) -> None:
        """Save selected channels when either channel combo changes."""
        if self._channel_left_combo is None or self._channel_right_combo is None:
            return

        left_channel = self._channel_left_combo.currentData()
        right_channel = self._channel_right_combo.currentData()

        if left_channel is None or right_channel is None:
            return

        # Validate against device capabilities
        device_id = self.config.audio_input_device_id
        reset_channels = False
        if device_id is not None:
            try:
                info = sd.query_devices(device_id)
                max_channels = int(info.get("max_input_channels", 2))
                if left_channel >= max_channels or right_channel >= max_channels:
                    logging.warning(
                        f"Selected channels [{left_channel}, {right_channel}] exceed device max {max_channels}, resetting to [0, 1]"
                    )
                    reset_channels = True
            except Exception as e:
                logging.error(f"Error validating channels: {e}")
                reset_channels = True

        if reset_channels:
            left_channel = 0
            right_channel = 1 if self._channel_right_combo.count() > 1 else 0
            left_was_blocked = self._channel_left_combo.blockSignals(True)
            right_was_blocked = self._channel_right_combo.blockSignals(True)
            try:
                self._channel_left_combo.setCurrentIndex(0)
                self._channel_right_combo.setCurrentIndex(
                    1 if self._channel_right_combo.count() > 1 else 0
                )
            finally:
                self._channel_left_combo.blockSignals(left_was_blocked)
                self._channel_right_combo.blockSignals(right_was_blocked)

        self.config.audio_selected_channels = [left_channel, right_channel]
        logging.info(f"Selected channels: {[left_channel, right_channel]}")
        self.audio_settings_changed.emit()

    def _on_lock_delay_changed(self, state: int) -> None:
        self.config.lock_delay = state == QtCore.Qt.CheckState.Checked.value
        logging.info(f"Lock delay changed to: {self.config.lock_delay}")
        self.settings_changed.emit()

    def _on_lock_feedback_changed(self, state: int) -> None:
        self.config.lock_feedback = state == QtCore.Qt.CheckState.Checked.value
        logging.info(f"Lock feedback changed to: {self.config.lock_feedback}")
        self.settings_changed.emit()

    def _on_lock_pitch_changed(self, state: int) -> None:
        self.config.lock_pitch = state == QtCore.Qt.CheckState.Checked.value
        logging.info(f"Lock pitch changed to: {self.config.lock_pitch}")
        self.settings_changed.emit()

    def _on_theme_changed(self, index: int) -> None:
        theme_mode = self._theme_combo.itemData(index)
        if theme_mode is not None:
            self.config.theme_mode = theme_mode
            logging.info(f"Theme changed to: {theme_mode}")
            self.settings_changed.emit()

    def _on_brightness_changed(self, value: int) -> None:
        """Store the pending brightness; it is written after a short pause."""
        self._pending_brightness = value
        self._brightness_timer.start()

    def _apply_pending_brightness(self) -> None:
        """Write the final brightness choice once (single debounced write)."""
        if self._pending_brightness is None:
            return
        value, self._pending_brightness = self._pending_brightness, None
        if self._backlight.is_available():
            success = self._backlight.set_brightness_percent(value)
            if not success:
                # Disable slider if write failed (permission denied)
                self._brightness_slider.setEnabled(False)

    def __del__(self) -> None:
        # sounddevice cleans up automatically, no explicit cleanup needed
        pass
