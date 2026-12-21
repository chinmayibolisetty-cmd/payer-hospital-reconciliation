"""Check every NPI linked to the 200 primary-model hospitals against NPPES.

NPPES is the CMS registry of NPIs. The hospital project's NPI lists mix hospitals with
clinics, physician groups, other units and other organizations' hospitals. An NPI is kept
only if it passes three rules:

1. Type: NPPES says it is an organization whose primary taxonomy is a hospital.
2. State: its practice address is in California.
3. Ownership: it belongs to the linked hospital (see decide_ownership).

Unclear cases are kept only if ingest/npi_decisions.csv (in git) says keep. Every run
writes data/interim/npi_review.csv as a working copy of the cases with suggestions and
the decisions so far; decisions are read only from npi_decisions.csv.

Responses are cached in data/cache/nppes/, one JSON file per NPI, and a cached NPI is
never requested again. Delete a cache file to refresh it.

Usage: python ingest/validate_npis.py
Needs the exports from ingest/export_from_hospital_project.py.
"""

import json
import math
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd
from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache" / "nppes"
# Data files, relative to the data folder.
EXPORTS = Path("from_hospital_project")
CACHE = Path("cache") / "nppes"
OUT_FILE = Path("interim") / "npi_validated.parquet"
REVIEW_FILE = Path("interim") / "npi_review.csv"
# Suggested decisions, judged one NPI at a time from NPPES, state and hospital file names.
# They only pre-fill the review file; no code keeps an NPI because of them.
SUGGESTIONS_FILE = Path(__file__).with_name("npi_suggestions.csv")
# My decision on every NPI that went to review, with a reason. The only source of decisions.
DECISIONS_FILE = Path(__file__).with_name("npi_decisions.csv")

API_URL = "https://npiregistry.cms.hhs.gov/api/?version=2.1&number={npi}"
SECONDS_BETWEEN_REQUESTS = 0.3
MAX_ATTEMPTS = 4

ORGANIZATION = "NPI-2"  # NPI-1 is an individual person.
# 282N general acute care (including critical access and children's), 283X
# rehabilitation hospital, 284 special hospital. Leaves out psychiatric (283Q) and
# long-term care (282E) hospitals and hospital units (273), which are not the acute care
# hospital whose prices we compare.
HOSPITAL_TAXONOMIES = ("282N", "283X", "284")

HOSPITAL_STATE = "CA"
DECISIONS = ("keep", "reject")

EXPECTED_HOSPITALS = 200

# Lowest token-set similarity (0-1) that counts as the same name. Token-set similarity
# ignores word order and extra words, so what is left to tolerate is spelling: 0.85 allows
# about 3 different letters in 20 ("PERMANETE" for "PERMANENTE") but not a different word.
# Set before any insurer data was seen.
NAME_THRESHOLD = 0.85
REVIEW_KM = 3.0  # Near enough to be one of the hospital's sites, but not proof of it.

# Federal facilities are found by name only (organization name or other names). "VA" must
# be its own word or start a known abbreviation. A bare "NAVY" is not enough: a
# non-federal hospital has an NPI named for its Navy resource-sharing program.
FEDERAL_NAME = re.compile(
    r"\bVETE?RANS?\b|\bVA\b|\bVA(?:MC|HCS|CCHCS)\b|\bDEFENSE (?:FINANCE|HEALTH)\b"
    r"|\bDEP(?:T|ARTMENT)\.? OF (?:THE )?(?:DEFENSE|ARMY|NAVY|AIR FORCE)\b"
    r"|\bNAVAL (?:HOSPITAL|MEDICAL|HEALTH)|\bARMY (?:HOSPITAL|MEDICAL|COMMUNITY)"
    r"|\bAIR FORCE\b|\bMILITARY\b|\bINDIAN HEALTH SERVICE\b|\bBUREAU OF PRISONS\b"
)

# Words that say what a hospital is, not which one. Dropped before comparing names, or
# "X MEDICAL CENTER" and "Y MEDICAL CENTER" would look alike.
GENERIC_WORDS = frozenset(
    "THE OF AND AT FOR A INC LLC LP CORP CORPORATION HOSPITAL HOSPITALS MEDICAL CENTER"
    " HEALTH HEALTHCARE CARE SYSTEM FOUNDATION COMMUNITY REGIONAL CAMPUS CLINIC CLINICS".split()
)
ABBREVIATIONS = {"ST": "SAINT", "CTR": "CENTER", "MED": "MEDICAL", "HOSP": "HOSPITAL"}
DIRECTIONS = frozenset({"NORTH", "SOUTH", "EAST", "WEST", "N", "S", "E", "W"})

def sample_query(exports: Path) -> str:
    """The hospital project's primary model 6.1 sample.

    Acute care hospitals with a comparable commercial rate for a quality-model service, a
    star rating, beds and county income.
    """
    return f"""
        select distinct h.ccn
        from read_parquet('{exports}/analysis_hospitals.parquet') as h
        join read_parquet('{exports}/int_facility_ccn.parquet') as l
            on l.ccn = h.ccn and l.is_usable
        join read_parquet('{exports}/stg_prices.parquet') as p using (price_list_id)
        where h.hospital_type = 'Acute Care Hospitals'
          and h.has_rating and h.beds > 0 and h.county_income is not null
          and p.in_quality_model and p.is_comparable_dollar
          and p.line_of_business in ('Commercial', 'Exchange/individual')
    """


def links_query(exports: Path) -> str:
    """One row per hospital and NPI. An NPI found in several sources lists all of them."""
    return f"""
        with sample as ({sample_query(exports)}),
        facilities as (
            select l.ccn, f.npi_published, f.npi_directory
            from read_parquet('{exports}/int_facility_ccn.parquet') as l
            join read_parquet('{exports}/stg_facilities.parquet') as f using (facility_id)
            where l.is_usable
        ),
        links as (
            select ccn, unnest(npi_published) as npi, 'hospital file' as source from facilities
            union
            select ccn, unnest(npi_directory), 'Trilliant' from facilities
            union
            select ccn, npi, 'state'
            from read_parquet('{exports}/state_ccn_npi_pairs.parquet')
        )
        select ccn, trim(npi) as npi, string_agg(distinct source, '; ' order by source) as source
        from links
        join sample using (ccn)
        group by 1, 2
        order by 1, 2
    """


def keep_npi(enumeration_type: str | None, taxonomy_code: str | None) -> bool:
    """True for an organization whose primary taxonomy is a hospital type we compare."""
    return enumeration_type == ORGANIZATION and (taxonomy_code or "").startswith(
        HOSPITAL_TAXONOMIES
    )


def request_json(url: str) -> dict:
    """GET a URL as JSON, waiting longer after each busy or failed response."""
    request = urllib.request.Request(url, headers={"User-Agent": "npi-validation/1.0"})
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError) as error:
            code = getattr(error, "code", None)
            # Other 4xx codes will not change on a retry.
            permanent = code is not None and code < 500 and code != 429
            if permanent or attempt == MAX_ATTEMPTS:
                raise
            time.sleep(5 * 2**attempt)
    raise AssertionError("unreachable")


def fetch_npi(
    npi: str,
    cache_dir: Path = CACHE_DIR,
    get: Callable[[str], dict] = request_json,
    delay: float = SECONDS_BETWEEN_REQUESTS,
) -> dict:
    """Return the NPPES response for one NPI, from the cache if it is there."""
    path = cache_dir / f"{npi}.json"
    if path.exists():
        return json.loads(path.read_text())
    response = get(API_URL.format(npi=npi))
    # NPPES reports errors with HTTP 200, so check the body before caching it.
    if "results" not in response:
        raise ValueError(f"NPPES error for {npi}: {response}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    # Write then rename, so an interrupted run never leaves half a cache file.
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(response))
    partial.rename(path)
    time.sleep(delay)
    return response


def parse_response(npi: str, response: dict) -> dict:
    """Pull the fields we keep out of one NPPES response.

    An NPI that NPPES does not return (deactivated or never issued) gets empty fields,
    so the type rule fails it. Individuals' names and addresses are not stored.
    """
    record = next((r for r in response["results"] if str(r["number"]) == npi), {})
    basic = record.get("basic", {})
    primary = next((t for t in record.get("taxonomies", []) if t.get("primary")), {})
    location = next(
        (a for a in record.get("addresses", []) if a.get("address_purpose") == "LOCATION"), {}
    )
    enumeration_type = record.get("enumeration_type")
    is_organization = enumeration_type == ORGANIZATION
    other_names = [o.get("organization_name") for o in record.get("other_names", [])]
    return {
        "npi": npi,
        "enumeration_type": enumeration_type,
        "org_name": basic.get("organization_name"),
        "other_names": "; ".join(n for n in other_names if n) or None,
        "taxonomy_code": primary.get("code"),
        "taxonomy_description": primary.get("desc"),
        "address": location.get("address_1") if is_organization else None,
        "city": location.get("city") if is_organization else None,
        "zip5": (location.get("postal_code") or "")[:5] or None if is_organization else None,
        "state": location.get("state"),
        "in_nppes": bool(record),
        "type_ok": keep_npi(enumeration_type, primary.get("code")),
    }


# --- Ownership ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """A street address, with coordinates when known."""

    address: str
    zip5: str
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True)
class Hospital:
    """What we know about a hospital without using Trilliant's directory match.

    The directory's names and addresses are left out on purpose: they come from the same
    match that attached the wrong NPIs, so they would confirm its mistakes.
    """

    name: str  # CMS name
    location_names: tuple[str, ...] = ()  # location names in the hospital's own file
    owner_names: tuple[str, ...] = ()  # legal owner in its own file, and health system
    cities: tuple[str, ...] = ()
    sites: tuple[Site, ...] = field(default=())


def words(name: str) -> set[str]:
    """Words of a name, uppercase, without punctuation or generic hospital words."""
    cleaned = re.sub(r"[^A-Z0-9 ]", " ", name.upper().replace("'", ""))
    expanded = {ABBREVIATIONS.get(w, w) for w in cleaned.split()}
    return expanded - GENERIC_WORDS


def name_similarity(left: Iterable[str], right: Iterable[str]) -> float:
    """Token-set similarity from 0 to 1. Empty names never match."""
    left_text, right_text = " ".join(sorted(left)), " ".join(sorted(right))
    if not left_text or not right_text:
        return 0.0
    return fuzz.token_set_ratio(left_text, right_text) / 100


def best_name_score(
    npi_names: Iterable[str], hospital: Hospital, include_owners: bool = True
) -> float:
    """Best similarity between any NPPES name and any of the hospital's names.

    A shared place name is not evidence of ownership: "WOODLAND HILLS MEDICAL CLINIC" is
    not Kaiser Woodland Hills. So if the CMS name has a word beyond its city, city words
    are ignored on both sides. Hospitals named only for their city ("OROVILLE HOSPITAL")
    are compared on the full name.
    """
    place = DIRECTIONS.union(*(words(c) for c in hospital.cities))
    ignore = place if words(hospital.name) - place else frozenset()
    names = (hospital.name, *hospital.location_names)
    if include_owners:
        names += hospital.owner_names
    return max(
        (name_similarity(words(n) - ignore, words(h) - ignore) for n in npi_names for h in names),
        default=0.0,
    )


def is_federal(npi_names: Iterable[str]) -> bool:
    """True if any NPPES name indicates Veterans Affairs or another federal facility."""
    return any(FEDERAL_NAME.search(n.upper()) for n in npi_names)


def street_number(address: str) -> str | None:
    """Leading house number of a street address."""
    match = re.match(r"\s*(\d+)", address or "")
    return match.group(1) if match else None


def address_key(address: str, zip5: str) -> tuple[str, str, str] | None:
    """House number, first street word and ZIP: enough to look up coordinates safely."""
    number = street_number(address)
    street = [w for w in re.findall(r"[A-Z0-9]+", (address or "").upper())[1:] if w not in DIRECTIONS]
    return (number, street[0], zip5) if number and street and zip5 else None


def kilometers(a: Site, b: Site) -> float | None:
    """Great-circle distance, or None when either site has no coordinates."""
    if None in (a.latitude, a.longitude, b.latitude, b.longitude):
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (a.latitude, a.longitude, b.latitude, b.longitude))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def nearest_km(site: Site, hospital: Hospital) -> float | None:
    """Distance to the hospital's nearest site with coordinates."""
    distances = [d for s in hospital.sites if (d := kilometers(site, s)) is not None]
    return min(distances, default=None)


def same_address(site: Site, hospital: Hospital) -> bool:
    """True if any hospital site has the same ZIP and house number."""
    number = street_number(site.address)
    return number is not None and any(
        site.zip5 == s.zip5 and number == street_number(s.address) for s in hospital.sites
    )


def excluded_everywhere(npi_names: list[str], state: str | None) -> str | None:
    """Reason an NPI can belong to no sample hospital, or None.

    The state rule catches namesakes: St. John's Regional Medical Center in Joplin,
    Missouri, was linked to the hospital of that name in Oxnard. A missing state only
    happens when NPPES has no record, which the type rule already fails.
    """
    if is_federal(npi_names):
        return "federal facility"
    if isinstance(state, str) and state != HOSPITAL_STATE:
        return "practice address outside California"
    return None


def decide_ownership(
    source: str, npi_names: list[str], state: str | None, site: Site, hospital: Hospital
) -> tuple[bool, str]:
    """Whether an NPI linked to one hospital is that hospital's, and why.

    Order matters: federal and out-of-state NPIs are excluded whatever the source, and
    the hospital's own file and the state files are trusted without a name check. Sharing
    an address is not enough: physician groups and contractors register there too.
    """
    if reason := excluded_everywhere(npi_names, state):
        return False, reason
    if source != "Trilliant":
        return True, "own file or state file"
    if best_name_score(npi_names, hospital) >= NAME_THRESHOLD:
        return True, "name match"
    if same_address(site, hospital):
        return False, "review: name differs, same address"
    distance = nearest_km(site, hospital)
    if distance is None:
        return False, "review: name differs, distance unknown"
    if distance <= REVIEW_KM:
        return False, "review: name differs, within 3 km"
    return False, "name differs, over 3 km away"


def assign_shared(
    npi_names: list[str], state: str | None, hospitals: dict[str, Hospital]
) -> dict[str, tuple[bool, str]]:
    """Give an NPI linked to several hospitals to the one whose name matches its owner.

    Only the hospitals' own names count, not legal owners or systems, which sister
    hospitals share. No match, or more than one, drops the NPI from every hospital.
    """
    if reason := excluded_everywhere(npi_names, state):
        return {ccn: (False, reason) for ccn in hospitals}
    matches = [
        ccn for ccn, hospital in hospitals.items()
        if best_name_score(npi_names, hospital, include_owners=False) >= NAME_THRESHOLD
    ]
    if len(matches) != 1:
        reason = "several names match" if matches else "no name matches"
        return {ccn: (False, f"shared: {reason}") for ccn in hospitals}
    return {
        ccn: (True, "shared: name match") if ccn == matches[0] else (False, "shared: other hospital's")
        for ccn in hospitals
    }


def load_coordinates(
    con: duckdb.DuckDBPyConnection, exports: Path
) -> dict[tuple[str, str, str], tuple[float, float]]:
    """Coordinates by address, from the state facility listing."""
    rows = con.execute(
        f"""select address, left(zip_code, 5), latitude, longitude
            from read_parquet('{exports}/state_facility_sites.parquet')
            where latitude is not null order by state_facility_id"""
    ).fetchall()
    found: dict[tuple[str, str, str], tuple[float, float]] = {}
    for address, zip5, latitude, longitude in rows:
        if key := address_key(address, zip5):
            found.setdefault(key, (latitude, longitude))
    return found


def locate(address: str, zip5: str, coordinates: dict) -> Site:
    """A Site, with coordinates if the state listing has a facility at that address."""
    latitude, longitude = coordinates.get(address_key(address, zip5), (None, None))
    return Site(address or "", zip5 or "", latitude, longitude)


def load_hospitals(
    con: duckdb.DuckDBPyConnection, coordinates: dict, exports: Path
) -> dict[str, Hospital]:
    """Names and sites of each sample hospital.

    Sites are the acute care hospital records with its CCN in the state listing
    (including campuses) and the addresses in the hospital's own price files.
    """
    rows = con.execute(
        f"""
        with own as (
            select l.ccn,
                   list(distinct f.location_name) filter (f.location_name is not null) as locations,
                   list(distinct f.hospital_name) filter (f.hospital_name is not null) as owners,
                   list(distinct f.published_address)
                       filter (f.published_address is not null) as addresses
            from read_parquet('{exports}/int_facility_ccn.parquet') as l
            join read_parquet('{exports}/stg_facilities.parquet') as f using (facility_id)
            where l.is_usable group by 1
        ),
        state_sites as (
            select ccn, list(distinct city) filter (city is not null) as cities,
                   list((address, left(zip_code, 5), latitude, longitude)) as sites
            from read_parquet('{exports}/state_facility_sites.parquet')
            where facility_type = 'GENERAL ACUTE CARE HOSPITAL' group by 1
        )
        select ccn, h.hospital_name, h.health_sys_name, own.locations, own.owners,
               own.addresses, state_sites.cities, state_sites.sites
        from ({sample_query(exports)}) as s
        join read_parquet('{exports}/analysis_hospitals.parquet') as h using (ccn)
        left join own using (ccn)
        left join state_sites using (ccn)
        """
    ).fetchall()
    hospitals = {}
    for ccn, name, system, locations, owners, addresses, cities, state_sites in rows:
        published = [
            locate(a, m.group(1), coordinates)
            for a in addresses or [] if (m := re.search(r"(\d{5})(?:-\d{4})?\s*$", a))
        ]
        # "Street, City, CA 90000": the city is the part before the state.
        published_cities = [p[-2].strip() for a in addresses or [] if len(p := a.split(",")) >= 3]
        hospitals[ccn] = Hospital(
            name=name,
            location_names=tuple(n for text in locations or [] for n in text.split("; ")),
            owner_names=tuple(owners or []) + ((system,) if system else ()),
            cities=tuple(cities or []) + tuple(published_cities),
            sites=tuple(Site(*s) for s in state_sites or []) + tuple(published),
        )
    return hospitals


def add_ownership(
    links: pd.DataFrame,
    hospitals: dict[str, Hospital],
    coordinates: dict,
    decisions_made: dict[tuple[str, str], str] | None = None,
) -> pd.DataFrame:
    """Add ownership, name score, distance and the final keep_flag to every link.

    decisions_made holds my_decision by (ccn, npi). It counts only for links in review.
    """
    decisions_made = decisions_made or {}
    results = []
    for _, group in links.groupby("npi", sort=False):
        first = group.iloc[0]
        npi_names = [n for n in (first["org_name"], first["other_names"]) if isinstance(n, str)]
        npi_names = [part for n in npi_names for part in n.split("; ")]
        address = first["address"] if isinstance(first["address"], str) else ""
        site = locate(address, first["zip5"] if isinstance(first["zip5"], str) else "", coordinates)
        if len(group) > 1:
            decisions = assign_shared(npi_names, first["state"], {c: hospitals[c] for c in group["ccn"]})
        else:
            row = group.iloc[0]
            decisions = {
                row["ccn"]: decide_ownership(
                    row["source"], npi_names, row["state"], site, hospitals[row["ccn"]]
                )
            }
        for index, row in group.iterrows():
            owned, reason = decisions[row["ccn"]]
            hospital = hospitals[row["ccn"]]
            results.append({
                "index": index, "owned": owned, "ownership_reason": reason,
                "name_score": best_name_score(npi_names, hospital),
                "distance_km": nearest_km(site, hospital),
            })
    out = links.join(pd.DataFrame(results).set_index("index"))
    in_review = out["type_ok"] & out["ownership_reason"].str.startswith("review")
    out["my_decision"] = [
        decisions_made.get((ccn, npi), "") if review else ""
        for ccn, npi, review in zip(out["ccn"], out["npi"], in_review)
    ]
    out["keep_flag"] = out["type_ok"] & (out["owned"] | (out["my_decision"] == "keep"))
    return out


def load_decisions(path: Path = DECISIONS_FILE) -> dict[tuple[str, str], str]:
    """my_decision by (ccn, npi). Every row must say keep or reject, once."""
    rows = pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna("")
    values = rows["my_decision"].str.strip().str.lower()
    if bad := sorted(set(values) - set(DECISIONS)):
        raise ValueError(f"{path.name}: my_decision must be keep or reject, not {bad}")
    # Spreadsheets drop the CCN's leading zero.
    keys = list(zip(rows["ccn"].str.zfill(6), rows["npi"].str.strip()))
    if len(set(keys)) != len(keys):
        raise ValueError(f"{path.name}: an NPI is decided more than once for one hospital")
    return dict(zip(keys, values))


def check_working_copy(path: Path, decisions: dict[tuple[str, str], str]) -> None:
    """Refuse to overwrite decisions typed into the working copy but not saved.

    The working copy is rewritten on every run, so a decision that exists only there
    would be lost.
    """
    if not path.exists():
        return
    rows = pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna("")
    typed = {
        (ccn.zfill(6), npi): value.strip().lower()
        for ccn, npi, value in zip(rows["ccn"], rows["npi"], rows.get("my_decision", []))
        if value.strip()
    }
    if unsaved := {k: v for k, v in typed.items() if decisions.get(k) != v}:
        raise ValueError(
            f"{path.name} has decisions that are not in {DECISIONS_FILE.name}: {unsaved}."
            " Copy them there (with a reason), then rerun."
        )


def review_rows(
    validated: pd.DataFrame, hospitals: dict[str, Hospital], suggestions: pd.DataFrame
) -> pd.DataFrame:
    """Hospital-type NPIs whose ownership a person has to decide, with suggestions."""
    rows = validated[
        validated["type_ok"] & validated["ownership_reason"].str.startswith("review")
    ].copy()
    rows["hospital"] = [hospitals[c].name for c in rows["ccn"]]
    rows["address"] = rows["address"] + ", " + rows["city"] + " " + rows["zip5"]
    rows["distance_km"] = rows["distance_km"].round(2)
    rows["reason"] = rows["ownership_reason"].str.removeprefix("review: ")
    rows = rows.rename(columns={"org_name": "nppes_name"}).merge(
        suggestions, on="npi", how="left", validate="many_to_one"
    )
    rows["suggested_decision"] = rows["suggested_decision"].fillna("unsure")
    rows["suggestion_reason"] = rows["suggestion_reason"].fillna("Not looked at yet")
    columns = [
        "ccn", "hospital", "npi", "nppes_name", "address", "distance_km", "reason",
        "suggested_decision", "suggestion_reason", "my_decision",
    ]
    return rows[columns].sort_values(["suggested_decision", "ccn", "npi"])


def load_links(exports: Path) -> pd.DataFrame:
    """Every hospital-NPI link for the sample, after checking the sample is complete."""
    with duckdb.connect() as con:
        n_hospitals = con.execute(f"select count(*) from ({sample_query(exports)})").fetchone()[0]
        if n_hospitals != EXPECTED_HOSPITALS:
            raise ValueError(f"Expected {EXPECTED_HOSPITALS} hospitals, found {n_hospitals}")
        return con.execute(links_query(exports)).df()


def main(
    data_dir: Path = DATA_DIR,
    get: Callable[[str], dict] = request_json,
    delay: float = SECONDS_BETWEEN_REQUESTS,
    decisions_file: Path = DECISIONS_FILE,
) -> pd.DataFrame:
    """Look up every linked NPI, apply the rules and decisions, save and return the result."""
    exports, review_file = data_dir / EXPORTS, data_dir / REVIEW_FILE
    decisions = load_decisions(decisions_file)
    check_working_copy(review_file, decisions)
    links = load_links(exports)
    npis = sorted(links["npi"].unique())
    print(f"{len(links)} links, {len(npis)} NPIs, {links['ccn'].nunique()} hospitals")
    records = []
    for i, npi in enumerate(npis, start=1):
        records.append(parse_response(npi, fetch_npi(npi, data_dir / CACHE, get, delay)))
        if i % 100 == 0:
            print(f"{i}/{len(npis)}", flush=True)
    links = links.merge(pd.DataFrame(records), on="npi", validate="many_to_one")
    with duckdb.connect() as con:
        coordinates = load_coordinates(con, exports)
        hospitals = load_hospitals(con, coordinates, exports)
    validated = add_ownership(links, hospitals, coordinates, decisions)
    review = review_rows(validated, hospitals, pd.read_csv(SUGGESTIONS_FILE, dtype=str))
    if gone := set(decisions) - set(zip(review["ccn"], review["npi"])):
        raise ValueError(f"Decisions for NPIs that are not in review, nothing saved: {gone}")
    out_file = data_dir / OUT_FILE
    out_file.parent.mkdir(parents=True, exist_ok=True)
    validated.to_parquet(out_file, index=False)
    print(
        f"{out_file.name}: {len(validated)} rows, {validated['type_ok'].sum()} pass the type"
        f" rule, {validated['keep_flag'].sum()} kept"
    )
    review.to_csv(review_file, index=False)
    print(f"{review_file.name}: {len(review)} rows, {(review['my_decision'] == '').sum()} undecided")
    return validated


if __name__ == "__main__":
    main()
