"""Conftest module for napari-plot tests."""

from __future__ import annotations

import gc
import os
import sys
import typing as ty
import warnings
from weakref import WeakSet

import numpy as np
import pytest

if ty.TYPE_CHECKING:
    from pytest import FixtureRequest
    from qtpy.QtWidgets import QApplication

COUNTER = 0
_SAVE_GRAPH_OPNAME = "--save-leaked-object-graph-np"
_SHOW_VIEWER = "--show-napari-plot-viewer"


@pytest.fixture(scope="session", autouse=True)
def _cleanup_pyqt6_before_shutdown(qapp: QApplication) -> ty.Iterator[None]:
    """Release Qt objects before PyQt6 runs its interpreter-exit cleanup."""
    yield

    from qtpy import PYQT6

    if not PYQT6:
        return

    from qtpy.QtCore import QCoreApplication, QEvent, QThreadPool
    from qtpy.QtWidgets import QApplication

    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()

    QThreadPool.globalInstance().waitForDone(5_000)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    gc.collect()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> ty.Generator[None, object, object]:
    """Pause the cyclic GC while a test runs and collect the youngest generation once it has been torn down.

    Viewers create many reference cycles, so the automatic GC keeps scanning the whole (growing) heap during tests,
    and it may free Qt objects at an arbitrary moment (e.g. inside a paint event). With the GC paused, nothing gets
    promoted out of generation 0, so collecting only that generation reclaims everything the test created without
    scanning the whole heap.
    """
    gc.disable()
    try:
        return (yield)
    finally:
        gc.enable()
        gc.collect(0)


def pytest_addoption(parser):
    parser.addoption(
        _SHOW_VIEWER,
        action="store_true",
        default=False,
        help="don't show viewer during tests",
    )

    parser.addoption(
        _SAVE_GRAPH_OPNAME,
        action="store_true",
        default=False,
        help="Try to save a graph of leaked object's reference (need objgraphand graphviz installed",
    )


def fail_obj_graph(Klass):
    """
    Fail is a given class _instances weakset is non empty and print the object graph.
    """

    try:
        import objgraph
    except ImportError:
        return

    if len(Klass._instances) != 0:
        global COUNTER
        COUNTER += 1
        import gc

        gc.collect()

        filename = f"{Klass.__name__}-leak-backref-graph-{COUNTER}.pdf"
        objgraph.show_backrefs(
            list(Klass._instances),
            max_depth=20,
            filename=filename,
        )

        # DO not remove len, this can break as C++ obj are gone, but python objects
        # still hang around and _repr_ would crash.
        raise AssertionError(len(Klass._instances))


@pytest.fixture
def make_napari_plot_viewer(qtbot, request: FixtureRequest):
    """A fixture function that creates a napari viewer for use in testing.

    Use this fixture as a function in your tests:

        viewer = make_napari_viewer()

    It accepts all the same arguments as napari.Viewer, plus the following
    test-related paramaters:

    ViewerClass : Type[napari.Viewer], optional
        Override the viewer class being used.  By default, will
        use napari.viewer.Viewer
    strict_qt : bool or str, optional
        If True, a check will be performed after test cleanup to make sure that
        no top level widgets were created and *not* cleaned up during the
        test.  If the string "raise" is provided, an AssertionError will be
        raised.  Otherwise a warning is emitted.
        By default, this is False unless the test is being performed within
        the napari package.
        This can be made globally true by setting the 'NAPARI_STRICT_QT'
        environment variable.

    Examples
    --------
    >>> def test_adding_shapes(make_napari_plot_viewer):
    ...     viewer = make_napari_plot_viewer()
    ...     viewer.add_shapes()
    ...     assert len(viewer.layers) == 1

    >>> def test_something_with_strict_qt_tests(make_napari_plot_viewer):
    ...     viewer = make_napari_plot_viewer(strict_qt=True)
    """
    from qtpy.QtWidgets import QApplication

    from napari_plot import Viewer
    from napari_plot._qt.qt_viewer import QtViewer

    # from napari.settings import get_settings
    #
    # settings = get_settings()
    # settings.reset()

    viewers: WeakSet[Viewer] = WeakSet()

    # may be overridden by using `make_napari_plot_viewer(strict=True)`
    _strict = False

    initial = QApplication.topLevelWidgets()
    prior_exception = getattr(sys, "last_value", None)
    is_internal_test = request.module.__name__.startswith("napari.")  # this should use `napari_plot.`

    def actual_factory(
        *model_args,
        ViewerClass=Viewer,
        strict_qt=is_internal_test or os.getenv("NAPARI_STRICT_QT"),
        **model_kwargs,
    ):
        nonlocal _strict
        _strict = strict_qt

        should_show = request.config.getoption(_SHOW_VIEWER)
        model_kwargs["show"] = model_kwargs.pop("show", should_show)
        viewer = ViewerClass(*model_args, **model_kwargs)
        viewers.add(viewer)

        return viewer

    yield actual_factory

    # # Some tests might have the viewer closed, so this call will not be able
    # # to access the window.
    # with suppress(AttributeError):
    #     get_settings().reset()

    # close viewers, but don't saving window settings while closing
    for viewer in viewers:
        # if hasattr(viewer.window, "_qt_window"):
        #     with patch.object(viewer.window._qt_window, "_save_current_window_settings"):
        #         viewer.close()
        # else:
        viewer.close()

    # NOTE: no full `gc.collect()` here - `pytest_runtest_protocol` collects once the test has been torn down
    if request.config.getoption(_SAVE_GRAPH_OPNAME):
        gc.collect()
        fail_obj_graph(QtViewer)

    # _do_not_inline_below = len(QtViewer._instances)
    # # do not inline to avoid pytest trying to compute repr of expression.
    # # it fails if C++ object gone but not Python object.
    # assert _do_not_inline_below == 0

    # only check for leaked widgets if an exception was raised during the test,
    # or "strict" mode was used.
    if _strict and getattr(sys, "last_value", None) is prior_exception:
        QApplication.processEvents()
        leak = set(QApplication.topLevelWidgets()).difference(initial)
        # still not sure how to clean up some of the remaining vispy
        # vispy.app.backends._qt.CanvasBackendDesktop widgets...
        if any(n.__class__.__name__ != "CanvasBackendDesktop" for n in leak):
            # just a warning... but this can be converted to test errors
            # in pytest with `-W error`
            msg = f"""The following Widgets leaked!: {leak}.

            Note: If other tests are failing it is likely that widgets will leak
            as they will be (indirectly) attached to the tracebacks of previous failures.
            Please only consider this an error if all other tests are passing.\n\n
            """
            # Explanation notes on the above: While we are indeed looking at the
            # difference in sets of widgets between before and after, new object can
            # still not be garbage collected because of it.
            # in particular with VisPyCanvas, it looks like if a traceback keeps
            # contains the type, then instances are still attached to the type.
            # I'm not too sure why this is the case though.
            if _strict == "raise":
                raise AssertionError(msg)
            else:
                warnings.warn(msg)


@pytest.fixture
def MouseEvent():
    """Create a subclass for simulating vispy mouse events.

    Returns
    -------
    Event : Type
        A new tuple subclass named Event that can be used to create a
        NamedTuple object with fields "type" and "is_dragging".
    """

    class Event(ty.NamedTuple):
        """Event."""

        type: str
        is_dragging: bool
        position: tuple | list | np.ndarray
        view_direction: np.ndarray
        dims_displayed: np.ndarray
        dims_point: np.ndarray

    return Event


@pytest.fixture
def QtMouseEvent():
    """Create a subclass for simulating vispy mouse events.

    Returns
    -------
    Event : Type
        A new tuple subclass named Event that can be used to create a
        NamedTuple object with fields "type", "is_dragging", and "modifiers".
    """

    class Event(ty.NamedTuple):
        """Event."""

        type: str
        is_dragging: bool
        modifiers: list[str]
        pos: tuple | list | np.ndarray
        position: tuple | list | np.ndarray

    return Event
