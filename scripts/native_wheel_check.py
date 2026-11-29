"""Check the Toolkit's wheel scrolling with REAL wheel input on this computer.

    uv run python scripts/native_wheel_check.py                 # check the fix
    uv run python scripts/native_wheel_check.py --without-fix   # show the bug

The automated tests (tests/unit/test_toolkit_wheel.py) feed wheel events to
Qt directly. This script goes one level lower: it opens the real main window
on your screen and makes the operating system itself send wheel clicks over
each number box, drop-down list, slider and text field of the Toolkit. Then
it checks that the panel scrolled, that no value changed and that no
control took the keyboard focus.

How the wheel clicks are made:
- Linux, X11 (also XWayland, e.g. WSLg): the XTest extension (libXtst). The
  X pointer moves over each control; your own mouse is not needed.
- Windows: WM_MOUSEWHEEL messages posted to the window, with the screen
  position of each control. The real mouse pointer does not move.
- macOS and Linux with Qt on Wayland: no automatic way; the script says so
  and exits with code 2. Use the manual checklist in
  docs/STRESS_TEST_ROUND3.md instead.

Leave the mouse alone while it runs (about 20 seconds). The window stays on
top until it is done. It uses a throwaway settings file and a generated PDF
in a temporary folder; nothing of yours is read or changed.

Exit code: 0 = every check passed, 1 = a check failed, 2 = cannot run here.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

NOTCH = 120


# ── how to make the system send a wheel click ─────────────────────────────


class X11Wheel:
    """Real X11 input through the XTest extension."""

    name = "X11 XTest"

    def __init__(self) -> None:
        self.x11 = ctypes.CDLL("libX11.so.6")
        self.xtst = ctypes.CDLL("libXtst.so.6")
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.xtst.XTestQueryExtension.argtypes = [ctypes.c_void_p] + [
            ctypes.POINTER(ctypes.c_int)
        ] * 4
        self.xtst.XTestFakeMotionEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self.xtst.XTestFakeButtonEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self.display = self.x11.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("cannot open the X display")
        numbers = [ctypes.c_int() for _ in range(4)]
        if not self.xtst.XTestQueryExtension(
            self.display, *[ctypes.byref(n) for n in numbers]
        ):
            raise RuntimeError("the X server has no XTest extension")

    def move(self, x: int, y: int, _window) -> None:
        self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
        self.x11.XSync(self.display, 0)

    def wheel(self, x: int, y: int, notches: int, _window) -> None:
        # X11 has no wheel delta: button 4 is one step up, 5 one step down
        button = 4 if notches > 0 else 5
        for _ in range(abs(notches)):
            self.xtst.XTestFakeButtonEvent(self.display, button, 1, 0)
            self.xtst.XTestFakeButtonEvent(self.display, button, 0, 0)
        self.x11.XSync(self.display, 0)

    def close(self) -> None:
        self.x11.XCloseDisplay(self.display)


class WindowsWheel:
    """WM_MOUSEWHEEL messages posted to the window (Windows)."""

    name = "Windows WM_MOUSEWHEEL"
    WM_MOUSEWHEEL = 0x020A

    def __init__(self) -> None:
        from ctypes import wintypes

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.user32.PostMessageW.restype = wintypes.BOOL

    def move(self, x: int, y: int, window) -> None:
        pass  # the message carries the position; the pointer stays put

    def wheel(self, x: int, y: int, notches: int, window) -> None:
        hwnd = int(window.winId())
        delta = NOTCH if notches > 0 else -NOTCH
        wparam = (delta & 0xFFFF) << 16  # high word: delta; low word: no keys
        lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)  # screen position
        for _ in range(abs(notches)):
            if not self.user32.PostMessageW(hwnd, self.WM_MOUSEWHEEL, wparam, lparam):
                raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        pass


def native_wheel(platform_name: str):
    if sys.platform == "win32":
        return WindowsWheel()
    if sys.platform.startswith("linux") and platform_name == "xcb":
        return X11Wheel()
    return None


# ── the check ─────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--without-fix",
        action="store_true",
        help="undo the fix first, to see the bug (expect failures)",
    )
    args = parser.parse_args()

    if os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
        print("QT_QPA_PLATFORM=offscreen: this check needs a real screen.")
        return 2
    work = Path(tempfile.mkdtemp(prefix="pgsl-wheel-check-"))
    os.environ["PGSL_SETTINGS_FILE"] = str(work / "settings.ini")

    import pikepdf
    from PySide6.QtCore import QEvent, QObject, QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QAbstractSpinBox,
        QApplication,
        QComboBox,
        QLineEdit,
    )

    from pdf_toolkit.gui.main_window import MainWindow
    from pdf_toolkit.gui.session import Session
    from pdf_toolkit.gui.widgets.wheel_guard import is_value_control

    app = QApplication.instance() or QApplication(sys.argv)
    platform_name = app.platformName()
    try:
        injector = native_wheel(platform_name)
    except (OSError, RuntimeError) as error:
        print(f"Cannot make wheel clicks on {platform_name}: {error}")
        return 2
    if injector is None:
        print(
            f"No automatic wheel input on {sys.platform} / Qt platform "
            f"'{platform_name}'. Use the manual checklist instead."
        )
        return 2

    pdf_path = work / "check.pdf"
    pdf = pikepdf.new()
    for _ in range(25):
        pdf.add_blank_page()
    pdf.save(pdf_path)

    session = Session()
    window = MainWindow(session=session)
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    window.resize(1280, 720)
    window.move(40, 40)
    window.show()
    window.raise_()
    window.activateWindow()
    if not QTest.qWaitForWindowExposed(window, 5000):
        print("The window did not appear on the screen.")
        return 2
    session.open(pdf_path)
    toolkit = window.toolkit_panel
    scroll = toolkit.tools_scroll
    bar = scroll.verticalScrollBar()
    content = scroll.widget()

    if args.without_fix:  # put back Qt's defaults: the state before the fix
        for control in content.findChildren(QObject):
            if is_value_control(control):
                for guard in content.findChildren(QObject, "wheelToPanel"):
                    control.removeEventFilter(guard)
                if isinstance(control, (QComboBox, QAbstractSpinBox)):
                    control.setFocusPolicy(Qt.FocusPolicy.WheelFocus)  # Qt's default

    def settle(seconds: float = 0.25) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    wheel_events: list[str] = []

    class Spy(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Wheel and event.spontaneous():
                wheel_events.append(type(obj).__name__)
            return False

    spy = Spy()
    app.installEventFilter(spy)
    settle(1.0)

    controls = [
        (0, "scope_combo"),
        (0, "rotate_angle"),
        (0, "insert_where"),
        (0, "insert_at"),
        (0, "split_starts"),
        (1, "compress_quality"),
        (2, "convert_dpi"),
        (3, "number_position"),
        (3, "number_start"),
        (3, "number_start_page"),
        (3, "number_numerals"),
        (3, "watermark_text"),
        (3, "watermark_scope"),
        (3, "watermark_opacity"),
        (3, "watermark_rotation"),
    ]

    def value_of(control):
        if isinstance(control, QComboBox):
            return control.currentText()
        if isinstance(control, QLineEdit):
            return control.text()
        return control.value()

    def all_values():
        return {name: value_of(getattr(toolkit, name)) for _g, name in controls}

    def screen_point(local: QPoint) -> tuple[int, int]:
        """A point in the window, in the screen pixels the system uses."""
        ratio = window.devicePixelRatioF()
        if sys.platform == "win32":  # client area -> screen
            from ctypes import wintypes

            point = wintypes.POINT(round(local.x() * ratio), round(local.y() * ratio))
            ctypes.windll.user32.ClientToScreen(
                int(window.winId()), ctypes.byref(point)
            )
            return point.x, point.y
        where = window.mapToGlobal(local)
        return round(where.x() * ratio), round(where.y() * ratio)

    def wheel_at(x: int, y: int, notches: int) -> None:
        injector.move(x, y, window)
        settle(0.15)
        injector.wheel(x, y, notches, window)
        settle(0.35)

    results: list[tuple[str, bool, str]] = []
    print(f"Qt platform: {platform_name}   input: {injector.name}")
    print(f"Fix: {'UNDONE (showing the old behaviour)' if args.without_fix else 'on'}")

    for group, name in controls:
        toolkit._show_category(group)
        scroll.setMaximumHeight(140)  # every group has something to scroll
        settle(0.2)
        control = getattr(toolkit, name)
        y = control.mapTo(content, control.rect().center()).y()
        if bar.maximum() >= 2:
            bar.setValue(
                max(1, min(bar.maximum() - 1, y - scroll.viewport().height() // 2))
            )
        settle(0.2)
        window.setFocus()
        settle(0.1)
        before, focus_before, start = all_values(), app.focusWidget(), bar.value()
        wheel_events.clear()

        # The pointer stays where the control was, like a hand on a mouse
        x, y = screen_point(control.mapTo(window, control.rect().center()))
        wheel_at(x, y, -1)  # one notch down
        down = bar.value()
        wheel_at(x, y, +1)  # one notch up, same place
        up = bar.value()

        changed = {k: (before[k], v) for k, v in all_values().items() if v != before[k]}
        problems = []
        if not wheel_events:
            problems.append("no wheel event arrived (input not delivered)")
        if not down > start:
            problems.append(f"did not scroll down ({start}->{down})")
        if not up < down:
            problems.append(f"did not scroll up ({down}->{up})")
        if changed:
            problems.append(f"values changed {changed}")
        if app.focusWidget() is not focus_before:
            focused = app.focusWidget()
            problems.append(f"focus moved to {type(focused).__name__}")
        detail = "; ".join(problems) or f"{start}->{down}->{up}"
        if problems:
            detail += (
                f" [bar {start}->{down}->{up} of {bar.maximum()}; got: {wheel_events}]"
            )
        results.append((name, not problems, detail))

    # The recording: pointer stays still, many notches, nothing may stick
    toolkit._show_category(0)
    scroll.setMaximumHeight(16777215)
    settle(0.3)
    bar.setValue(0)
    settle(0.2)
    before = all_values()
    viewport = scroll.viewport()
    column = toolkit.insert_at
    probe = QPoint(
        column.mapTo(window, column.rect().center()).x(),
        viewport.mapTo(window, viewport.rect().center()).y(),
    )
    x, y = screen_point(probe)
    positions = [bar.value()]
    for _ in range(40):
        wheel_at(x, y, -1)
        positions.append(bar.value())
        if bar.value() >= bar.maximum():
            break
    changed = {k: (before[k], v) for k, v in all_values().items() if v != before[k]}
    ok = bar.value() >= bar.maximum() and not changed
    results.append(
        (
            "long scroll, pointer still",
            ok,
            f"positions {positions}"
            + (f"; values changed {changed}" if changed else ""),
        )
    )

    width = max(len(name) for name, _ok, _detail in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    failed = sum(not ok for _n, ok, _d in results)
    print(f"\n{len(results) - failed} passed, {failed} failed")

    injector.close()
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
    window.close()
    session.cleanup()
    shutil.rmtree(work, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
