"""Toolbar"""

import typing as ty
from weakref import ref

import qtextra.helpers as hp
from qtextra.widgets.qt_toolbar_mini import QtMiniToolbar
from qtpy.QtCore import Qt
from qtpy.QtGui import QKeySequence
from qtpy.QtWidgets import QAction, QMenu, QWidget

from napari_plot._qt.component_controls.qt_plot_display_controls import QtPlotDisplayControls

if ty.TYPE_CHECKING:
    from napari_plot._qt.qt_viewer import QtViewer
    from napari_plot.viewer import Viewer


class QtViewToolbar(QWidget):
    """Qt toolbars"""

    # dialogs
    _dlg_axis = None

    def __init__(self, viewer: "Viewer", qt_viewer: "QtViewer", **kwargs):
        super().__init__(parent=qt_viewer)
        self.ref_viewer = ref(viewer)
        self.ref_qt_viewer = ref(qt_viewer)

        # create instance
        toolbar_right = QtMiniToolbar(qt_viewer, Qt.Orientation.Vertical, add_spacer=False)
        self.toolbar_right = toolbar_right
        self.layers_btn = toolbar_right.add_qta_tool(
            "layers",
            tooltip="Display layer controls",
            func=qt_viewer.on_toggle_controls_dialog,
        )
        self.tools_tool_btn = toolbar_right.add_qta_tool(
            "mdi6.cursor-default-click-outline",
            tooltip="Select plot interaction tool.",
            func=self._open_tools_menu,
        )
        self.tools_legend_btn = toolbar_right.add_qta_tool(
            "mdi6.format-list-bulleted-square",
            tooltip="Show/hide legend. Right-click to change legend settings.",
            checkable=True,
            check=viewer.legend.visible,
            func=self._toggle_legend_visible,
            func_menu=self._open_legend_controls,
        )
        viewer.legend.events.visible.connect(self._on_legend_visible)
        self.tools_text_btn = toolbar_right.add_qta_tool(
            "text",
            tooltip="Show/hide text label",
            checkable=True,
            check=viewer.text_overlay.visible,
            func=self._toggle_text_visible,
        )
        self.tools_axis_btn = toolbar_right.add_qta_tool(
            "axes",
            tooltip="Show axis controls",
            func=self._toggle_axis_controls,
        )
        self.tools_grid_btn = toolbar_right.add_qta_tool(
            "mdi6.grid",
            tooltip="Show/hide plot grid lines. Right-click to change grid line settings.",
            checkable=True,
            check=viewer.grid_lines.visible,
            func=self._toggle_grid_lines_visible,
            func_menu=self._open_grid_lines_controls,
        )
        viewer.grid_lines.events.visible.connect(self._sync_grid_lines_button)
        self.display_controls = QtPlotDisplayControls(toolbar_right, viewer)
        toolbar_right.insert_button(
            self.display_controls.grid_btn, toolbar_right.layout_.indexOf(self.tools_legend_btn), set_size=False
        )
        toolbar_right.insert_button(
            self.display_controls.layer_labels_btn, toolbar_right.layout_.indexOf(self.tools_axis_btn), set_size=False
        )
        self.tools_clip_btn = toolbar_right.add_qta_tool(
            "screenshot",
            tooltip="Copy figure to clipboard",
            func=qt_viewer.clipboard,
        )
        self.tools_camera_btn = toolbar_right.add_qta_tool(
            "mdi6.tune-variant",
            tooltip="Show camera controls",
            func=self._toggle_camera_controls,
        )
        self.tools_zoomout_btn = toolbar_right.add_qta_tool(
            "mdi6.fit-to-screen-outline", tooltip="Reset view", func=self._reset_view
        )
        self.tools_erase_btn = toolbar_right.add_qta_tool("erase", tooltip="Clear plot", func=self._clear_canvas)
        toolbar_right.add_spacer()

    def _clear_canvas(self):
        self.ref_viewer().clear_canvas()

    def _reset_view(self):
        self.ref_viewer().reset_view()

    def _toggle_grid_lines_visible(self, state: bool) -> None:
        self.ref_qt_viewer().viewer.grid_lines.visible = state

    def _sync_grid_lines_button(self, _event: object = None) -> None:
        # napari 0.10 overlays emit plain values (psygnal), so read the state from the model
        self.tools_grid_btn.setChecked(self.ref_viewer().grid_lines.visible)

    def _open_grid_lines_controls(self) -> None:
        """Open grid line overlay controls beside the toolbar button."""
        from napari_plot._qt.component_controls.qt_grid_lines_controls import QtGridLinesControls

        dlg = QtGridLinesControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_grid_btn, x_offset=dlg.width() * 2)

    def _toggle_text_visible(self, state):
        self.ref_qt_viewer().viewer.text_overlay.visible = state

    def _toggle_legend_visible(self, state: bool) -> None:
        """Set canvas legend visibility."""
        self.ref_qt_viewer().viewer.set_legend_visible(state)

    def _on_legend_visible(self, event: ty.Any) -> None:
        """Synchronize the toolbar toggle with model changes."""
        visible = getattr(event, "value", event)
        with hp.qt_signals_blocked(self.tools_legend_btn):
            self.tools_legend_btn.setChecked(bool(visible))

    def _open_legend_controls(self) -> None:
        """Open legend overlay controls beside the toolbar button."""
        from napari_plot._qt.component_controls.qt_legend_controls import QtLegendControls

        dlg = QtLegendControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_legend_btn, x_offset=dlg.width() * 2)

    def _toggle_axis_visible(self, state):
        self.ref_qt_viewer().viewer.axis.visible = state

    def _toggle_axis_controls(self, _):
        from napari_plot._qt.component_controls.qt_axis_controls import QtAxisControls

        dlg = QtAxisControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_axis_btn, x_offset=dlg.width() * 2)

    def _toggle_camera_controls(self, _):
        from napari_plot._qt.component_controls.qt_camera_controls import QtCameraControls

        dlg = QtCameraControls(self.ref_viewer(), self.ref_qt_viewer())
        dlg.show_left_of_widget(self.tools_camera_btn, x_offset=dlg.width() * 2)

    def _open_tools_menu(self):
        """Open menu of available tools."""
        menu = create_tools_menu(self)
        # built on every click, so delete it with its actions once it is hidden
        for action in menu.actions():
            action.setParent(menu)
        menu.aboutToHide.connect(menu.deleteLater)
        hp.show_menu(menu=menu)


def create_tools_menu(parent: "QtViewToolbar") -> QMenu:
    """Create a menu of available tools."""
    from napari_plot.components.dragtool import DragMode

    menu = QMenu(parent)
    actions = []
    toggle_tool = QAction("No drag tool", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.NONE)
    toggle_tool.triggered.connect(lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.NONE))
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Tool: Auto (zoom)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.AUTO)
    toggle_tool.triggered.connect(lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.AUTO))
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Tool: Auto (zoom + trigger)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.AUTO_TRIGGER)
    toggle_tool.triggered.connect(
        lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.AUTO_TRIGGER)
    )
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Tool: Box (zoom)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.BOX)
    toggle_tool.triggered.connect(lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.BOX))
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Tool: Horizontal span (zoom)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.HORIZONTAL_SPAN)
    toggle_tool.triggered.connect(
        lambda: setattr(
            parent.ref_qt_viewer().viewer.drag_tool,
            "active",
            DragMode.HORIZONTAL_SPAN,
        )
    )
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Tool: Vertical span (zoom)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.VERTICAL_SPAN)
    toggle_tool.triggered.connect(
        lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.VERTICAL_SPAN)
    )
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Select tool: Box (select)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.BOX_SELECT)
    toggle_tool.triggered.connect(
        lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.BOX_SELECT)
    )
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Select tool: Polygon (select)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.POLYGON)
    toggle_tool.triggered.connect(lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.POLYGON))
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    toggle_tool = QAction("Select tool: Lasso (select)", parent)
    toggle_tool.setCheckable(True)
    toggle_tool.setChecked(parent.ref_qt_viewer().viewer.drag_tool.active == DragMode.LASSO)
    toggle_tool.triggered.connect(lambda: setattr(parent.ref_qt_viewer().viewer.drag_tool, "active", DragMode.LASSO))
    menu.addAction(toggle_tool)
    actions.append(toggle_tool)

    # show the viewer's tool shortcuts next to the tools; the menu-scoped context binds nothing outside the open menu
    for action, key in zip(actions, (None, "A", None, "Z", "Y", "X", "S", "P", "L"), strict=True):
        if key:
            action.setShortcut(QKeySequence(key))
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)

    # ensures that only single tool can be selected at at ime
    hp.make_menu_group(menu, *actions)
    return menu
