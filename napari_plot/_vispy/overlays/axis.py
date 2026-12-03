"""Axes visual"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import numpy as np
from vispy.scene import AxisWidget
from vispy.scene.widgets import Grid

from napari_plot._vispy.components.axis import _tick_label_sizes, elide_labels, fit_rotated_labels
from napari_plot.components.axis import AxisScale

if TYPE_CHECKING:
    from napari.utils.events import Event

    from napari_plot.components.canvas import PlotGridCell

# category labels may take at most this share of the plot height (x-axis) or width (y-axis); longer ones are elided
MAX_TICK_LABEL_FRACTION = 0.4


def _format_categories(categories: tuple[str, ...] | None, formatter: Callable[[str], str] | None) -> tuple[str, ...]:
    """Return the displayed categorical tick labels."""
    if not categories:
        return ()
    return categories if formatter is None else tuple(str(formatter(label)) for label in categories)


def _rotated_anchors(rotation: float) -> tuple[str, str] | None:
    """Return text anchors that put the end of a label rotated counter-clockwise by `rotation` at its tick."""
    if rotation == 0:
        return None
    vertical = "middle" if abs(rotation) >= 90 else "top"
    return ("right" if rotation > 0 else "left"), vertical


class VispyAxisVisual:
    """Axes visual"""

    node_kwargs: ClassVar[dict] = {}
    dimension: ClassVar[Literal["x", "y"]]

    def __init__(self, viewer, parent=None, order=1e6):
        self._viewer = viewer
        self._cell_model: PlotGridCell | None = None
        self._own_formatter = False
        self._size_parent: Grid | None = None  # the grid whose size limits the space of the tick labels

        self.node = AxisWidget(
            axis_font_size=10,
            axis_label_margin=50,
            axis_color="#FFFFFF",
            text_color="#FFFFFF",
            **self.node_kwargs,
        )
        self.node.order = order
        parent.add(self.node)

        self._suppressed = False
        self._viewer.axis.events.visible.connect(self._on_visible_change)
        self._viewer.axis.events.tick_color.connect(self._on_color_change)
        self._viewer.axis.events.label_color.connect(self._on_color_change)
        self._viewer.events.theme.connect(self._on_color_change)
        self._viewer.axis.events.tick_size.connect(self._on_size_change)
        self._viewer.axis.events.label_size.connect(self._on_size_change)
        for field in ("minor_ticks", "tick_notation", "power", "datetime_origin"):
            getattr(self._viewer.axis.events, f"{self.dimension}_{field}").connect(self._on_tick_options_change)

        self._on_visible_change(None)
        self._on_color_change(None)
        self._on_size_change(None)
        self._on_label_change(None)
        self._on_margin_change(None)
        self._on_max_size_change(None)
        self.on_tick_formatter_change(None)
        self._on_tick_options_change()
        self.node.events.parent_change.connect(self._on_parent_change)

    def _on_parent_change(self, _evt=None) -> None:
        """Follow the size of the grid that holds the axis, which limits how much space the tick labels may take."""
        parent = self.node.parent if isinstance(self.node.parent, Grid) else None
        if parent is self._size_parent:
            return
        if self._size_parent is not None:
            self._size_parent.events.resize.disconnect(self._update_label_space)
        self._size_parent = parent
        if parent is not None:
            parent.events.resize.connect(self._update_label_space)
        self._update_label_space()

    def _max_label_growth(self) -> float:
        """Return the most extra space the tick labels may take: a share of the height (x) or width (y) of the plot."""
        grid = self.node.parent
        size = 0.0
        if isinstance(grid, Grid):
            size = float(grid.height if self.dimension == "x" else grid.width)
        return MAX_TICK_LABEL_FRACTION * size if size > 0 else np.inf

    def _category_labels(self) -> tuple[str, ...]:
        """Return the formatted category labels, before they are elided to fit."""
        return _format_categories(self._axis_setting("categories"), self._axis_setting("category_formatter"))

    def configure_cell(
        self, cell: PlotGridCell | None, *, label_visible: bool = True, own_formatter: bool = False
    ) -> None:
        """Apply the grid cell's axis settings, using the viewer's defaults for unspecified fields.

        With ``own_formatter``, the tick formatter comes only from the cell (``None`` is the default format).
        """
        self._cell_model = cell
        self._own_formatter = own_formatter and cell is not None
        self._on_scale_change()
        self._on_label_change()
        self.on_tick_formatter_change()
        self._on_visible_change()
        self._on_color_change()
        self._on_size_change()
        self.node.axis._axis_label_vis.visible = label_visible

    def _setting(self, name: str) -> Any:
        """Return a setting of the viewer's axis, unless the grid cell overrides it."""
        value = getattr(self._cell_model, name, None)
        return getattr(self._viewer.axis, name) if value is None else value

    def _axis_setting(self, field: str) -> Any:
        if field == "scale" and self._cell_model is not None:
            return self._cell_model.axis_scale(self.dimension, self._viewer.axis)
        name = f"{self.dimension}_{field}"
        value = getattr(self._cell_model, name, None)
        if field == "tick_formatter" and getattr(self, "_own_formatter", False):
            return value
        return getattr(self._viewer.axis, name) if value is None else value

    def _on_tick_options_change(self, _evt: Event | None = None) -> None:
        ticker = self.node.axis.ticker
        ticker.minor_ticks = self._axis_setting("minor_ticks")
        ticker.notation = self._axis_setting("tick_notation")
        ticker.power = self._axis_setting("power")
        ticker.datetime_origin = self._axis_setting("datetime_origin")
        self._refresh_tick_layout()

    def _on_visible_change(self, _evt=None):
        """Show the axis unless it is hidden for all cells, this cell or suppressed (the space is kept for a cell)."""
        cell_visible = getattr(self._cell_model, f"{self.dimension}_visible", None) is not False
        self.node.visible = self._viewer.axis.visible and cell_visible and not self._suppressed

    def suppress(self, suppressed: bool) -> None:
        """Hide this axis and collapse its gutter while preserving global settings."""
        self._suppressed = suppressed
        self._on_visible_change()
        self._on_max_size_change(None)

    def _on_color_change(self, _evt=None) -> None:
        """Update axis colors from explicit settings and the viewer theme."""
        tick_color, label_color = self._viewer.axis.colors_for_theme(self._viewer.theme)
        cell = self._cell_model
        if cell is not None:
            tick_color = tick_color if cell.tick_color is None else cell.tick_color
            label_color = label_color if cell.label_color is None else cell.label_color
        self.node.axis.axis_color = tick_color
        self.node.axis.tick_color = tick_color
        self.node.axis.text_color = label_color
        self.node.axis.update()

    def _on_size_change(self, _evt=None):
        """Change node size"""
        self.node.axis.tick_font_size = self._setting("tick_size")
        self.node.axis.axis_font_size = self._setting("label_size")
        self._update_label_space()
        self._refresh_tick_layout()

    def _update_label_space(self, _evt=None) -> None:
        """Make room for the tick labels (only needed by axes with long category labels)."""

    def _set_size_limit(self, name: str, value: float) -> None:
        """Set the `height_max` or `width_max` of the axis widget and make the grid apply it."""
        if self._suppressed:
            value = 0
        if value != getattr(self.node, name):
            setattr(self.node, name, value)
            # the grid turns size limits into layout constraints only when it rebuilds its solver
            grid = self.node.parent
            if isinstance(grid, Grid):
                grid._need_solver_recreate = True
                grid._update_child_widgets()

    def _refresh_tick_layout(self) -> None:
        """Recalculate tick positions and labels on the next draw."""
        self.node.axis._need_update = True
        self.node.axis.update()

    def on_tick_formatter_change(self, _evt=None):
        """Change tick formatter."""
        self.node.axis.ticker.tick_format_func = self._axis_setting("tick_formatter")
        self._refresh_tick_layout()

    def _on_label_change(self, _evt=None):
        """Change label"""
        label = self._axis_setting("label")
        self.node.axis.ticker.axis_label = label
        self.node.axis.axis_label = label

    def _on_scale_change(self, _evt=None) -> None:
        """Update the axis scale and categorical labels."""
        scale = self._axis_setting("scale")
        self.node.axis.scale_type = "logarithmic" if scale is AxisScale.LOG else scale.value
        self.node.axis.ticker.category_labels = _format_categories(
            self._axis_setting("categories"), self._axis_setting("category_formatter")
        )
        self._update_label_space()
        self._refresh_tick_layout()

    def _on_margin_change(self, _evt=None):
        """Change margin"""
        raise NotImplementedError("Must implement method")

    def _on_max_size_change(self, _evt=None):
        """Change the maximum width/height of the axis visual"""
        raise NotImplementedError("Must implement method")


class VispyXAxisVisual(VispyAxisVisual):
    """X-axis visual"""

    node_kwargs: ClassVar[dict] = {"orientation": "bottom", "tick_label_margin": 20}
    dimension = "x"

    def __init__(self, viewer, parent=None, order=1e6):
        super().__init__(viewer, parent, order)
        self._viewer.axis.events.x_label.connect(self._on_label_change)
        self._viewer.axis.events.x_label_margin.connect(self._on_margin_change)
        self._viewer.axis.events.x_tick_margin.connect(self._on_margin_change)
        self._viewer.axis.events.x_max_size.connect(self._on_max_size_change)
        self._viewer.axis.events.x_tick_formatter.connect(self.on_tick_formatter_change)
        self._viewer.axis.events.x_scale.connect(self._on_scale_change)
        self._viewer.axis.events.x_categories.connect(self._on_scale_change)
        self._viewer.axis.events.x_category_formatter.connect(self._on_scale_change)
        self._viewer.axis.events.x_tick_rotation.connect(self._on_rotation_change)
        self._viewer.axis.events.x_thin_categories.connect(self._on_thin_change)
        self._on_rotation_change()
        self._on_thin_change()
        self._on_scale_change()
        self._on_parent_change()

    def configure_cell(
        self, cell: PlotGridCell | None, *, label_visible: bool = True, own_formatter: bool = False
    ) -> None:
        """Apply the grid cell's axis settings, including its tick label rotation."""
        super().configure_cell(cell, label_visible=label_visible, own_formatter=own_formatter)
        self._on_rotation_change()

    def _on_rotation_change(self, _evt=None) -> None:
        """Rotate the tick labels so that each one ends at its tick."""
        rotation = float(self._setting("x_tick_rotation"))
        self.node.axis.ticker.label_rotation = rotation
        self.node.axis.ticker._anchors = _rotated_anchors(rotation)
        self.node.axis._text.rotation = -rotation  # vispy rotates clockwise
        self._update_label_space()
        self._refresh_tick_layout()

    def _on_thin_change(self, _evt=None) -> None:
        """Show or hide overlapping category labels."""
        self.node.axis.ticker.thin_categories = self._viewer.axis.x_thin_categories
        self._refresh_tick_layout()

    def _label_growth(self) -> float:
        """Fit the rotated category labels and return the extra height they need.

        Labels too long for `MAX_TICK_LABEL_FRACTION` of the plot height are elided, so that the plot keeps its room.
        """
        ticker = getattr(self.node.axis, "ticker", None)
        if ticker is None:
            return 0.0
        labels = self._category_labels()
        ticker.category_labels = labels
        rotation = float(self._setting("x_tick_rotation"))
        if not labels or rotation == 0 or self._axis_setting("scale") is not AxisScale.CATEGORICAL:
            return 0.0
        try:
            ticker.category_labels, growth = fit_rotated_labels(
                self.node.axis, labels, rotation, self._max_label_growth()
            )
        except AttributeError:  # not attached to a canvas yet
            return 0.0
        return growth

    def _update_label_space(self, _evt=None) -> None:
        """Grow the axis and move its label down to fit rotated category labels."""
        growth = self._label_growth()
        self._set_size_limit("height_max", self._viewer.axis.x_max_size + growth)
        self.node.axis.axis_label_margin = self._viewer.axis.x_label_margin + growth
        self.node.axis._need_update = True
        self.node.update()

    def _on_margin_change(self, _evt=None):
        """Change margin"""
        self.node.axis.tick_label_margin = self._viewer.axis.x_tick_margin
        self._update_label_space()

    def _on_max_size_change(self, _evt=None):
        """Change the maximum width/height of the axis visual"""
        self._update_label_space()


class VispyYAxisVisual(VispyAxisVisual):
    """Y-axis visual"""

    node_kwargs: ClassVar[dict] = {"tick_label_margin": 10}
    dimension = "y"

    def __init__(self, viewer, parent=None, order=1e6):
        super().__init__(viewer, parent, order)
        self._viewer.axis.events.y_label.connect(self._on_label_change)
        self._viewer.axis.events.y_label_margin.connect(self._on_margin_change)
        self._viewer.axis.events.y_tick_margin.connect(self._on_margin_change)
        self._viewer.axis.events.y_max_size.connect(self._on_max_size_change)
        self._viewer.axis.events.y_tick_formatter.connect(self.on_tick_formatter_change)
        self._viewer.axis.events.y_scale.connect(self._on_scale_change)
        self._viewer.axis.events.y_categories.connect(self._on_scale_change)
        self._viewer.axis.events.y_category_formatter.connect(self._on_scale_change)
        self._viewer.axis.events.y_thin_categories.connect(self._on_thin_change)
        self._on_thin_change()
        self._on_scale_change()
        self._on_parent_change()

    def _on_thin_change(self, _evt=None) -> None:
        """Show or hide overlapping category labels."""
        self.node.axis.ticker.thin_categories = self._viewer.axis.y_thin_categories
        self._refresh_tick_layout()

    def _on_margin_change(self, _evt=None):
        """Change margin"""
        self.node.axis.tick_label_margin = self._viewer.axis.y_tick_margin
        self._update_label_space()

    def _on_max_size_change(self, _evt=None):
        """Change the maximum width/height of the axis visual"""
        self._update_label_space()

    def _label_growth(self) -> float:
        """Fit the category labels and return the extra width they need beyond the default label space.

        Labels too long for `MAX_TICK_LABEL_FRACTION` of the plot width are elided, so that the plot keeps its room.
        """
        ticker = getattr(self.node.axis, "ticker", None)
        if ticker is None:
            return 0.0
        labels = self._category_labels()
        ticker.category_labels = labels
        if not labels or self._axis_setting("scale") is not AxisScale.CATEGORICAL:
            return 0.0
        # the axis title sits `y_label_margin` from the axis line: keep the tick labels and the title apart
        axis = self._viewer.axis
        reserved = axis.y_tick_margin + 2 * self._setting("label_size") - axis.y_label_margin
        try:
            widths, _ = _tick_label_sizes(self.node.axis, labels)
            max_growth = self._max_label_growth()
            if float(np.max(widths)) + reserved > max_growth:
                ticker.category_labels = elide_labels(self.node.axis, labels, max(max_growth - reserved, 0.0))
                widths, _ = _tick_label_sizes(self.node.axis, ticker.category_labels)
        except AttributeError:  # not attached to a canvas yet
            return 0.0
        return max(0.0, float(np.max(widths)) + reserved)

    def _update_label_space(self, _evt=None) -> None:
        """Widen the axis and move its title out to fit long category labels."""
        growth = self._label_growth()
        self._set_size_limit("width_max", self._viewer.axis.y_max_size + growth)
        self.node.axis.axis_label_margin = self._viewer.axis.y_label_margin + growth
        self.node.axis._need_update = True
        self.node.update()
