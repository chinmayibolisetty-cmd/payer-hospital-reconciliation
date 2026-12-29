"""Tests for the insurer parent and segment rules in ingest/hospital_insurers.py."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from hospital_insurers import parent_of, ranking, segment_of  # noqa: E402


@pytest.mark.parametrize("text,parent", [
    ("blue shield of california ppo", "Blue Shield of California"),
    ("blue cross of california", "Anthem Blue Cross (Elevance)"),
    ("bcbs - anthem", "Anthem Blue Cross (Elevance)"),
    ("blue cross - ca (anthem)", "Anthem Blue Cross (Elevance)"),
    ("blue cross - vt", "Blue Cross Blue Shield (out of state)"),
    ("blue cross blue shield", "Blue Cross Blue Shield (out of state)"),
    ("united united commercial|hmo", "UnitedHealthcare"),
    ("santa monica unite here health benefit trust fund", "other / unnamed"),
    ("healthnet", "Health Net (Centene)"),
    ("kaiser foundation health plan", "Kaiser Foundation Health Plan"),
    ("multiplan", "rental network (not an insurer)"),
    ("heritage provider network", "medical group / IPA (not an insurer)"),
    ("cigna open access plus", "Cigna"),
])
def test_parent_of(text: str, parent: str) -> None:
    assert parent_of(text) == parent


@pytest.mark.parametrize("text,lob,segment", [
    ("aetna ppo", "Commercial", "commercial"),
    ("aetna medicare ppo", "Commercial", "Medicare"),
    ("anthem mcal", "Commercial", "Medi-Cal"),
    ("blue shield epn", "Commercial", "exchange/individual"),
    ("tricare west", "Military/VA", "other"),
    ("cigna", None, "unclassified"),
])
def test_segment_of(text: str, lob: str | None, segment: str) -> None:
    assert segment_of(text, lob) == segment


def test_ranking_orders_by_commercial_cells() -> None:
    frame = pd.DataFrame({"ccn": ["1", "2", "1", "1"], "code": ["a", "a", "b", "a"],
                          "parent": ["X", "Y", "Y", "X"], "segment": ["commercial", "commercial", "commercial", "Medicare"]})
    table = ranking(frame)
    assert list(table["parent"].astype(str))[:2] == ["Y", "Y"] or list(table["parent"].astype(str))[0] == "Y"
    y = table[(table["parent"] == "Y") & (table["segment"] == "commercial")].iloc[0]
    assert (y["hospitals"], y["cells"], y["rows"]) == (2, 2, 2)


@pytest.mark.parametrize("text,bare", [
    ("blue cross mcs - all other plans", True),
    ("blue cross of ca", True),
    ("anthem blue cross ppo", False),          # named: not the bare rule
    ("blue cross out of state", False),        # out-of-state, not Anthem
    ("blue cross bluecard ppo", False),
    ("blue shield of california ppo", False),
])
def test_anthem_by_bare_blue_cross(text: str, bare: bool) -> None:
    """S10 flags rows that are Anthem only through a bare "Blue Cross"."""
    from hospital_insurers import anthem_by_bare_blue_cross
    assert anthem_by_bare_blue_cross(text) is bare


@pytest.mark.parametrize("text,mcs", [
    ("blue cross mcs - all other plans", True),
    ("bcbs - anthem commercial|mcs", True),
    ("blue cross anthem mcs (indx) all commercial plans", True),
    ("bc mcs", True),
    ("blue cross non-mcs", False),
    ("blue cross non mcs - all other plans", False),
    ("blue cross nonmcs all commercial plans", False),
    ("anthem non-mcs (ind1, ncx3) all commercial plans", False),
    ("anthem blue cross ppo", False),
])
def test_is_mcs(text: str, mcs: bool) -> None:
    """MCS lines are 'unclear' (S2 only); non-MCS lines are not."""
    from hospital_insurers import is_mcs
    assert is_mcs(text) is mcs


from hospital_insurers import leading_product, product_counts, product_of  # noqa: E402

ANTHEM, UHC = "Anthem Blue Cross (Elevance)", "UnitedHealthcare"


@pytest.mark.parametrize("text,parent,product", [
    ("united united commercial|hmo", UHC, "HMO"),
    ("united united commercial|options ppo", UHC, "PPO"),
    ("health net health net commercial|eppo", "Health Net (Centene)", "EPO"),
    ("aetna aetna hmoposppo", "Aetna (CVS Health)", "combined"),
    ("cigna cigna oa/oap hmo/pos", "Cigna", "combined"),
    ("cigna healthcare cigna open access plus", "Cigna", "open access"),
    ("aetna aetna all commercial plans", "Aetna (CVS Health)", "combined"),
    ("united united commercial|all other plans", UHC, "combined"),
    ("cigna cigna commercial|localplus", "Cigna", "unclear"),
    ("blue cross blue cross [220] blue cross ppo mcs", ANTHEM, "unclear"),
    ("blue cross blue cross [220] blue cross ppo non-mcs", ANTHEM, "PPO"),
])
def test_product_of(text: str, parent: str, product: str) -> None:
    assert product_of(text, parent) == product


def test_product_counts_and_leading_product() -> None:
    frame = pd.DataFrame({
        "ccn": ["050001", "050001", "050002", "050002", "050003", "050003"],
        "code": ["470", "470", "470", "807", "470", "807"],
        "parent": [UHC] * 5 + ["Molina"],
        "segment": ["commercial"] * 6,
        "name": ["uhc hmo", "uhc ppo", "uhc hmo", "uhc all commercial plans", "uhc ppo", "kaiser hmo"],
        "is_kaiser": [False] * 6,
    })
    counts = product_counts(frame)
    cells = counts.set_index("product")["cells"].to_dict()
    assert cells == {"HMO": 2, "PPO": 2, "combined": 1}
    assert leading_product(counts, UHC) == "PPO"  # tie on cells goes to PPO


def test_kaiser_counts_only_at_non_kaiser_hospitals() -> None:
    frame = pd.DataFrame({
        "ccn": ["050001", "050002", "050002"], "code": ["470", "470", "470"],
        "parent": ["Kaiser Foundation Health Plan", "Kaiser Foundation Health Plan", UHC],
        "segment": ["commercial"] * 3, "name": ["kaiser hmo", "kaiser hmo", "uhc hmo"],
        "is_kaiser": [True, False, True],  # 050001 is a Kaiser hospital; UHC rows there stay
    })
    counts = product_counts(frame).set_index("parent")["hospitals"].to_dict()
    assert counts == {"Kaiser Foundation Health Plan": 1, UHC: 1}
