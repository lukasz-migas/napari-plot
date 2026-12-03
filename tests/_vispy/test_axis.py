"""Tests for Vispy axis tick formatting."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pytest

import napari_plot._vispy.components.axis as axis_module
from napari_plot._vispy.components.axis import (
    Ticker,
    _format_ticks,
    _get_categorical_ticks,
    _get_log_ticks,
    _get_major_ticks,
    _tick_label_extents,
    _tick_label_sizes,
    _tick_labels_overlap,
    fit_rotated_labels,
    rotated_label_growth,
)
from napari_plot.components.axis import TickNotation


def _make_axis(
    *,
    domain: tuple[float, float] = (0.0, 16000.0),
    length: float = 1275.0,
    tick_font_size: float = 24.0,
    vertical: bool = False,
    scale_type: str = "linear",
) -> SimpleNamespace:
    """Create the minimal axis interface needed by the custom ticker."""
    end = [0.0, length] if vertical else [length, 0.0]
    return SimpleNamespace(
        domain=np.asarray(domain),
        pos=np.asarray([[0.0, 0.0], end]),
        scale_type=scale_type,
        transforms=SimpleNamespace(dpi=96.0),
        _stop_at_major=(False, False),
        _text=SimpleNamespace(face="Arial", bold=False, italic=False),
        tick_font_size=tick_font_size,
    )


def test_format_ticks_preserves_single_argument_formatters() -> None:
    calls = []

    def formatter(value: float) -> str:
        calls.append(value)
        return f"{value:.1f}"

    labels = _format_ticks(formatter, np.asarray([0.0, 0.5, 1.0]), 0.5)

    assert labels == ["0.0", "0.5", "1.0"]
    assert calls == [0.0, 0.5, 1.0]


def test_power_ticks_are_labeled_in_data_coordinates(monkeypatch) -> None:
    axis = _make_axis(domain=(9, -4), scale_type="power")
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: np.array([-4, 0, 9]))

    fractions, _minor, labels = Ticker(axis)._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [1, 9 / 13, 0])
    assert labels == ["-2", "0", "3"]


def test_datetime_ticks_use_the_configured_origin(monkeypatch) -> None:
    axis = _make_axis(domain=(0, 86400), scale_type="datetime")
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: np.array([0, 86400]))
    ticker = Ticker(axis)
    ticker.datetime_origin = datetime(2026, 11, 23, tzinfo=UTC)
    assert ticker._get_tick_frac_labels()[2] == ["2026-11-23", "2026-11-24"]


def test_offset_ticks_report_the_common_base(monkeypatch) -> None:
    axis = _make_axis(domain=(1e9, 1e9 + 2))
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: np.array([1e9, 1e9 + 1, 1e9 + 2]))
    ticker = Ticker(axis)
    ticker.notation = TickNotation.OFFSET
    ticker.axis_label = "Reading"

    assert ticker._get_tick_frac_labels()[2] == ["0", "1", "2"]
    assert axis._axis_label == "Reading (+1e+09)"


def test_reset_tick_formatter_retains_the_selected_notation(qapp) -> None:
    from vispy.scene import ViewBox

    from napari_plot._vispy.overlays.axis import VispyXAxisVisual
    from napari_plot.components.viewer_model import ViewerModel

    viewer = ViewerModel()
    visual = VispyXAxisVisual(viewer, parent=ViewBox())
    axis = visual.node.axis
    viewer.axis.x_tick_notation = "scientific"
    viewer.axis.x_tick_formatter = lambda _value: "custom"
    assert axis.ticker._formatter(np.array([0, 1]))(1) == "custom"
    viewer.axis.x_tick_formatter = None
    assert axis.ticker._formatter(np.array([0, 1]))(1) == "1.000e+00"


def test_format_ticks_passes_spacing_to_opted_in_formatters() -> None:
    calls = []

    def formatter(value: float, *, tick_spacing: float | None = None) -> str:
        calls.append((value, tick_spacing))
        return str(value)

    labels = _format_ticks(formatter, np.asarray([0.17, 0.171]), 0.001)

    assert labels == ["0.17", "0.171"]
    assert calls == [(0.17, 0.001), (0.171, 0.001)]


def test_format_ticks_supports_kwargs_formatters() -> None:
    calls = []

    def formatter(value: float, **kwargs: float) -> str:
        calls.append((value, kwargs))
        return str(value)

    _format_ticks(formatter, np.asarray([1.0]), 0.25)

    assert calls == [(1.0, {"tick_spacing": 0.25})]


def test_ticker_passes_computed_major_tick_spacing(monkeypatch) -> None:
    major_ticks = np.asarray([0.1675, 0.16875, 0.17, 0.17125])
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: major_ticks)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))
    axis = _make_axis(domain=(0.1675, 0.17125), length=100.0)
    axis.transforms.dpi = 100.0
    calls = []

    def formatter(value: float, *, tick_spacing: float | None = None) -> str:
        calls.append((value, tick_spacing))
        return str(value)

    Ticker(axis, tick_format_func=formatter)._get_tick_frac_labels()

    np.testing.assert_allclose(calls, [(value, 0.00125) for value in major_ticks])


def test_tick_label_extents_use_axis_direction_and_font_size(qapp) -> None:
    horizontal = _make_axis(tick_font_size=20.0)
    vertical = _make_axis(tick_font_size=20.0, vertical=True)
    smaller = _make_axis(tick_font_size=10.0)

    horizontal_extent = _tick_label_extents(horizontal, ["16000"])[0]
    vertical_extent = _tick_label_extents(vertical, ["16000"])[0]
    smaller_extent = _tick_label_extents(smaller, ["16000"])[0]

    assert horizontal_extent > vertical_extent
    assert horizontal_extent > smaller_extent


@pytest.mark.parametrize(
    ("length", "expected"),
    [(200.0, False), (100.0, True)],
)
def test_tick_labels_overlap_uses_available_axis_length(monkeypatch, length: float, expected: bool) -> None:
    axis = _make_axis(domain=(0.0, 2.0), length=length)
    values = np.asarray([0.0, 1.0, 2.0])
    labels = ["0", "1", "2"]
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, _labels: np.full(3, 60.0))

    assert _tick_labels_overlap(axis, values, labels, axis.domain) is expected


def test_ticker_reduces_density_for_wide_labels(monkeypatch) -> None:
    calls = []

    def locator(_start, _stop, _inches, density):
        calls.append(density)
        step = 1000.0 if density >= 1.0 else 2000.0
        return np.arange(0.0, 16000.0 + step, step)

    monkeypatch.setattr(axis_module, "_get_ticks_talbot", locator)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.full(len(labels), 90.0))
    axis = _make_axis()

    fractions, _minor, labels = Ticker(axis)._get_tick_frac_labels()

    assert calls == [2.0, 1.5, 1.125, 0.84375]
    assert len(fractions) == len(labels) == 9
    assert labels == [str(value) for value in range(0, 16001, 2000)]


def test_ticker_keeps_density_when_short_labels_fit(monkeypatch) -> None:
    calls = []
    major_ticks = np.arange(0.0, 16001.0, 1000.0)

    def locator(_start, _stop, _inches, density):
        calls.append(density)
        return major_ticks

    monkeypatch.setattr(axis_module, "_get_ticks_talbot", locator)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.full(len(labels), 20.0))

    fractions, _minor, labels = Ticker(_make_axis())._get_tick_frac_labels()

    assert calls == [2.0]
    assert len(fractions) == len(labels) == len(major_ticks)


def test_reduced_ticks_pass_final_spacing_to_formatter(monkeypatch) -> None:
    def locator(_start, _stop, _inches, density):
        step = 1000.0 if density >= 1.0 else 2000.0
        return np.arange(0.0, 16000.0 + step, step)

    monkeypatch.setattr(axis_module, "_get_ticks_talbot", locator)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.full(len(labels), 90.0))
    calls = []

    def formatter(value: float, *, tick_spacing: float | None = None) -> str:
        calls.append((value, tick_spacing))
        return f"{value:g}"

    _fractions, _minor, labels = Ticker(_make_axis(), tick_format_func=formatter)._get_tick_frac_labels()

    assert labels == [str(value) for value in range(0, 16001, 2000)]
    assert calls[-len(labels) :] == [(float(value), 2000.0) for value in range(0, 16001, 2000)]


def test_ticker_preserves_reversed_domain_and_masks_outside_ticks(monkeypatch) -> None:
    major_ticks = np.asarray([-5.0, 0.0, 5.0, 10.0, 15.0])
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: major_ticks)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))

    fractions, minor, labels = Ticker(_make_axis(domain=(10.0, 0.0)))._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [1.0, 0.5, 0.0])
    assert labels == ["0", "5", "10"]
    assert np.all((minor >= 0.0) & (minor <= 1.0))


def test_ticker_thins_labels_when_lower_density_still_overlaps(monkeypatch) -> None:
    major_ticks = np.arange(0.0, 5.0)
    monkeypatch.setattr(axis_module, "_get_ticks_talbot", lambda *_args: major_ticks)
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.full(len(labels), 1000.0))
    axis = _make_axis(domain=(0.0, 4.0), length=20.0)

    major, labels = _get_major_ticks(axis, axis_module.default_tick_formatter, axis.domain, 2.0)

    np.testing.assert_allclose(major, major_ticks)
    assert sum(bool(label) for label in labels) == 1
    assert not _tick_labels_overlap(axis, major, labels, axis.domain)


def test_log_ticker_places_decades_at_equal_intervals(monkeypatch) -> None:
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))
    axis = _make_axis(domain=(0.0, 3.0), scale_type="logarithmic")

    fractions, minor, labels = Ticker(axis)._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [0.0, 1 / 3, 2 / 3, 1.0])
    assert labels == ["1", "10", "100", "1000"]
    assert np.any(np.isclose(minor, np.log10(2.0) / 3.0))
    assert np.all((minor >= 0.0) & (minor <= 1.0))


def test_log_ticker_preserves_reversed_domain(monkeypatch) -> None:
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))
    axis = _make_axis(domain=(3.0, 0.0), scale_type="logarithmic")

    fractions, _minor, labels = Ticker(axis)._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [1.0, 2 / 3, 1 / 3, 0.0])
    assert labels == ["1", "10", "100", "1000"]


def test_log_ticker_uses_subdivisions_within_one_decade(monkeypatch) -> None:
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))
    domain = np.log10(np.asarray([2.0, 8.0]))
    axis = _make_axis(domain=tuple(domain), scale_type="logarithmic")

    major, _minor, labels = _get_log_ticks(axis, axis_module.default_tick_formatter, domain)
    visible = axis_module._visible_tick_mask(major, domain)

    np.testing.assert_allclose(np.power(10.0, major[visible]), [2.0, 5.0])
    assert [label for label, keep in zip(labels, visible, strict=True) if keep] == ["2", "5"]


def test_log_ticker_uses_nice_values_for_a_narrow_range(monkeypatch) -> None:
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.zeros(len(labels)))
    domain = np.log10(np.asarray([2.1, 2.2]))
    axis = _make_axis(domain=tuple(domain), scale_type="logarithmic")
    spacings: list[float | None] = []

    def formatter(value: float, *, tick_spacing: float | None = None) -> str:
        spacings.append(tick_spacing)
        return f"{value:g}"

    major, _minor, labels = _get_log_ticks(axis, formatter, domain)
    visible = axis_module._visible_tick_mask(major, domain)

    assert np.count_nonzero(visible) >= 2
    assert all(label for label, keep in zip(labels, visible, strict=True) if keep)
    assert all(spacing is not None for spacing in spacings)


def test_categorical_ticker_places_ordered_labels(monkeypatch) -> None:
    monkeypatch.setattr(
        axis_module,
        "_tick_label_extents",
        lambda _axis, labels: np.zeros(len(labels)),
    )
    axis = _make_axis(domain=(0.0, 3.0), scale_type="categorical")
    ticker = Ticker(axis)
    ticker.category_labels = ("alpha", "beta", "gamma", "delta")

    fractions, minor, labels = ticker._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [0.0, 1 / 3, 2 / 3, 1.0])
    assert labels == ["alpha", "beta", "gamma", "delta"]
    assert len(minor) == 0


def test_categorical_ticker_limits_labels_to_visible_domain(monkeypatch) -> None:
    monkeypatch.setattr(
        axis_module,
        "_tick_label_extents",
        lambda _axis, labels: np.zeros(len(labels)),
    )
    axis = _make_axis(domain=(2.5, 0.5), scale_type="categorical")
    ticker = Ticker(axis)
    ticker.category_labels = ("alpha", "beta", "gamma", "delta")

    fractions, _minor, labels = ticker._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [0.75, 0.25])
    assert labels == ["beta", "gamma"]


def test_categorical_ticker_centers_single_category(monkeypatch) -> None:
    monkeypatch.setattr(
        axis_module,
        "_tick_label_extents",
        lambda _axis, labels: np.zeros(len(labels)),
    )
    axis = _make_axis(domain=(0.0, 0.0), scale_type="categorical")
    ticker = Ticker(axis)
    ticker.category_labels = ("only",)

    fractions, _minor, labels = ticker._get_tick_frac_labels()

    np.testing.assert_allclose(fractions, [0.5])
    assert labels == ["only"]


def test_categorical_ticker_thins_overlapping_labels(monkeypatch) -> None:
    monkeypatch.setattr(
        axis_module,
        "_tick_label_extents",
        lambda _axis, labels: np.full(len(labels), 100.0),
    )
    axis = _make_axis(domain=(0.0, 3.0), length=150.0)

    major, labels = _get_categorical_ticks(
        axis,
        ("alpha", "beta", "gamma", "delta"),
        axis.domain,
    )

    np.testing.assert_allclose(major, [0.0, 1.0, 2.0, 3.0])
    assert 0 < sum(bool(label) for label in labels) < len(labels)
    assert not _tick_labels_overlap(axis, major, labels, axis.domain)


def test_multiline_labels_measure_widest_line_and_stacked_height(qapp) -> None:
    """Wrapped labels are as wide as their longest line and as tall as all their lines."""
    horizontal = _make_axis(tick_font_size=12.0)
    vertical = _make_axis(tick_font_size=12.0, vertical=True)

    one_line, wrapped = _tick_label_extents(horizontal, ["Test (Negative)", "Test\n(Negative)"])
    assert wrapped < one_line
    single, double = _tick_label_extents(vertical, ["Test", "Test\n(Negative)"])
    np.testing.assert_allclose(double, 2 * single)


def test_category_formatter_changes_displayed_labels(make_napari_plot_viewer) -> None:
    """The axis category formatter rewrites the tick text but keeps the categories."""
    from napari_plot.components.axis import wrap_label

    viewer = make_napari_plot_viewer()
    viewer.axis.y_categories = ("Test (Negative)", "Brain")
    viewer.axis.y_category_formatter = wrap_label

    ticker = viewer.window._qt_viewer.canvas.y_axis.node.axis.ticker
    assert ticker.category_labels == ("Test\n(Negative)", "Brain")
    assert viewer.axis.y_categories == ("Test (Negative)", "Brain")


def test_rotated_labels_need_less_space_along_the_axis(qapp) -> None:
    """Vertical labels on a horizontal axis only need their height; angled ones need less than their width."""
    flat = _make_axis(tick_font_size=12.0)
    labels = ["Glycerophospholipids", "Fatty acyls"]
    widths, heights = _tick_label_sizes(flat, labels)
    np.testing.assert_allclose(_tick_label_extents(flat, labels), widths)

    vertical = _make_axis(tick_font_size=12.0)
    vertical.ticker = SimpleNamespace(label_rotation=90.0)
    np.testing.assert_allclose(_tick_label_extents(vertical, labels), heights)

    angled = _make_axis(tick_font_size=12.0)
    angled.ticker = SimpleNamespace(label_rotation=45.0)
    extents = _tick_label_extents(angled, labels)
    assert np.all(extents < widths)
    np.testing.assert_allclose(extents, heights / np.sin(np.radians(45.0)))


def test_rotated_label_growth_uses_the_longest_label(qapp) -> None:
    """Rotating labels grows the axis by the tallest rotated label minus the unrotated height."""
    axis = _make_axis(tick_font_size=12.0)
    labels = ["short", "a much longer label"]
    widths, heights = _tick_label_sizes(axis, labels)

    assert rotated_label_growth(axis, labels, 0.0) == 0.0
    np.testing.assert_allclose(rotated_label_growth(axis, labels, 90.0), widths.max() - heights.max())


def test_fit_rotated_labels_elides_labels_that_grow_too_much(qapp) -> None:
    """Labels that fit are kept; longer ones are elided so the rotated labels stay within the allowed growth."""
    axis = _make_axis(tick_font_size=12.0)
    labels = ["short", "221114_IMS_BlockQC_Set2_Slide5_NEG__roi=#0_mz=fix"]
    growth = rotated_label_growth(axis, labels, 90.0)

    assert fit_rotated_labels(axis, labels, 90.0, growth) == (tuple(labels), growth)

    fitted, fitted_growth = fit_rotated_labels(axis, labels, 90.0, growth / 2)
    assert fitted[0] == "short"
    assert fitted[1].endswith("\N{HORIZONTAL ELLIPSIS}")
    assert fitted_growth <= growth / 2 + 1e-6

    fitted, fitted_growth = fit_rotated_labels(axis, labels, 45.0, 20.0)
    assert fitted[1].endswith("\N{HORIZONTAL ELLIPSIS}")
    assert fitted_growth <= 20.0 + 1e-6


def test_categorical_ticker_can_keep_every_label(monkeypatch) -> None:
    """Without thinning, every category label is kept even when labels overlap."""
    monkeypatch.setattr(axis_module, "_tick_label_extents", lambda _axis, labels: np.full(len(labels), 100.0))
    axis = _make_axis(domain=(0.0, 3.0), length=150.0)
    categories = ("alpha", "beta", "gamma", "delta")

    _major, labels = _get_categorical_ticks(axis, categories, axis.domain, thin=False)

    assert labels == list(categories)


def test_x_tick_rotation_rotates_labels_and_grows_axis(make_napari_plot_viewer) -> None:
    """Rotating category labels rotates the text, anchors its end at the tick and makes room below the axis."""
    viewer = make_napari_plot_viewer()
    viewer.axis.x_categories = ("Glycerophospholipids", "Fatty acyls", "Sphingolipids")
    node = viewer.window._qt_viewer.canvas.x_axis.node
    height = node.height_max

    viewer.axis.x_tick_rotation = 45
    assert node.axis._text.rotation == -45
    assert node.axis.ticker._anchors == ("right", "top")
    assert node.height_max > height
    assert node.axis.axis_label_margin > viewer.axis.x_label_margin

    viewer.axis.x_tick_rotation = 0
    assert node.axis.ticker._anchors is None
    assert node.height_max == viewer.axis.x_max_size


def test_long_rotated_x_categories_are_elided_to_keep_the_plot(make_napari_plot_viewer) -> None:
    """Rotated category labels take at most a share of the plot height; longer ones are elided."""
    from napari_plot._vispy.overlays.axis import MAX_TICK_LABEL_FRACTION

    viewer = make_napari_plot_viewer()
    x_axis = viewer.window._qt_viewer.canvas.x_axis
    node = x_axis.node
    grid_height = float(node.parent.height)
    assert grid_height > 0

    categories = tuple(f"221114_IMS_BlockQC_Set{index}_Slide{index}_NEG__roi=#0_mz=fix" * 4 for index in range(3))
    viewer.axis.x_categories = categories
    viewer.axis.x_tick_rotation = 90

    assert node.height_max <= viewer.axis.x_max_size + MAX_TICK_LABEL_FRACTION * grid_height + 1e-6
    assert all(label.endswith("\N{HORIZONTAL ELLIPSIS}") for label in node.axis.ticker.category_labels)
    assert viewer.axis.x_categories == categories  # only the displayed labels are shortened

    viewer.axis.x_tick_rotation = 0
    assert node.axis.ticker.category_labels == categories


def test_long_y_categories_widen_axis(make_napari_plot_viewer) -> None:
    """Category labels wider than the default label space widen the y-axis and move its title out."""
    viewer = make_napari_plot_viewer()
    node = viewer.window._qt_viewer.canvas.y_axis.node
    assert node.width_max == viewer.axis.y_max_size

    viewer.axis.y_categories = ("A", "B")
    assert node.width_max == viewer.axis.y_max_size

    viewer.axis.y_categories = ("Glycerophospholipids and other very long class names", "B")
    assert node.width_max > viewer.axis.y_max_size
    assert node.axis.axis_label_margin > viewer.axis.y_label_margin

    viewer.axis.y_categories = None
    assert node.width_max == viewer.axis.y_max_size
    assert node.axis.axis_label_margin == viewer.axis.y_label_margin


def test_long_y_categories_are_elided_to_keep_the_plot(make_napari_plot_viewer) -> None:
    """Category labels take at most a share of the plot width; longer ones are elided."""
    from napari_plot._vispy.overlays.axis import MAX_TICK_LABEL_FRACTION

    viewer = make_napari_plot_viewer()
    node = viewer.window._qt_viewer.canvas.y_axis.node
    grid_width = float(node.parent.width)
    assert grid_width > 0

    categories = ("221114_IMS_BlockQC_Set2_Slide5_NEG__roi=#0_mz=fix" * 6, "B")
    viewer.axis.y_categories = categories

    assert node.width_max <= viewer.axis.y_max_size + MAX_TICK_LABEL_FRACTION * grid_width + 1e-6
    assert node.axis.ticker.category_labels[0].endswith("\N{HORIZONTAL ELLIPSIS}")
    assert node.axis.ticker.category_labels[1] == "B"
    assert viewer.axis.y_categories == categories  # only the displayed labels are shortened


def test_thin_categories_reaches_both_tickers(make_napari_plot_viewer) -> None:
    """Turning thinning off is passed to the x and y tickers."""
    viewer = make_napari_plot_viewer()
    canvas = viewer.window._qt_viewer.canvas

    viewer.axis.x_thin_categories = False
    viewer.axis.y_thin_categories = False

    assert canvas.x_axis.node.axis.ticker.thin_categories is False
    assert canvas.y_axis.node.axis.ticker.thin_categories is False
