"""PySWMM ships its own build of a SWMM fork: compare it with this repository's engine."""
from swmm_tools import isolated, report_differences, run_engine, run_pyswmm


def test_same_balances_and_summary_tables(library, demo):
    ours = isolated(run_engine, demo, demo.with_name("repo.rpt"), library)
    theirs = isolated(run_pyswmm, demo, demo.with_name("pyswmm.rpt"))
    assert report_differences(ours, theirs) == []
