# Insurer vs. hospital price reconciliation (California)

Federal rules require both sides of a negotiated price to publish it: hospitals in their price transparency files, and insurers in their Transparency in Coverage files. For the same hospital, service and payer, the two should agree. This project checks how often they do in California, and by how much they differ when they don't.

**Status: pre-registration.** The hospital side is in place, Blue Shield of California's files have been extracted, and six more insurers have been inventoried, including Kaiser Foundation Health Plan at hospitals it does not own. The analysis plan is drafted but not yet tagged, and no insurer rate has been compared with a hospital rate.

## Data

| Side | Source | Status |
| --- | --- | --- |
| Hospital | Cleaned rates for 15 services from [hospital-price-transparency](https://github.com/chinmayibolisetty-cmd/hospital-price-transparency), with hospital identifiers and characteristics | Exported |
| Insurer | Transparency in Coverage in-network rate files: Blue Shield of California; Anthem Blue Cross, UnitedHealthcare, Aetna, Cigna, Health Net and Kaiser Foundation Health Plan to follow | Blue Shield extracted; others inventoried |

No data is stored in this repository. [data/MANIFEST.md](data/MANIFEST.md) lists every file used, with its source, row count and checksum.

## Approach

The analysis plan, [analysis/PLAN.md](analysis/PLAN.md), is tagged in git before any insurer rate is compared with a hospital rate. It sets the matching rules, the definition of agreement and the exclusions, and applies the same rules to every insurer. Kaiser's rates at Kaiser-owned hospitals are left out, because payment there is an internal budget rather than a contract between separate parties; its contracts with other hospitals are included. Decisions are recorded in [docs/decision_log.md](docs/decision_log.md).

## Reading the numbers

- A negotiated rate is what an insurer and a hospital agreed on. It is not what a patient pays.
- A mismatch does not show that either side is wrong. The files can differ in date, plan, unit or what the price covers.

## Public use and safeguards

The aim is a public resource Californians can use to judge whether posted prices can be trusted. These commitments govern how results are published; they change no analysis rule in the plan.

- **Who it serves:** patients and families, employers and union health funds, regulators and policymakers, journalists and researchers, and hospitals and insurers.
- **What will be published:** a plain-language findings page; a hospital and insurer lookup with the likely cause of each mismatch; the matched pairs as open CSV with a data dictionary and license; a two-page brief and a patient guide; and a Spanish version of the patient guide and lookup labels, reviewed by a fluent speaker.
- **Safeguards:**
  - Every page says negotiated rates are not what a patient pays, and points to the insurer's cost estimator and the right to a good-faith estimate.
  - A mismatch is never called an error or wrongdoing; its cause is shown, including "unknown".
  - Each named hospital system and insurer gets its results two weeks before publication, and responses are noted. A corrections address is on the site.
  - Confidence intervals, the chance baseline, sample sizes and "not enough data" are shown instead of guesses.
  - A health-policy expert reviews the findings before release.
- **Updates:** every number is dated, and the analysis is re-run at least twice a year under the tagged plan.

## Setup

```bash
python3 -m venv ~/venvs/<name>
source ~/venvs/<name>/bin/activate
pip install -r requirements.txt
python ingest/export_from_hospital_project.py
python ingest/validate_npis.py
python ingest/inventory_tic.py   # insurer TOCs: streams them, HEADs each file, downloads no rate file
python ingest/inventory_insurers.py uhc healthnet cigna anthem kaiser   # same for six more insurers, then: ... report
python ingest/network_extract.py representatives   # networks per insurer and expected download under the 150 GB cap
python ingest/hospital_insurers.py   # hospital-side counts by insurer (no rates)
python analysis/crosschecks.py   # NPI enrollment and TIN vs. EIN cross-checks
python ingest/tic_extract.py --url URL --insurer NAME   # streams one rate file, keeps our hospitals and codes
pytest
```

The export step needs a built copy of the hospital project at `~/Projects/hospital-price-transparency`. The NPI step looks up each hospital identifier in the CMS registry, which takes about 15 minutes the first time; later runs use saved responses.
