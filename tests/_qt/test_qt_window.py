from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from napari_plot._qt.qt_main_window import _QtMainWindow
from napari_plot._qt.qt_toolbar import create_tools_menu
from napari_plot.components.dragtool import DragMode
from napari_plot.viewer import Viewer

if TYPE_CHECKING:
    from pytestqt.qtbot import QtBot


def test_current_viewer(make_napari_plot_viewer, qapp):
    """Test that we can retrieve the "current" viewer window easily.

    ... where "current" means it was the last viewer the user interacted with.
    """
    assert _QtMainWindow.current() is None
    # when we create a new viewer it becomes accessible at Viewer.current()
    v1 = make_napari_plot_viewer(title="v1")
    assert _QtMainWindow._instances == [v1.window._qt_window]
    assert _QtMainWindow.current() == v1.window._qt_window

    v2 = make_napari_plot_viewer(title="v2")
    assert _QtMainWindow._instances == [
        v1.window._qt_window,
        v2.window._qt_window,
    ]
    assert _QtMainWindow.current() == v2.window._qt_window

    # Viewer.current() will always give the most recently activated viewer.
    v1.window.activate()
    assert _QtMainWindow.current() == v1.window._qt_window
    v2.window.activate()
    assert _QtMainWindow.current() == v2.window._qt_window

    # The list remembers the z-order of previous viewers ...
    v2.close()
    assert _QtMainWindow.current() == v1.window._qt_window
    assert _QtMainWindow._instances == [v1.window._qt_window]

    # and when none are left, Viewer.current() becomes None again
    v1.close()
    assert _QtMainWindow._instances == []
    assert _QtMainWindow.current() is None


def test_drag_tool_menus_reflect_disabled_tool(make_napari_plot_viewer: Callable[[], Viewer]) -> None:
    """The toolbar can disable the drag tool and the Interaction menu reflects that choice."""
    viewer = make_napari_plot_viewer()
    window = viewer.window
    try:
        menu = create_tools_menu(window._qt_viewer.viewerToolbar)
        no_tool = next(action for action in menu.actions() if action.text() == "No drag tool")
        assert not no_tool.isChecked()
        no_tool.trigger()
        assert viewer.drag_tool.active == DragMode.NONE
        assert viewer.drag_tool.tool is None
        assert window._menu_tool_none.isChecked()
        assert not window._menu_tool_h_span.isChecked()

        window._menu_tool_h_span.trigger()
        assert viewer.drag_tool.active == DragMode.HORIZONTAL_SPAN
        assert viewer.drag_tool.tool is not None
        assert not window._menu_tool_none.isChecked()
    finally:
        viewer.close()


def test_tools_menu_is_deleted_after_every_use(make_napari_plot_viewer: Callable[[], Viewer]) -> None:
    """The toolbar menu is rebuilt on every click, so it and its actions must not pile up under the toolbar."""
    from qtpy.QtCore import QCoreApplication, QEvent, QObject
    from qtpy.QtWidgets import QMenu

    toolbar = make_napari_plot_viewer().window._qt_viewer.viewerToolbar
    n_children = len(toolbar.findChildren(QObject))
    for _ in range(3):
        toolbar._open_tools_menu()
        (menu,) = toolbar.findChildren(QMenu)
        menu.hide()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert len(toolbar.findChildren(QObject)) == n_children


def test_napari_current_viewer_is_plot_viewer(make_napari_plot_viewer: Callable[[], Viewer]) -> None:
    """napari finds the napari-plot viewer, e.g. when it creates a thread worker."""
    from napari.viewer import current_viewer

    viewer = make_napari_plot_viewer()
    assert current_viewer() is viewer


def test_napari_notification_is_shown(make_napari_plot_viewer: Callable[..., Viewer], qtbot: QtBot) -> None:
    """napari notifications pop up over the napari-plot canvas."""
    from napari._qt.dialogs.qt_notification import NapariQtNotification
    from napari.utils.notifications import Notification

    canvas = make_napari_plot_viewer(show=True).window._qt_viewer.canvas.native
    NapariQtNotification.show_notification(Notification("message", "error"))
    qtbot.waitUntil(lambda: len(canvas.findChildren(NapariQtNotification)) == 1)
    canvas.findChild(NapariQtNotification).close()


def test_status_update_after_close_is_ignored(make_napari_plot_viewer: Callable[[], Viewer], qtbot: QtBot) -> None:
    """A status queued by the status thread before closing must not fail when it is delivered afterwards."""
    from qtpy.QtCore import QThread

    viewer = make_napari_plot_viewer()
    status_changed = viewer.window._qt_window.status_thread.status_and_tooltip_changed

    class EmitStatus(QThread):
        def run(self) -> None:
            status_changed.emit(("late", ""))

    thread = EmitStatus()
    thread.start()
    thread.wait()
    with qtbot.captureExceptions() as exceptions:
        viewer.close()
        qtbot.wait(20)
    assert exceptions == []
