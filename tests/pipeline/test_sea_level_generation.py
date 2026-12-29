# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the contour CLI without GEBCO downloads or optional GIS packages."""

import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest
from shapely.geometry import MultiLineString


@pytest.fixture
def contours(monkeypatch):
    # Load a private copy so the test doubles cannot leak into other imports.
    for package, stub in {
        "geojson": SimpleNamespace(),
        "xarray": SimpleNamespace(DataArray=object),
        "simplification.cutil": SimpleNamespace(simplify_coords=None),
        "skimage": SimpleNamespace(measure=None),
    }.items():
        monkeypatch.setitem(sys.modules, package, stub)
    spec = importlib.util.find_spec("pipeline.sea_level_contours.generate_all")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    grid = SimpleNamespace(
        values=[], lat=SimpleNamespace(values=[]), lon=SimpleNamespace(values=[])
    )
    monkeypatch.setattr(module, "load_gebco", lambda *args, **kwargs: grid)
    return module


def test_failed_level_cannot_overwrite_index_with_files_never_generated(
    contours, monkeypatch, tmp_path
):
    index = tmp_path / "metadata.json"
    index.write_text("{}")
    monkeypatch.setattr(sys, "argv", ["cli", "--range", "-1", "0", "--output", str(tmp_path)])

    def process(level, *_args):
        if level == 0:
            raise OSError("no space left")
        return {"files": {}}

    monkeypatch.setattr(contours, "process_level", process)
    with pytest.raises(OSError, match="no space left"):
        contours.main()
    assert index.read_text() == "{}"


def test_missing_contour_file_cannot_count_as_zero_bytes(contours, monkeypatch, tmp_path):
    monkeypatch.setattr(contours, "extract_contour", lambda *_args: MultiLineString())
    monkeypatch.setattr(contours, "export_geojson", lambda *_args: None)
    with pytest.raises(FileNotFoundError):
        contours.process_level(0, ([], [], []), tmp_path)


def test_present_day_is_a_valid_single_level(contours, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["cli", "--level", "0", "--output", str(tmp_path)])
    monkeypatch.setattr(contours, "process_level", lambda *_args: {"files": {}})
    contours.main()
    assert json.loads((tmp_path / "metadata.json").read_text())["levels"] == [0]
