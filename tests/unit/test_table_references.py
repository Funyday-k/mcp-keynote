"""Native formula source audits and geometry under row/column edits."""

import pytest

from keynote_mcp.utils.table_cells import validate_formula_positions
from keynote_mcp.utils.table_references import (
    adjusted,
    formula,
    interval,
    reshape,
    verify_adjustments,
)


def axis(op="insert_rows", index=3, count=1):
    return dict(op=op, index=index, count=count, name="Inputs")


@pytest.mark.parametrize(
    "op,start,end,expected",
    [
        (axis(), 2, 5, (2, 6)),
        (axis(), 3, 4, (4, 5)),
        (axis(), 1, 2, (1, 2)),
        (axis("delete_rows", 2, 2), 2, 3, None),
        (axis("delete_rows", 2, 2), 1, 3, (1, 1)),
        (axis("delete_rows", 2, 2), 3, 5, (2, 3)),
        (axis("delete_rows", 3, 2), 1, 6, (1, 4)),
        (axis("delete_columns", 2, 2), 6, 7, (4, 5)),
    ],
)
def test_interval(op, start, end, expected):
    assert interval(op, start, end) == expected


@pytest.mark.parametrize(
    "source,op,local,new",
    [
        ("=B2*C3+$C$5", axis(), True, "=B2*C4+$C$6"),
        ("=B2*C3+$C$5", axis(), False, "=B2*C3+$C$5"),
        ("=SUM(Inputs::C2:C5)+B3", axis(), False, "=SUM(Inputs::C2:C6)+B3"),
        (
            "=SUM(Inputs::C2:C5)+Other::D2",
            axis("delete_rows", 4),
            False,
            "=SUM(Inputs::C2:C4)+Other::D2",
        ),
        (
            "=Inputs::$Z3+Inputs::A$3",
            axis("insert_columns", 2, 2),
            False,
            "=Inputs::$AB3+Inputs::A$3",
        ),
        ("=SUM(C2:C3)", axis("delete_rows", 2), True, "=SUM(C2)"),
        ("=SUM(A2:D2)", axis("delete_columns", 2, 2), True, "=SUM(A2:B2)"),
        (
            "=SUM(Sales Data::B2:C4)",
            dict(axis(), name="Sales Data"),
            False,
            "=SUM(Sales Data::B2:C5)",
        ),
        ("=数据 表::C3", dict(axis(), name="数据 表"), False, "=数据 表::C4"),
    ],
)
def test_reference_movements(source, op, local, new):
    assert adjusted(source, op, local) == new


def sample():
    return dict(
        name="Inputs",
        rows=6,
        columns=5,
        merged_ranges=["A1:C1", "A2:A4"],
        formula_cells=[[2, 5], [5, 5]],
        protected_cells=[[2, 5], [5, 5]],
        cells=[["Item", None, None, None, None] for _ in range(6)],
    )


def test_merge_anchor_and_formula_guards_move_together():
    t = sample()
    op = axis()
    reshape(op, t)
    assert op["split_ranges"] == ["A2:A4"] and op["restore_ranges"] == ["A2:A5"]
    assert t["merged_ranges"] == ["A1:C1", "A2:A5"]
    assert t["formula_cells"] == t["protected_cells"] == [[2, 5], [6, 5]]
    t["rows"] = 7
    reshape(axis("insert_columns", 2), t)
    assert t["merged_ranges"] == ["A1:D1", "A2:A5"]
    assert t["formula_cells"] == [[2, 6], [6, 6]]


def test_deletion_of_whole_merge_and_singleton():
    t = sample()
    reshape(axis("delete_rows", 2, 3), t)
    assert t["merged_ranges"] == ["A1:C1"] and t["formula_cells"] == [[2, 5]]
    t = sample()
    reshape(axis("delete_rows", 3, 2), t)
    assert t["merged_ranges"] == ["A1:C1"]
    with pytest.raises(ValueError, match="orphan"):
        reshape(axis("delete_rows", 2), sample())


def test_only_inserted_formula_series_can_gain_native_fill():
    t = sample()
    t["protected_cells"] = t["formula_cells"] = [[2, 5], [3, 5]]
    reshape(axis(), t)
    assert t["fill_candidates"] == [[3, 5]]
    actual = dict(
        merged_ranges=t["merged_ranges"], formula_cells=[[2, 5], [3, 5], [4, 5]], formula_results=[]
    )
    validate_formula_positions(t, actual)
    with pytest.raises(ValueError, match="positions"):
        validate_formula_positions(t, dict(actual, formula_cells=[[2, 5], [3, 4], [4, 5]]))
    with pytest.raises(ValueError, match="positions"):
        validate_formula_positions(t, dict(actual, formula_cells=[[2, 5], [3, 5]]))


def test_broken_or_unverified_references_rejected():
    pair = {"from": "B2", "to": "B2", "page": 1, "name": "Totals", "local": False, "token": 98}
    step = dict(axis("delete_rows"), references=[pair])
    for data in [
        [],
        ["=Inputs::C3", "=#REF!"],
        ["=Inputs::C4", "=Inputs::C4"],
        ["=Inputs::C4", "=#REF!"],
    ]:
        with pytest.raises(ValueError):
            verify_adjustments([step], data)
    changes = verify_adjustments([step], ["=Inputs::C4", "=Inputs::C3"])
    assert changes[0]["after"] == "=Inputs::C3" and changes[0]["table"] == "Totals"


@pytest.mark.parametrize(
    "text",
    [
        "=Missing::A1",
        "=Inputs::Z3",
        "=Inputs::A3",
        "=SUM(Inputs::C1:C7)",
        "=Inputs::A1::B1",
        "=file:///tmp/name",
        "=B2",
        "=SUM(A1:B3)",
    ],
)
def test_invalid_qualified_targets(text):
    owner = dict(name="Totals", rows=4, columns=2, cells=[[None, None] for _ in range(4)])
    with pytest.raises(ValueError):
        formula(
            dict(row=2, column=2, formula=text, expected_formula=None), owner, [sample(), owner]
        )


def test_name_resolution_without_splitting_spaces_or_language():
    source = dict(sample(), name="输入 数据")
    owner = dict(name="Totals", rows=4, columns=2, cells=[[None, None] for _ in range(4)])
    op = dict(row=2, column=2, formula="=SUM(输入 数据::C2:C4)+$A$1", expected_formula=None)
    with pytest.raises(ValueError, match="ambiguous"):
        formula(op, owner, [source, source, owner])
    formula(op, owner, [source, owner])
    assert owner["formula_cells"] == [[2, 2]]
