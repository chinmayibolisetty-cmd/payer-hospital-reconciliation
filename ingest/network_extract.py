"""Network-level extraction for one representative insurer network (PLAN.md section 4A).

The representative is a network, which may be split over many files ("parts"). The rule:
  1. pass 1 (provider_references only) runs on every part, to find the parts that
     contain one of our kept hospital NPIs; pass 1 stops where provider_references ends;
  2. only matching parts are extracted (pass 2, ingest/tic_extract.py);
  3. a download cap of 150 GB compressed per insurer: if the matching parts exceed it,
     parts are taken in descending order of matched NPIs until the next part would pass
     the cap, and the insurer is reported as "partial coverage", with the parts and
     hospitals left out;
  4. identical rate rows found in several parts are kept once before pairing.

The networks (decided 2026-12-21, replacing "largest PPO network, then HMO"): for each insurer,
the product type with the most hospital-side commercial cells (ingest/hospital_insurers.py);
every California commercial network of that product is extracted, largest first, up to the
cap, and rates are de-duplicated across networks. The replication is the largest network of
the other of PPO and HMO and gets what is left of the cap. Blue Shield stays 1344 PPO and
Health Net stays "products combined" (its one California file).

Usage:
  python ingest/network_extract.py representatives
  python ingest/network_extract.py run [--insurers healthnet kaiser ...]   # screen, cap, extract (resumable)
  python ingest/network_extract.py screen --insurer anthem --network "CA PPO SELECT" [--limit N]
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tic_extract as te  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
AETNA_INVENTORY = ROOT / "data" / "interim" / "tic_inventory.parquet"  # Aetna's TOCs, read 2026-12-05
INVENTORY_DIR = ROOT / "data" / "interim" / "tic_inventory_insurers"
SCREEN_DIR = ROOT / "data" / "interim" / "tic_screen"
# Fixed before the tag (my decision 2026-12-21): at most 150 GB of compressed parts are
# extracted per insurer. Pass-1 reads are not counted against it (they stop early).
DOWNLOAD_CAP_BYTES = 150 * 10**9

# Columns that identify a rate row independently of the part it came from. provider_group_id
# is left out on purpose: group IDs are numbered within each file, so the same contract
# gets different IDs in different parts.
RATE_KEY = ["ccn", "npi", "tin", "tin_type", "billing_code", "code_type", "negotiation_arrangement",
            "negotiated_type", "negotiated_rate", "billing_class", "setting", "service_code",
            "billing_code_modifier", "expiration_date"]


def screen_part(source: str, kept: dict[str, str]) -> dict[str, Any]:
    """Pass 1 on one part: which kept NPIs (and hospitals) it references, and bytes read.

    A part that fails for invalid UTF-8 is read again with those bytes replaced (utf8_repaired).
    """
    try:
        return screen_part_once(source, kept, repair_utf8=False) | {"utf8_repaired": False}
    except Exception as error:
        if not te.invalid_utf8(error):
            raise
        return screen_part_once(source, kept, repair_utf8=True) | {"utf8_repaired": True}


def screen_part_once(source: str, kept: dict[str, str], repair_utf8: bool) -> dict[str, Any]:
    """Pass 1 on one part, optionally repairing invalid UTF-8."""
    backend = te.c_backend()
    log = te.Log(backend=backend.backend)
    start = time.monotonic()
    stream, compressed, unpacked = te.open_json(source, repair_utf8)
    with stream:
        groups = te.read_provider_references(stream, kept, log, backend)
    npis = sorted({p.npi for providers in groups.values() for p in providers})
    return {
        "source": source,
        "matched_npis": len(npis),
        "npis": ";".join(npis),
        "hospitals": ";".join(sorted({kept[n] for n in npis})),
        "provider_groups_seen": log.provider_groups_seen,
        "provider_groups_kept": log.provider_groups_kept,
        # A part whose references live in remote files cannot be screened by pass 1.
        "remote_references": log.provider_references_remote,
        "compressed_bytes_read": compressed.count,
        "json_bytes_read": unpacked.count,
        "seconds": round(time.monotonic() - start, 1),
    }


def choose_parts(screen: pd.DataFrame, cap_bytes: int = DOWNLOAD_CAP_BYTES) -> tuple[pd.DataFrame, dict]:
    """Matching parts to extract under the cap, and the coverage report.

    screen needs source, size_bytes, matched_npis and hospitals (';'-joined CCNs).
    Order: most matched NPIs first; ties go to the smaller file, then the name, so the
    choice is fixed in advance and does not depend on file order in the TOC (my decision
    2026-12-21). A part whose pass 1 met remote provider references it could not read counts
    as matching (my decision 2026-12-21), so it is never skipped silently; it is ranked by the
    NPIs pass 1 did find, and the report counts such parts.
    """
    remote = screen["remote_references"] > 0 if "remote_references" in screen else pd.Series(False, index=screen.index)
    matching = screen[(screen["matched_npis"] > 0) | remote].sort_values(
        ["matched_npis", "size_bytes", "source"], ascending=[False, True, True])
    total, chosen = 0, []
    for row in matching.itertuples(index=False):
        if total + row.size_bytes > cap_bytes:
            break
        chosen.append(row.source)
        total += row.size_bytes
    selected = matching[matching["source"].isin(chosen)]
    left = matching[~matching["source"].isin(chosen)]
    hospitals = lambda frame: {h for value in frame["hospitals"] for h in str(value).split(";") if h}  # noqa: E731
    report = {
        "parts": len(screen),
        "matching_parts": len(matching),
        "remote_reference_parts": int(remote.sum()),
        "matching_bytes": int(matching["size_bytes"].sum()),
        "selected_parts": len(selected),
        "selected_bytes": int(total),
        "status": "full coverage" if left.empty else "partial coverage",
        "parts_left_out": left["source"].tolist(),
        "hospitals_left_out": sorted(hospitals(left) - hospitals(selected)),
    }
    return selected, report


def dedupe_rates(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep one copy of rate rows that appear identically in several parts."""
    key = [c for c in RATE_KEY if c in frame.columns]
    return frame.drop_duplicates(subset=key, keep="first").reset_index(drop=True)


def candidate_parts(insurer: str) -> pd.DataFrame:
    """Every candidate part of an insurer: source, file_name, size_bytes, network_label, product.

    Aetna's files come from the earlier inventory (ingest/inventory_tic.py), labelled by its
    network_name; the others from ingest/inventory_insurers.py, whose product column is used.
    """
    if insurer == "aetna":
        inventory = pd.read_parquet(AETNA_INVENTORY)
        inventory = inventory[(inventory["insurer"] == "Aetna") & inventory["is_relevant"]
                              & ~inventory["network_name"].str.contains("dental", case=False, na=False)]
        # Aetna's TOC lists URLs with an empty host path ("healthsparq.com//prd/..."), which the
        # server refuses (HTTP 400); the inventory's HEAD step recorded the working URL.
        source = inventory["resolved_url"].fillna(inventory["file_url"])
        return pd.DataFrame({"source": source, "file_name": inventory["file_name"],
                             "size_bytes": inventory["size_bytes"], "network_label": inventory["network_name"],
                             "product": [network_product(n) for n in inventory["network_name"]]})
    inventory = pd.read_parquet(INVENTORY_DIR / f"{insurer}.parquet")
    inventory = inventory[inventory["scope"].str.startswith("candidate")]
    if insurer == "uhc":
        inventory = inventory.assign(product=uhc_products(inventory))
        inventory = inventory[inventory["product"] != "out"]
    if insurer == "kaiser":
        inventory = inventory.assign(network_label=[kaiser_network(n) for n in inventory["file_name"]])
        inventory = inventory.assign(product=[kaiser_product(n) for n in inventory["network_label"]])
    return inventory[["request_url", "file_name", "size_bytes", "network_label", "product"]].rename(
        columns={"request_url": "source"})


# UnitedHealthcare of California is UnitedHealthcare's California HMO licensee; its two TOCs
# ("UnitedHealthcare of California", "UHC of California", whose 9,985 plan entries are all
# "UHC-HMO-Gated-INN-Only") list only HMO plans, so every medical file in them is an HMO file
# ("all CA HMO files", my decision 2026-12-21). Behavioral (OBH) and physical-therapy (OHPH,
# OPH) vendor files are out, as other behavioral and non-medical files already are.
UHC_HMO_ENTITIES = {"UnitedHealthcare of California", "UHC of California"}
UHC_NOT_MEDICAL = re.compile(r"^(OBH|OHPH|OPH)\b|Optum-Physical-Health", re.I)


def uhc_products(inventory: pd.DataFrame) -> list[str]:
    """UnitedHealthcare product per file: HMO for the HMO licensee's files, 'out' for vendor files."""
    products = []
    for label, toc, product in zip(inventory["network_label"], inventory["toc_label"], inventory["product"]):
        if UHC_NOT_MEDICAL.search(str(label)):
            products.append("out")
        elif toc in UHC_HMO_ENTITIES:
            products.append("HMO")
        else:
            products.append(product)
    return products


# Kaiser writes the same network_name ("COMMERCIAL (HMO,DHMO)") into the files of different
# entities, including KPIC's PPO file, so its networks are named by entity and region from the
# file name, and the product comes from the plan names in each entity's TOC: Kaiser Foundation
# Health Plan (KFHP) lists HMO plans (62 HMO and 3 POS group plans per region), Kaiser Permanente
# Insurance Company (KPIC) only PPO plans; the self-funded plans (SF) name no product.
KAISER_PRODUCTS = {"KFHP": "HMO", "KPIC": "PPO", "SELF-FUNDED": "unclear"}


def kaiser_network(file_name: str) -> str:
    """Kaiser network label from the file name: '2026-12-01_KFHP_NC-COMMERCIAL_in-...' -> 'KFHP NC'."""
    match = re.match(r"^\d{4}-\d{2}-\d{2}_([A-Z-]+)_([A-Z]{2})-", file_name)
    return f"{match.group(1)} {match.group(2)}" if match else file_name


def kaiser_product(network: str) -> str:
    """Product of a Kaiser network by its entity (HMO, PPO or unclear)."""
    return KAISER_PRODUCTS.get(network.split(" ")[0], "unclear")


def network_product(network: str | None) -> str:
    """Product of an Aetna network name: "AHF HMO" -> HMO, "AHF OA MC" -> OAP (open access)."""
    text = str(network or "").upper()
    found = [p for p, pat in (("HMO", r"\bHMO\b"), ("PPO", r"\bPPO\b"), ("EPO", r"\bEPO\b"),
                              ("OAP", r"\bOA\b|OPEN ACCESS|MANAGED CHOICE")) if re.search(pat, text)]
    return found[0] if len(found) == 1 else "unclear"


# Hospital-side product names (ingest/hospital_insurers.py) and inventory product codes.
INVENTORY_PRODUCT = {"PPO": "PPO", "HMO": "HMO", "EPO": "EPO", "POS": "POS", "open access": "OAP"}


def product_networks(parts: pd.DataFrame, product: str) -> pd.DataFrame:
    """Networks of one product, largest first by total compressed size (ties: network label)."""
    code = INVENTORY_PRODUCT[product]
    sizes = (parts[(parts["product"] == code) & parts["size_bytes"].notna()]
             .groupby("network_label")["size_bytes"].agg(["size", "sum"]).reset_index()
             .rename(columns={"network_label": "network", "size": "parts", "sum": "bytes"}))
    return sizes.sort_values(["bytes", "network"], ascending=[False, True]).reset_index(drop=True)


def largest_network(parts: pd.DataFrame, product: str) -> dict[str, Any]:
    """Largest network of one product, with its parts and bytes."""
    networks = product_networks(parts, product)
    if networks.empty:
        return {"network": None, "parts": 0, "bytes": 0}
    top = networks.iloc[0]
    return {"network": top["network"], "parts": int(top["parts"]), "bytes": int(top["bytes"])}


def expected_plan(primary: pd.DataFrame, replication: dict[str, Any] | None,
                  cap_bytes: int = DOWNLOAD_CAP_BYTES) -> pd.DataFrame:
    """Expected extraction if every part matched: primary networks largest first, then the replication.

    A network is "full" if it fits in what is left of the cap, "partial" if it is cut, and
    "left out" once the cap is used up. Pass 1 later removes parts without kept NPIs.
    """
    rows = [dict(role="primary", **r) for r in primary.to_dict("records")]
    if replication and replication.get("network"):
        rows.append(dict(role="replication", **replication))
    left = cap_bytes
    for row in rows:
        row["extracted_bytes"] = min(row["bytes"], left)
        row["status"] = "full" if row["bytes"] <= left else ("partial" if left > 0 else "left out")
        left -= row["extracted_bytes"]
    return pd.DataFrame(rows)


def choose_across_networks(screens: list[pd.DataFrame], cap_bytes: int = DOWNLOAD_CAP_BYTES
                           ) -> tuple[pd.DataFrame, list[dict]]:
    """choose_parts on each network in turn (largest first, replication last) with what is left of the cap."""
    left, selected, reports = cap_bytes, [], []
    for screen in screens:
        chosen, report = choose_parts(screen, left)
        selected.append(chosen)
        reports.append(report)
        left -= report["selected_bytes"]
    return pd.concat(selected, ignore_index=True), reports


def pool_networks(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Rate rows of every extracted network of the primary product, identical rows kept once.

    Pairs (and the chance baseline, which shuffles these same rows) may use any of them.
    """
    return dedupe_rates(pd.concat(frames, ignore_index=True))


def drop_kaiser_hospitals(kept: dict[str, str], kaiser_ccns: set[str]) -> dict[str, str]:
    """Kept NPIs without Kaiser-owned hospitals: Kaiser's own rates there are never compared."""
    return {npi: ccn for npi, ccn in kept.items() if ccn not in kaiser_ccns}


def kaiser_ccns() -> set[str]:
    """CCNs of Kaiser-owned hospitals in the sample (hospital project's is_kaiser)."""
    hospitals = pd.read_parquet(ROOT / "data" / "from_hospital_project" / "analysis_hospitals.parquet",
                                columns=["ccn", "is_kaiser"])
    return set(hospitals.loc[hospitals["is_kaiser"].fillna(False).astype(bool), "ccn"].astype(str))


def network_parts(insurer: str, network: str) -> pd.DataFrame:
    """Candidate parts of one network, with sizes."""
    parts = candidate_parts(insurer)
    return parts[parts["network_label"] == network][["source", "file_name", "size_bytes"]]


# Insurer keys of the inventories, by hospital-side parent name.
INSURER_KEYS = {"UnitedHealthcare": "uhc", "Anthem Blue Cross (Elevance)": "anthem", "Aetna (CVS Health)": "aetna",
                "Cigna": "cigna", "Health Net (Centene)": "healthnet", "Blue Shield of California": "blueshield",
                "Kaiser Foundation Health Plan": "kaiser"}
# Fixed earlier, not chosen by the product rule (decided 2026-12-21).
FIXED = {"blueshield": ("PPO", "1344 (Blue Shield PPO, already extracted)"),
         "healthnet": ("combined", "healthnet-ca (one file, all California group products)")}


REPLICATION = {"PPO": "HMO", "HMO": "PPO"}


def representatives(counts: pd.DataFrame) -> pd.DataFrame:
    """Expected extraction per insurer: every network of the leading product, then the replication."""
    from hospital_insurers import leading_product  # noqa: PLC0415 (keeps the screen command light)

    frames = []
    for parent, key in INSURER_KEYS.items():
        if key in FIXED:
            product, network = FIXED[key]
            size = int(candidate_parts(key)["size_bytes"].sum()) if key == "healthnet" else 0
            if key == "healthnet":  # the inventory's label for its one combined file
                network = candidate_parts(key)["network_label"].iloc[0]
            frames.append(pd.DataFrame([{"insurer": key, "role": "primary (fixed)", "product": product,
                                         "network": network, "parts": 1 if size else 0, "bytes": size,
                                         "extracted_bytes": size, "status": "full" if size else "done"}]))
            continue
        parts = candidate_parts(key)
        product = leading_product(counts, parent)
        replication = REPLICATION.get(product)
        plan = expected_plan(product_networks(parts, product),
                             largest_network(parts, replication) if replication else None)
        plan["product"] = [product if role == "primary" else replication for role in plan["role"]]
        frames.append(plan.assign(insurer=key))
    columns = ["insurer", "role", "product", "network", "parts", "bytes", "extracted_bytes", "status"]
    return pd.concat(frames, ignore_index=True)[columns]


# ---------------------------------------------------------------- full run per insurer (resumable)

TIC_DIR = ROOT / "data" / "interim" / "tic"
RUN_WORKERS = 1  # one part at a time (my decision 2026-12-29: resource safety on a small laptop)


def kept_for(insurer: str) -> dict[str, str]:
    """Kept NPIs for an insurer (Kaiser: without Kaiser-owned hospitals)."""
    kept = te.load_kept_npis()
    return drop_kaiser_hospitals(kept, kaiser_ccns()) if insurer == "kaiser" else kept


def plan_networks(insurer: str) -> pd.DataFrame:
    """The insurer's networks in extraction order (primary largest first, then replication)."""
    counts = pd.read_csv(ROOT / "ingest" / "hospital_insurer_products.csv")
    table = representatives(counts)
    return table[table["insurer"] == insurer].reset_index(drop=True)


def safe_name(text: str) -> str:
    """A file-system-safe name."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")


def screen_one(args: tuple[str, str, str, int, dict]) -> dict:
    """Pass 1 on one part (for a worker process); failures are recorded, not raised."""
    source, file_name, network, size, kept = args
    te.wait_for_disk()
    try:
        result = screen_part(source, kept)
    except Exception as error:  # a part that cannot be read is reported, never skipped silently
        result = {"source": source, "matched_npis": 0, "npis": "", "hospitals": "", "remote_references": 0,
                  "error": f"{type(error).__name__}: {error}"[:300]}
    return result | {"file_name": file_name, "network": network, "size_bytes": size}


def screen_network(insurer: str, network: str, kept: dict[str, str]) -> pd.DataFrame:
    """Pass 1 on every part of a network, resuming from parts already screened."""
    from concurrent.futures import ProcessPoolExecutor

    path = SCREEN_DIR / insurer / f"{safe_name(network)}.parquet"
    done = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    if not done.empty and "error" in done:
        done = done[done["error"].isna()]  # failed parts are retried
    parts = network_parts(insurer, network)
    todo = parts[~parts["source"].isin(set(done.get("source", [])))]
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs = [(p.source, p.file_name, network, int(p.size_bytes), kept) for p in todo.itertuples(index=False)]
    rows = [done] if not done.empty else []
    with ProcessPoolExecutor(RUN_WORKERS) as pool:
        for n, result in enumerate(pool.map(screen_one, jobs), 1):
            rows.append(pd.DataFrame([result]))
            pd.concat(rows, ignore_index=True).to_parquet(path, index=False)  # checkpoint after every part
            print(f"[{insurer}] screened {network} {n}/{len(jobs)}: {result['file_name'][:60]} "
                  f"{result['matched_npis']} NPIs{' ERROR ' + result['error'] if result.get('error') else ''}",
                  flush=True)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def extract_one(args: tuple[str, str, str, dict, str]) -> dict:
    """Pass 1 + pass 2 on one selected part, saved as its own Parquet (for a worker process)."""
    source, file_name, insurer, kept, out = args
    te.wait_for_disk()
    try:
        frame, log = te.extract(source, insurer, kept)
        frame["source_url"] = source
        frame.to_parquet(out, index=False)
        return {"file_name": file_name, "rows": len(frame), "error": None}
    except Exception as error:
        return {"file_name": file_name, "rows": 0, "error": f"{type(error).__name__}: {error}"[:300]}


def run_insurer(insurer: str, cap_bytes: int = DOWNLOAD_CAP_BYTES) -> dict:
    """Screen every network, choose parts under the cap, extract them, pool primary and replication."""
    import json
    from concurrent.futures import ProcessPoolExecutor

    kept = kept_for(insurer)
    plan = plan_networks(insurer)
    plan = plan[plan["parts"] > 0]
    screens = []
    for row in plan.itertuples(index=False):
        screen = screen_network(insurer, row.network, kept)
        screens.append(screen.assign(role=row.role))
    selected, reports = choose_across_networks(screens, cap_bytes)
    errors = pd.concat(screens)["error"].notna().sum() if any("error" in s for s in screens) else 0
    part_dir = TIC_DIR / insurer
    part_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for part in selected.itertuples(index=False):
        out = part_dir / f"{safe_name(part.network)}__{safe_name(part.file_name)[:120]}.parquet"
        if not out.exists():
            jobs.append((part.source, part.file_name, insurer, kept, str(out)))
    with ProcessPoolExecutor(RUN_WORKERS) as pool:
        for n, result in enumerate(pool.map(extract_one, jobs), 1):
            print(f"[{insurer}] extracted {n}/{len(jobs)}: {result['file_name'][:60]} {result['rows']} rows"
                  f"{' ERROR ' + result['error'] if result['error'] else ''}", flush=True)
    pooled, missing = {}, {}
    for role in ("primary", "primary (fixed)", "replication"):
        names = selected.loc[selected["role"] == role]
        files = [part_dir / f"{safe_name(n)}__{safe_name(f)[:120]}.parquet"
                 for n, f in zip(names["network"], names["file_name"])]
        frames = [pd.read_parquet(f) for f in files if f.exists()]
        label = "replication" if role == "replication" else "primary"
        if len(files):
            missing[label] = missing.get(label, 0) + sum(not f.exists() for f in files)
        if frames:
            frame = pool_networks(frames)
            frame.to_parquet(TIC_DIR / f"{insurer}_{label}.parquet", index=False)
            pooled[label] = len(frame)
    report = {"insurer": insurer, "networks": [r | {"network": n} for r, n in zip(reports, plan["network"])],
              "screen_errors": int(errors), "pooled_rows": pooled,
              "parts_not_extracted": missing}  # selected parts whose extraction failed; incomplete if > 0
    (SCREEN_DIR / insurer / "run_report.json").write_text(json.dumps(report, indent=1, default=str))
    print(f"[{insurer}] done: {pooled}; screen errors {errors}; parts not extracted {missing}", flush=True)
    return report


def main(argv: list[str] | None = None) -> None:
    """Pass-1 screen of a network's parts (smallest first with --limit); writes a Parquet."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["screen", "representatives", "run"])
    parser.add_argument("--insurers", nargs="*", default=["healthnet", "kaiser", "cigna", "aetna", "uhc", "anthem"])
    parser.add_argument("--insurer")
    parser.add_argument("--network")
    parser.add_argument("--limit", type=int, help="screen only the N smallest parts (a test)")
    args = parser.parse_args(argv)
    if args.command == "representatives":
        counts = pd.read_csv(ROOT / "ingest" / "hospital_insurer_products.csv")
        table = representatives(counts)
        table["GB"] = (table["bytes"] / 1e9).round(3)
        table["extracted GB"] = (table["extracted_bytes"] / 1e9).round(3)
        print(table.drop(columns=["bytes", "extracted_bytes"]).to_string(index=False))
        return
    if args.command == "run":
        for insurer in args.insurers:
            run_insurer(insurer)
        return
    if not (args.insurer and args.network):
        parser.error("screen needs --insurer and --network")
    parts = network_parts(args.insurer, args.network).sort_values("size_bytes")
    if args.limit:
        parts = parts.head(args.limit)
    kept = te.load_kept_npis()
    if args.insurer == "kaiser":
        kept = drop_kaiser_hospitals(kept, kaiser_ccns())
    rows = []
    for part in parts.itertuples(index=False):
        result = screen_part(part.source, kept) | {"file_name": part.file_name, "size_bytes": part.size_bytes}
        rows.append(result)
        print(f"{part.file_name}: {result['matched_npis']} kept NPIs, {len(result['hospitals'].split(';')) if result['hospitals'] else 0} "
              f"hospitals, {result['provider_groups_seen']} groups, remote refs {result['remote_references']}, "
              f"read {result['compressed_bytes_read'] / 1e6:.1f} of {part.size_bytes / 1e6:.1f} MB in {result['seconds']} s", flush=True)
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)
    out = SCREEN_DIR / f"{args.insurer}_{args.network.replace(' ', '_')}{'_test' if args.limit else ''}.parquet"
    pd.DataFrame(rows).to_parquet(out, index=False)
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
