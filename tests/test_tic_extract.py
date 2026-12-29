"""Tests for ingest/tic_extract.py on small hand-made in-network files."""

import gzip
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from tic_extract import extract, file_metadata, normalize_code  # noqa: E402

KEPT = {"1111111111": "050001", "2222222222": "050002"}
OTHER_NPI = "9999999999"


def price(rate: float, billing_class: str = "institutional") -> dict:
    return {"negotiated_type": "negotiated", "negotiated_rate": rate, "expiration_date": "9999-12-31",
            "service_code": ["22", "11"], "billing_class": billing_class, "setting": "outpatient"}


def sample() -> dict:
    """Two kept hospitals, one outside provider, our codes and others."""
    return {
        "reporting_entity_name": "Test Plan", "version": "2.0.0",
        "provider_references": [
            {"provider_group_id": 1, "network_name": ["N"],
             "provider_groups": [{"npi": [1111111111], "tin": {"type": "ein", "value": "111"}}]},
            {"provider_group_id": 2, "network_name": ["N"],
             "provider_groups": [{"npi": [OTHER_NPI], "tin": {"type": "ein", "value": "999"}}]},
            {"provider_group_id": 3, "network_name": ["N"],
             "provider_groups": [{"npi": [2222222222, int(OTHER_NPI)], "tin": {"type": "ein", "value": "222"}}]},
        ],
        "in_network": [
            {"negotiation_arrangement": "ffs", "billing_code_type": "MS-DRG", "billing_code": "0470",
             "negotiated_rates": [{"provider_references": [1, 2], "negotiated_prices": [price(30000.0)]}]},
            {"negotiation_arrangement": "ffs", "billing_code_type": "CPT", "billing_code": "70553",
             "negotiated_rates": [
                 {"provider_references": [3], "negotiated_prices": [price(900.0), price(120.0, "professional")]},
                 {"provider_references": [2], "negotiated_prices": [price(5.0)]}]},
            {"negotiation_arrangement": "ffs", "billing_code_type": "CPT", "billing_code": "99213",
             "negotiated_rates": [{"provider_references": [1], "negotiated_prices": [price(80.0)]}]},
            {"negotiation_arrangement": "ffs", "billing_code_type": "APR-DRG", "billing_code": "470",
             "negotiated_rates": [{"provider_references": [1], "negotiated_prices": [price(1.0)]}]},
        ],
    }


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, str]:
    body = json.dumps(sample()).encode()
    plain = tmp_path / "2026-12-01_1009-Test_in-network.json"
    zipped = tmp_path / "2026-12-01_1009-Test_in-network.json.gz"
    plain.write_bytes(body)
    zipped.write_bytes(gzip.compress(body))
    return str(plain), str(zipped)


def test_provider_references_resolve_to_hospitals(files: tuple[str, str]) -> None:
    frame, log = extract(files[1], "Test", KEPT)
    drg = frame[frame["billing_code"] == "470"]
    assert drg[["ccn", "npi", "tin", "provider_group_id"]].values.tolist() == [["050001", "1111111111", "111", "1"]]
    mri = frame[frame["billing_code"] == "70553"]
    assert set(mri["ccn"]) == {"050002"} and sorted(mri["negotiated_rate"]) == [120.0, 900.0]
    assert log.provider_groups_seen == 3 and log.provider_groups_kept == 2


def test_non_kept_npi_is_dropped(files: tuple[str, str]) -> None:
    frame, log = extract(files[1], "Test", KEPT)
    assert OTHER_NPI not in set(frame["npi"])
    assert 5.0 not in set(frame["negotiated_rate"])  # rate only for the outside provider's group
    assert log.negotiated_rates_seen_in_kept_items == 3 and log.negotiated_rates_kept == 2


def test_drg_with_leading_zeros_is_kept_and_other_codes_are_not(files: tuple[str, str]) -> None:
    frame, log = extract(files[1], "Test", KEPT)
    assert set(frame["billing_code"]) == {"470", "70553"}
    assert frame.loc[frame["billing_code"] == "470", "billing_code_raw"].tolist() == ["0470"]
    assert log.our_codes_other_type == {"APR-DRG:470": 1}  # same number, different DRG system
    assert normalize_code("MS-DRG", "00807") == ("MS-DRG", "807")
    assert normalize_code("HCPCS", "85025") == ("CPT", "85025")
    assert normalize_code("APR-DRG", "470") is None


def test_gzipped_and_plain_inputs_give_the_same_rows(files: tuple[str, str]) -> None:
    plain, _ = extract(files[0], "Test", KEPT)
    zipped, log = extract(files[1], "Test", KEPT)
    columns = ["ccn", "npi", "billing_code", "negotiated_rate", "billing_class"]
    pd.testing.assert_frame_equal(plain.drop(columns="source_file"), zipped.drop(columns="source_file"))
    assert len(zipped) == 3 and zipped[columns].notna().all().all()
    assert log.backend == "yajl2_c"


def test_metadata_and_columns(files: tuple[str, str]) -> None:
    frame, _ = extract(files[1], "Test", KEPT)
    row = frame.iloc[0]
    assert (row["insurer"], row["network_id"], row["file_date"]) == ("Test", "1009", "2026-12-01")
    assert row["service_code"] == "11,22" and row["expiration_date"] == "9999-12-31"
    assert file_metadata("https://x/y/2026-12-05_pl-gt-hr23-b039_Aetna.json.gz?sig=1")["network_id"] == "pl-gt-hr23"


def test_pass_one_stops_when_provider_references_end(tmp_path: Path) -> None:
    """Pass 1 must not depend on in_network being valid: it stops at the end of provider_references."""
    body = json.dumps(sample())
    head = body[: body.index('"in_network"')]
    broken = tmp_path / "2026-12-01_1-broken.json"
    broken.write_text(head + '"in_network": [ {"broken": ')
    from tic_extract import Log, c_backend, open_json, read_provider_references
    stream, _, _ = open_json(str(broken))
    groups = read_provider_references(stream, KEPT, Log(), c_backend())
    assert set(groups) == {1, 3}


@pytest.mark.parametrize("compression", ["deflated", "stored"])
def test_zip_input_gives_the_same_rows_as_plain(files: tuple[str, str], tmp_path: Path, compression: str) -> None:
    import zipfile

    # Kaiser publishes each in-network file as a one-member zip; it is streamed, never seeked.
    archive = tmp_path / f"2026-12-01_KFHP_NC-COMMERCIAL_in-network-rates_{compression}.zip"
    method = zipfile.ZIP_DEFLATED if compression == "deflated" else zipfile.ZIP_STORED
    with zipfile.ZipFile(archive, "w", compression=method) as zf:
        zf.writestr("in-network-rates.json", json.dumps(sample()))
    plain, _ = extract(files[0], "Test", KEPT)
    zipped, _ = extract(str(archive), "Test", KEPT)
    # File-name metadata (network id) differs between the two names; the rate rows must not.
    columns = ["ccn", "npi", "tin", "billing_code", "negotiated_rate", "billing_class", "setting"]
    pd.testing.assert_frame_equal(plain[columns], zipped[columns])
    assert len(zipped) == 3


def test_resuming_reader_continues_from_the_next_byte(monkeypatch) -> None:
    import io as _io

    from tic_extract import ResumingRaw

    data = bytes(range(256)) * 40
    calls = []

    class Flaky:
        def __init__(self, start: int, fail_at: int | None) -> None:
            self.body, self.pos, self.fail_at = _io.BytesIO(data[start:]), start, fail_at

        def read(self, n: int) -> bytes:
            if self.fail_at is not None and self.pos >= self.fail_at:
                raise ConnectionError("dropped")
            chunk = self.body.read(min(n, 500))
            self.pos += len(chunk)
            return chunk

        def close(self) -> None:
            pass

    def opener(url: str, start: int) -> Flaky:
        calls.append(start)
        return Flaky(start, 3000 if start == 0 else None)

    reader = _io.BufferedReader(ResumingRaw("http://x/f.json.gz", opener=opener))
    import tic_extract
    monkeypatch.setattr(tic_extract.time, "sleep", lambda s: None)  # no waiting in the test
    assert reader.read() == data and calls == [0, 3000]


def test_resume_refuses_a_server_that_ignores_range(monkeypatch) -> None:
    import tic_extract

    class Response:
        status = 200

        def close(self) -> None:
            pass

    monkeypatch.setattr(tic_extract.urllib.request, "urlopen", lambda *a, **k: Response())
    with pytest.raises(ConnectionError):
        tic_extract.open_url("http://x/f.json.gz", 100)


def test_invalid_utf8_in_a_name_is_repaired_and_rows_survive(tmp_path: Path) -> None:
    body = json.dumps(sample()).replace('"Test Plan"', '"Test Plan BAYxxN"').encode()
    body = body.replace(b"BAYxxN", b"BAY\xd3N")  # a Latin-1 byte, invalid as UTF-8
    path = tmp_path / "2026-12-01_KFHP_NC-COMMERCIAL_in-network-rates.json"
    path.write_bytes(body)
    rows, log = extract(str(path), "Test", KEPT)
    assert len(rows) == 3 and log.utf8_repaired


def test_raw_tab_inside_a_name_is_repaired_and_rows_survive(tmp_path: Path) -> None:
    body = json.dumps(sample(), indent="\t").replace('"Test Plan"', '"Test\tPlan"').encode()
    path = tmp_path / "2026-12-01_KPIC_NC-COMMERCIAL_in-network-rates.json"
    path.write_bytes(body)
    rows, log = extract(str(path), "Test", KEPT)
    assert len(rows) == 3 and log.utf8_repaired


def test_wait_for_disk_pauses_until_space_returns() -> None:
    from collections import namedtuple
    Usage = namedtuple("Usage", "free")
    free = iter([0.5e9, 0.8e9, 2e9])
    slept = []
    import tic_extract
    waited = tic_extract.wait_for_disk(min_free=int(1e9), poll=60, sleep=slept.append,
                                       usage=lambda _: Usage(next(free)))
    assert waited == 120 and slept == [60, 60]
