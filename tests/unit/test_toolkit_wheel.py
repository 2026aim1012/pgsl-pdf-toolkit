"""The mouse wheel scrolls the Toolkit; it never changes a control under it.

The bug (Windows and Linux, seen in a screen recording): scrolling the
Toolkit got stuck as soon as a number box, drop-down list or slider slid
under the pointer, and the wheel changed that control instead: "Apply to"
jumped to "Current page", the rotation to 270 degrees, the insert position
from 25 to 22. The control also took the keyboard focus.

The wheel events here go through the window, like a real mouse
(QTest.wheelEvent: Qt finds the widget under the pointer itself, and the
event counts as coming from the system, which is what lets the wheel move
the keyboard focus). See pdf_toolkit/gui/widgets/wheel_guard.py.

Run with:  uv run pytest tests/unit/test_toolkit_wheel.py -v
"""

from __future__ import annotations

import pikepdf
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDial,
    QDoubleSpinBox,
    QLineEdit,
    QListWidget,
    QScrollArea,
    QSpinBox,
    QStyle,
    QStyleOptionSpinBox,
    QVBoxLayout,
    QWidget,
)

from pdf_toolkit.gui.main_window import MainWindow
from pdf_toolkit.gui.session import Session
from pdf_toolkit.gui.widgets.wheel_guard import (
    GUARD_PROPERTY,
    is_value_control,
    wheel_scrolls_panel,
)

NOTCH = 120  # one step of a normal mouse wheel (15 degrees)
PAGES = 25

# (group of tools, control): every control in the Toolkit that has a value
VALUE_CONTROLS = [
    (0, "scope_combo"),
    (0, "rotate_angle"),
    (0, "insert_where"),
    (0, "insert_at"),
    (1, "compress_quality"),
    (2, "convert_dpi"),
    (3, "number_position"),
    (3, "number_start"),
    (3, "number_start_page"),
    (3, "number_numerals"),
    (3, "watermark_scope"),
    (3, "watermark_opacity"),
    (3, "watermark_rotation"),
]
TEXT_FIELDS = [(0, "split_starts"), (3, "watermark_text")]


# ── helpers ───────────────────────────────────────────────────────────────


def dispose(*widgets) -> None:
    for widget in widgets:
        widget.hide()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def make_pdf(path, pages: int = PAGES):
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page()
    pdf.save(path)
    return path


def value_of(control):
    """What the user would see change: a number, a choice or text."""
    if isinstance(control, QComboBox):
        return control.currentIndex()
    if isinstance(control, QLineEdit):
        return control.text()
    return control.value()


def all_values(toolkit) -> dict[str, object]:
    return {
        name: value_of(getattr(toolkit, name))
        for _group, name in VALUE_CONTROLS + TEXT_FIELDS
    }


def spin(qapp, times: int = 3) -> None:
    for _ in range(times):
        qapp.processEvents()


def wheel_at(
    qapp,
    window,
    pos: QPoint,
    dy: int = 0,
    dx: int = 0,
    pixels: QPoint | None = None,
    phase=Qt.ScrollPhase.NoScrollPhase,
    modifiers=Qt.KeyboardModifier.NoModifier,
) -> None:
    """One wheel event at `pos` (window coordinates), sent the way the
    system sends it."""
    QTest.wheelEvent(
        window.windowHandle(),
        QPointF(pos),
        QPoint(dx, dy),
        pixels or QPoint(0, 0),
        modifiers,
        phase,
    )
    spin(qapp, 2)


def centre_in_window(window, widget) -> QPoint:
    return widget.mapTo(window, widget.rect().center())


def show_in_middle(qapp, toolkit, widget) -> None:
    """Scroll so that `widget` is in view and the panel can still scroll
    both ways (unless it is too short to scroll at all)."""
    bar = toolkit.tools_scroll.verticalScrollBar()
    content = toolkit.tools_scroll.widget()
    viewport = toolkit.tools_scroll.viewport()
    y = widget.mapTo(content, widget.rect().center()).y()
    if bar.maximum() >= 2:
        bar.setValue(max(1, min(bar.maximum() - 1, y - viewport.height() // 2)))
    spin(qapp)
    top = widget.mapTo(viewport, widget.rect().center()).y()
    assert 0 <= top < viewport.height(), "control is not on screen"


# ── fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
def window(qapp, tmp_path):
    """The real main window with a 25-page PDF open. The tools area is made
    short, so that every group of tools has something to scroll."""
    session = Session()
    window = MainWindow(session=session)
    window.resize(1280, 720)
    window.show()
    window.activateWindow()
    QTest.qWaitForWindowExposed(window)
    assert session.open(make_pdf(tmp_path / "doc.pdf"))
    spin(qapp, 10)
    window.toolkit_panel.tools_scroll.setMaximumHeight(110)
    spin(qapp, 5)
    yield window
    session.cleanup()
    dispose(window)


@pytest.fixture
def full_window(qapp, tmp_path):
    """The real main window at its normal size (1280 x 720), a PDF open."""
    session = Session()
    window = MainWindow(session=session)
    window.resize(1280, 720)
    window.show()
    window.activateWindow()
    QTest.qWaitForWindowExposed(window)
    assert session.open(make_pdf(tmp_path / "doc.pdf"))
    spin(qapp, 10)
    yield window
    session.cleanup()
    dispose(window)


# ── the bug: the wheel changed values and stopped scrolling ───────────────


@pytest.mark.parametrize(("group", "name"), VALUE_CONTROLS + TEXT_FIELDS)
def test_wheel_over_a_control_scrolls_the_panel_both_ways(qapp, window, group, name):
    toolkit = window.toolkit_panel
    toolkit._show_category(group)
    spin(qapp)
    control = getattr(toolkit, name)
    bar = toolkit.tools_scroll.verticalScrollBar()
    assert bar.maximum() > 0, "the panel must be able to scroll in this test"
    show_in_middle(qapp, toolkit, control)
    before = all_values(toolkit)
    focus_before = QApplication.focusWidget()
    pos = centre_in_window(window, control)

    start = bar.value()
    wheel_at(qapp, window, pos, dy=-NOTCH)  # wheel turned towards the user
    assert bar.value() > start, f"{name}: the panel did not scroll down"
    after_down = bar.value()

    wheel_at(qapp, window, pos, dy=+NOTCH)
    assert bar.value() < after_down, f"{name}: the panel did not scroll up"

    assert all_values(toolkit) == before, "the wheel changed a value"
    assert QApplication.focusWidget() is focus_before, "the wheel moved the focus"
    assert not control.hasFocus()


def test_wheel_does_not_take_the_keyboard_focus(qapp, window):
    toolkit = window.toolkit_panel
    for group, name in VALUE_CONTROLS:
        control = getattr(toolkit, name)
        toolkit._show_category(group)
        spin(qapp)
        show_in_middle(qapp, toolkit, control)
        wheel_at(qapp, window, centre_in_window(window, control), dy=-NOTCH)
        assert not control.hasFocus(), name
        assert control.focusPolicy() == Qt.FocusPolicy.StrongFocus, name


@pytest.mark.parametrize("name", ["insert_at", "insert_where", "rotate_angle"])
def test_a_focused_control_still_lets_the_panel_scroll(qapp, window, name):
    """Clicked into a box, then scrolled: the panel scrolls, the value stays
    (a typed insert position must not drift while the user scrolls on)."""
    toolkit = window.toolkit_panel
    toolkit._show_category(0)
    spin(qapp)
    control = getattr(toolkit, name)
    show_in_middle(qapp, toolkit, control)
    control.setFocus(Qt.FocusReason.MouseFocusReason)
    spin(qapp)
    assert control.hasFocus()
    bar = toolkit.tools_scroll.verticalScrollBar()
    before, start = value_of(control), bar.value()

    wheel_at(qapp, window, centre_in_window(window, control), dy=-NOTCH)

    assert bar.value() > start
    assert value_of(control) == before
    assert control.hasFocus()  # scrolling does not take the focus away either


def test_controls_at_their_limits_do_not_block_scrolling(qapp, window):
    """A number box takes the wheel even at its maximum: before the fix the
    panel stopped there although the value could not change."""
    toolkit = window.toolkit_panel
    bar = toolkit.tools_scroll.verticalScrollBar()
    cases = [
        (0, toolkit.insert_at, toolkit.insert_at.maximum(), -NOTCH),  # at max, down
        (0, toolkit.insert_at, toolkit.insert_at.minimum(), +NOTCH),  # at min, up
        (1, toolkit.compress_quality, 100, +NOTCH),
        (1, toolkit.compress_quality, 1, -NOTCH),
        (0, toolkit.scope_combo, 2, -NOTCH),  # last choice, down
        (0, toolkit.scope_combo, 0, +NOTCH),  # first choice, up
        (3, toolkit.watermark_rotation, 180, -NOTCH),
        (3, toolkit.watermark_rotation, -180, +NOTCH),
    ]
    for group, control, value, dy in cases:
        toolkit._show_category(group)
        spin(qapp)
        if isinstance(control, QComboBox):
            control.setCurrentIndex(value)
        else:
            control.setValue(value)
        show_in_middle(qapp, toolkit, control)
        start = bar.value()

        wheel_at(qapp, window, centre_in_window(window, control), dy=dy)

        assert bar.value() != start, f"panel stuck over {control!r} at {value}"
        assert value_of(control) == value


def test_a_long_scroll_never_gets_stuck(qapp, full_window):
    """The recording: the pointer stays put while the tools slide under it.
    Every notch scrolls, all the way down and back up, and nothing changes."""
    window = full_window
    toolkit = window.toolkit_panel
    toolkit._show_category(0)  # Pages: the longest group
    spin(qapp)
    bar = toolkit.tools_scroll.verticalScrollBar()
    bar.setValue(0)
    spin(qapp)
    assert bar.maximum() > 300, "Pages should need scrolling at 1280 x 720"
    viewport = toolkit.tools_scroll.viewport()
    # The column where the number boxes and drop-down lists are
    x = toolkit.insert_at.mapTo(window, toolkit.insert_at.rect().center()).x()
    y = viewport.mapTo(window, viewport.rect().center()).y()
    pos = QPoint(x, y)
    before = all_values(toolkit)

    positions = [bar.value()]
    for _ in range(60):
        wheel_at(qapp, window, pos, dy=-NOTCH)
        positions.append(bar.value())
        if bar.value() == bar.maximum():
            break
    assert bar.value() == bar.maximum(), f"stuck at {positions}"
    assert positions == sorted(positions)
    assert len(set(positions)) == len(positions), f"a notch was lost: {positions}"

    for _ in range(60):
        wheel_at(qapp, window, pos, dy=+NOTCH)
        if bar.value() == 0:
            break
    assert bar.value() == 0

    assert all_values(toolkit) == before
    focused = QApplication.focusWidget()
    assert focused is None or not toolkit.tools_scroll.isAncestorOf(focused)


# ── other kinds of wheel input ────────────────────────────────────────────


def test_fine_wheel_steps_add_up_to_a_normal_step(qapp, window):
    """High-resolution wheels and Windows touchpads send small steps (here
    1/8 of a notch). They must reach the scroll area, which adds them up."""
    toolkit = window.toolkit_panel
    toolkit._show_category(0)
    spin(qapp)
    bar = toolkit.tools_scroll.verticalScrollBar()
    control = toolkit.insert_at
    show_in_middle(qapp, toolkit, control)
    pos = centre_in_window(window, control)
    start = bar.value()
    wheel_at(qapp, window, pos, dy=-NOTCH)
    one_notch = bar.value() - start
    bar.setValue(start)
    spin(qapp)
    before = value_of(control)

    for _ in range(8):
        wheel_at(qapp, window, pos, dy=-NOTCH // 8)

    assert bar.value() - start == pytest.approx(one_notch, abs=2)
    assert value_of(control) == before


def test_a_trackpad_swipe_with_phases_scrolls_the_panel(qapp, window):
    """A macOS trackpad swipe (Wayland touchpads too) has phases: Qt sends
    the whole swipe to the widget that took its first event. A swipe that
    began over a number box used to change that box all the way through."""
    toolkit = window.toolkit_panel
    toolkit._show_category(0)
    spin(qapp)
    bar = toolkit.tools_scroll.verticalScrollBar()
    control = toolkit.insert_at
    show_in_middle(qapp, toolkit, control)
    pos = centre_in_window(window, control)
    start, before = bar.value(), value_of(control)

    wheel_at(qapp, window, pos, phase=Qt.ScrollPhase.ScrollBegin)
    for _ in range(4):
        wheel_at(
            qapp,
            window,
            pos,
            dy=-48,
            pixels=QPoint(0, -12),
            phase=Qt.ScrollPhase.ScrollUpdate,
        )
    wheel_at(qapp, window, pos, phase=Qt.ScrollPhase.ScrollEnd)

    assert bar.value() > start
    assert value_of(control) == before


def test_sideways_wheel_does_not_move_the_quality_slider(qapp, window):
    toolkit = window.toolkit_panel
    toolkit._show_category(1)
    spin(qapp)
    slider = toolkit.compress_quality
    show_in_middle(qapp, toolkit, slider)
    pos = centre_in_window(window, slider)
    for dx in (-NOTCH, NOTCH, -NOTCH, -NOTCH):
        wheel_at(qapp, window, pos, dx=dx)
    assert slider.value() == 70


def natural_wheel_event(widget) -> QWheelEvent:
    """A wheel event as macOS sends it with "natural" scrolling on."""
    local = QPointF(widget.rect().center())
    return QWheelEvent(
        local,
        QPointF(widget.mapToGlobal(local.toPoint())),
        QPoint(0, -30),
        QPoint(0, -NOTCH),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        True,  # inverted
    )


def test_natural_scrolling_events_are_left_whole_for_the_panel(qapp, window):
    """The guard only marks the event as "not mine". It does not change it
    or make a new one, so the scroll area gets the deltas and inverted()
    exactly as the system sent them. (Qt passes an event on to the parent
    only when it comes from the system, so this test hands the event to
    the controls and to the scroll area one after the other.)"""
    toolkit = window.toolkit_panel
    toolkit._show_category(0)
    spin(qapp)
    bar = toolkit.tools_scroll.verticalScrollBar()
    show_in_middle(qapp, toolkit, toolkit.insert_at)

    for name in ("insert_at", "insert_where", "scope_combo"):
        control = getattr(toolkit, name)
        before = value_of(control)
        event = natural_wheel_event(control)
        QApplication.sendEvent(control, event)
        assert not event.isAccepted(), f"{name} took the wheel event"
        assert event.inverted()
        assert event.angleDelta() == QPoint(0, -NOTCH)
        assert event.pixelDelta() == QPoint(0, -30)
        assert value_of(control) == before

    viewport = toolkit.tools_scroll.viewport()
    start = bar.value()
    QApplication.sendEvent(viewport, natural_wheel_event(viewport))
    spin(qapp)
    assert bar.value() != start  # the scroll area handles it as always


# ── the controls still work in every other way ───────────────────────────


def arrow_point(box: QAbstractSpinBox, part) -> QPoint:
    option = QStyleOptionSpinBox()
    option.initFrom(box)
    option.rect = box.rect()
    option.subControls = (
        QStyle.SubControl.SC_SpinBoxUp
        | QStyle.SubControl.SC_SpinBoxDown
        | QStyle.SubControl.SC_SpinBoxFrame
        | QStyle.SubControl.SC_SpinBoxEditField
    )
    option.buttonSymbols = box.buttonSymbols()
    option.frame = box.hasFrame()
    rect = box.style().subControlRect(
        QStyle.ComplexControl.CC_SpinBox, option, part, box
    )
    return rect.center()


@pytest.mark.parametrize("name", ["insert_at", "number_start", "watermark_opacity"])
def test_spin_box_arrows_still_change_the_value(qapp, window, name):
    toolkit = window.toolkit_panel
    box = getattr(toolkit, name)
    toolkit._show_category(0 if name == "insert_at" else 3)
    spin(qapp)
    show_in_middle(qapp, toolkit, box)
    box.setValue(box.minimum() + 3)
    start = box.value()

    QTest.mouseClick(
        box,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        arrow_point(box, QStyle.SubControl.SC_SpinBoxUp),
    )
    assert box.value() == start + 1
    QTest.mouseClick(
        box,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        arrow_point(box, QStyle.SubControl.SC_SpinBoxDown),
    )
    assert box.value() == start


def test_keyboard_editing_still_works(qapp, window):
    toolkit = window.toolkit_panel
    toolkit._show_category(0)
    spin(qapp)

    box = toolkit.insert_at
    box.setFocus(Qt.FocusReason.TabFocusReason)
    box.selectAll()
    QTest.keyClicks(box, "7")
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert box.value() == 7
    QTest.keyClick(box, Qt.Key.Key_Up)
    assert box.value() == 8
    QTest.keyClick(box, Qt.Key.Key_Down)
    assert box.value() == 7

    combo = toolkit.scope_combo
    combo.setCurrentIndex(0)
    combo.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentIndex() == 1

    toolkit._show_category(1)
    spin(qapp)
    slider = toolkit.compress_quality
    slider.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(slider, Qt.Key.Key_Right)
    assert slider.value() == 71

    # Tab still reaches the controls (they keep Qt.StrongFocus)
    for _group, name in VALUE_CONTROLS:
        assert getattr(toolkit, name).focusPolicy() & Qt.FocusPolicy.TabFocus


def test_an_open_drop_down_list_still_works(qapp, window):
    if qapp.platformName() == "wayland":
        # Wayland opens a pop-up only in answer to real input ("Failed to
        # create grabbing popup"), with or without the wheel fix.
        pytest.skip("Wayland does not open pop-ups without real input")
    toolkit = window.toolkit_panel
    toolkit._show_category(3)
    spin(qapp)
    combo = toolkit.number_position
    show_in_middle(qapp, toolkit, combo)
    bar = toolkit.tools_scroll.verticalScrollBar()
    start = bar.value()
    combo.setCurrentIndex(0)

    combo.showPopup()
    spin(qapp, 5)
    popup = combo.view().window()
    assert popup.isVisible()
    # The wheel over the open list does not pick an item or scroll the panel
    view = combo.view()
    centre = view.viewport().mapTo(popup, view.viewport().rect().center())
    QTest.wheelEvent(popup.windowHandle(), QPointF(centre), QPoint(0, -NOTCH))
    spin(qapp)
    assert combo.currentIndex() == 0
    assert bar.value() == start

    # The keyboard picks an item, as always
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Return)
    spin(qapp, 5)
    assert not popup.isVisible()
    assert combo.currentIndex() == 1


# ── nothing is left out, nothing else changes ─────────────────────────────


def test_every_value_control_in_the_tools_is_covered(qapp):
    """A control added to the Toolkit later is covered too (wheel_scrolls_panel
    runs over everything inside the scroll area)."""
    from pdf_toolkit.gui.toolkit import Toolkit

    session = Session()
    toolkit = Toolkit(session, operations={})
    content = toolkit.tools_scroll.widget()
    controls = [w for w in content.findChildren(QWidget) if is_value_control(w)]
    assert len(controls) == len(VALUE_CONTROLS)
    for control in controls:
        assert control.property(GUARD_PROPERTY) is True, control
        assert control.focusPolicy() != Qt.FocusPolicy.WheelFocus, control
    session.cleanup()
    dispose(toolkit)


def test_the_thumbnails_and_the_explorer_still_scroll(qapp, full_window, tmp_path):
    window = full_window
    thumbs = window.preview_panel.thumbs
    spin(qapp, 10)
    bar = thumbs.horizontalScrollBar()
    assert bar.maximum() > 0, "25 thumbnails should not fit in one row"
    start = bar.value()
    wheel_at(qapp, window, centre_in_window(window, thumbs.viewport()), dy=-NOTCH)
    assert bar.value() > start

    folder = tmp_path / "many"
    folder.mkdir()
    for number in range(150):
        (folder / f"file {number:03}.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    explorer = window.explorer_panel
    window.session.set_folder(folder)
    spin(qapp, 10)
    listing = explorer.list
    bar = listing.verticalScrollBar()
    assert bar.maximum() > 0
    start = bar.value()
    wheel_at(qapp, window, centre_in_window(window, listing.viewport()), dy=-NOTCH)
    assert bar.value() > start


# ── the helper on its own ─────────────────────────────────────────────────


@pytest.fixture
def plain_panel(qapp):
    """A scroll area with one control of each kind and a list that scrolls
    by itself, all inside a window of its own."""
    window = QWidget()
    outer = QVBoxLayout(window)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    content = QWidget()
    layout = QVBoxLayout(content)
    controls = {
        "double": QDoubleSpinBox(),
        "editable": QComboBox(),
        "dial": QDial(),
        "spin": QSpinBox(),
        "text": QLineEdit(),
    }
    controls["double"].setValue(5.5)
    controls["editable"].setEditable(True)
    controls["editable"].addItems(["one", "two", "three"])
    controls["spin"].setValue(50)
    controls["dial"].setValue(50)
    inner = QListWidget()
    inner.addItems([f"item {n}" for n in range(200)])
    inner.setFixedHeight(120)
    layout.addWidget(controls["double"])
    layout.addWidget(controls["editable"])
    layout.addWidget(inner)
    layout.addWidget(controls["dial"])
    layout.addWidget(controls["spin"])
    layout.addWidget(controls["text"])
    for _ in range(12):
        layout.addWidget(QLineEdit("filler"))
    scroll.setWidget(content)
    outer.addWidget(scroll)
    window.resize(300, 260)
    window.show()
    QTest.qWaitForWindowExposed(window)
    spin(qapp, 5)
    yield window, scroll, content, controls, inner
    dispose(window)


def test_helper_covers_each_kind_of_control_once(qapp, plain_panel):
    _window, _scroll, content, controls, inner = plain_panel
    first = wheel_scrolls_panel(content)
    second = wheel_scrolls_panel(content)  # safe to run again
    assert set(first) == set(second)
    assert len(content.findChildren(QObject, "wheelToPanel")) == 1  # one filter
    guarded = set(first)
    for name in ("double", "editable", "dial", "spin"):
        assert controls[name] in guarded, name
    # A list's own scroll bars are not touched: they do the scrolling
    assert inner.verticalScrollBar() not in guarded
    assert controls["text"] not in guarded  # text fields never took the wheel


def test_helper_passes_the_wheel_to_the_scroll_area(qapp, plain_panel):
    window, scroll, content, controls, _inner = plain_panel
    wheel_scrolls_panel(content)
    bar = scroll.verticalScrollBar()
    assert bar.maximum() > 0
    values = {name: value_of(c) for name, c in controls.items()}

    for name in ("double", "editable", "dial", "spin"):
        control = controls[name]
        scroll.ensureWidgetVisible(control)
        spin(qapp)
        start = bar.value()
        direction = -NOTCH if start < bar.maximum() else NOTCH
        wheel_at(qapp, window, centre_in_window(window, control), dy=direction)
        assert bar.value() != start, name

    assert {name: value_of(c) for name, c in controls.items()} == values


def test_a_list_inside_the_panel_scrolls_itself_first(qapp, plain_panel):
    """Nested scrolling stays as Qt does it: the list under the pointer
    scrolls; only at its end does the panel take over."""
    window, scroll, content, _controls, inner = plain_panel
    wheel_scrolls_panel(content)
    outer_bar, inner_bar = scroll.verticalScrollBar(), inner.verticalScrollBar()
    scroll.ensureWidgetVisible(inner)
    spin(qapp)
    pos = centre_in_window(window, inner.viewport())
    start_outer = outer_bar.value()

    wheel_at(qapp, window, pos, dy=-NOTCH)
    assert inner_bar.value() > 0
    assert outer_bar.value() == start_outer

    inner_bar.setValue(inner_bar.maximum())
    spin(qapp)
    wheel_at(qapp, window, pos, dy=-NOTCH)
    assert outer_bar.value() > start_outer or outer_bar.value() == outer_bar.maximum()
