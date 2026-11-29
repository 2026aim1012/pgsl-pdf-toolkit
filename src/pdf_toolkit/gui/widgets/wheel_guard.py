"""
wheel_guard.py
--------------
In a panel that scrolls, the mouse wheel scrolls the panel. It never
changes the number boxes, drop-down lists or sliders inside it.

The problem (seen on Windows and Linux): Qt gives each wheel step to the
widget under the pointer. QSpinBox, QComboBox and QSlider use the step to
change their value; a number box takes it even when it is already at its
minimum or maximum. So the panel scrolls a little, a control slides under
the pointer, and from then on the wheel changes that control instead:
"Apply to" jumped to "Current page", the rotation to 270 degrees, the
insert position from 25 to 22. Number boxes and drop-down lists also took
the keyboard focus (their focus policy is Qt.WheelFocus).

Why macOS hardly showed it: the Mac style turns wheel scrolling off for
drop-down lists (QStyle.SH_ComboBox_AllowWheelScrolling), and a trackpad
swipe on a Mac comes with scroll phases, so Qt sends the whole swipe to the
widget where it began. Windows and Linux send no phases for a mouse wheel,
so every step goes to whatever is under the pointer at that moment.

wheel_scrolls_panel(content) makes every value control inside `content`
behave the same way on every system:

- It ignores wheel events. Qt then hands each event, unchanged, to the
  control's parent and in the end to the scroll area, which scrolls. Fine
  steps from high-resolution wheels, trackpad pixel deltas, scroll phases
  and natural scrolling all reach the scroll area as they were sent.
- The wheel no longer gives it keyboard focus (Qt.StrongFocus instead of
  Qt.WheelFocus). Tab and a click still do.

Values still change by clicking (spin-box arrows, the list), by typing and
with the keyboard. An open drop-down list is a pop-up window of its own,
so the wheel still moves through its items.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractSlider,
    QAbstractSpinBox,
    QComboBox,
    QScrollBar,
    QWidget,
)

# Widgets that change a value when the wheel turns over them
VALUE_CONTROLS = (QAbstractSpinBox, QComboBox, QAbstractSlider)

# Set on every control that wheel_scrolls_panel() has handled
GUARD_PROPERTY = "wheelScrollsPanel"


class _WheelToPanel(QObject):
    """Event filter: a wheel event over the watched control is not for it."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            # ignore(): Qt passes the event on to the parent widget.
            # True: the control's own wheelEvent() never sees it.
            event.ignore()
            return True
        return False


def is_value_control(widget: QObject) -> bool:
    """True for a number box, drop-down list or slider. A scroll bar is
    a slider too, but it is the thing that should scroll."""
    return isinstance(widget, VALUE_CONTROLS) and not isinstance(widget, QScrollBar)


def wheel_scrolls_panel(content: QWidget) -> list[QWidget]:
    """Let the wheel scroll the panel over every value control inside
    `content` (the widget inside a QScrollArea). Safe to call again after
    adding controls. Returns the controls it covers."""
    guard = content.findChild(
        _WheelToPanel, "wheelToPanel", Qt.FindChildOption.FindDirectChildrenOnly
    )
    if guard is None:
        guard = _WheelToPanel(content)
        guard.setObjectName("wheelToPanel")

    controls = [w for w in content.findChildren(QWidget) if is_value_control(w)]
    for control in controls:
        control.installEventFilter(guard)  # Qt installs a filter only once
        if control.focusPolicy() == Qt.FocusPolicy.WheelFocus:
            control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        control.setProperty(GUARD_PROPERTY, True)
    return controls
