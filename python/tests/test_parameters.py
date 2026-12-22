"""Changing parameters: through the input file (swmm-api) and in memory (PySWMM)."""
import pytest

from swmm_tools import (isolated, modify_inp, peak_outfall_flow, report_differences,
                        run_pyswmm, runoff_depth)


def test_rewriting_the_input_does_not_change_results(demo):
    rewritten = modify_inp(demo, demo.with_name("rewritten.inp"), {})
    assert report_differences(isolated(run_pyswmm, demo), isolated(run_pyswmm, rewritten),
                              rel=0, abs_=0) == []


@pytest.mark.parametrize("section, attribute, result, direction", [
    ("SUBCATCHMENTS", "imperviousness", runoff_depth, +1),
    ("SUBCATCHMENTS", "width", peak_outfall_flow, +1),
    ("CONDUITS", "roughness", peak_outfall_flow, -1),
])
def test_parameter_has_expected_effect(demo, section, attribute, result, direction):
    changed = modify_inp(demo, demo.with_name("changed.inp"), {(section, attribute): 1.3})
    before = result(isolated(run_pyswmm, demo))
    after = result(isolated(run_pyswmm, changed))
    assert (after - before) * direction > 0


def compare_memory_with_file(demo, in_file, in_memory):
    changed = modify_inp(demo, demo.with_name("file.inp"), {("SUBCATCHMENTS", in_file): 1.3})
    from_file = isolated(run_pyswmm, changed)
    from_memory = isolated(run_pyswmm, demo, demo.with_name("memory.rpt"), {in_memory: 1.3})
    assert report_differences(from_file, from_memory) == []


@pytest.mark.parametrize("attribute", ["width", "slope", "area"])
def test_memory_change_equals_file_change(demo, attribute):
    compare_memory_with_file(demo, attribute, attribute)


@pytest.mark.xfail(strict=True, reason="swmm-toolkit ignores percent_impervious without an error; "
                                       "if this passes, the limitation is fixed: update the docs")
def test_memory_change_of_imperviousness(demo):
    compare_memory_with_file(demo, "imperviousness", "percent_impervious")


def test_external_files_are_found_from_another_folder(external_model, tmp_path):
    copy = modify_inp(external_model, tmp_path / "copy.inp", {})
    assert report_differences(isolated(run_pyswmm, external_model),
                              isolated(run_pyswmm, copy), rel=0, abs_=0) == []


def test_unknown_section_is_an_error(demo):
    with pytest.raises(KeyError):
        modify_inp(demo, demo.with_name("x.inp"), {("SUBCATCHMENT", "width"): 1.2})
