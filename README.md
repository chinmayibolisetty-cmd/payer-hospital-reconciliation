# Insurer vs. hospital price reconciliation (California)

Federal rules require both sides of a negotiated price to publish it: hospitals in their price transparency files, and insurers in their Transparency in Coverage files. For the same hospital, service and payer, the two should agree. This project checks how often they do in California, and by how much they differ when they don't.

**Status: setup.** The hospital side is in place. No insurer data has been collected and no results have been computed.

## Data

| Side | Source | Status |
| --- | --- | --- |
| Hospital | Cleaned rates for 15 services from [hospital-price-transparency](https://github.com/chinmayibolisetty-cmd/hospital-price-transparency), with hospital identifiers and characteristics | Exported |
| Insurer | Transparency in Coverage in-network rate files | Not started |

No data is stored in this repository. [data/MANIFEST.md](data/MANIFEST.md) lists every file used, with its source, row count and checksum.

## Approach

The analysis plan will be written and tagged in git before any insurer rate is compared with a hospital rate. It will set the matching rules, the definition of agreement and the exclusions. Decisions are recorded in [docs/decision_log.md](docs/decision_log.md).

## Reading the numbers

- A negotiated rate is what an insurer and a hospital agreed on. It is not what a patient pays.
- A mismatch does not show that either side is wrong. The files can differ in date, plan, unit or what the price covers.

## Setup

```bash
python3 -m venv ~/venvs/<name>
source ~/venvs/<name>/bin/activate
pip install -r requirements.txt
python ingest/export_from_hospital_project.py
python ingest/validate_npis.py
python ingest/inventory_tic.py   # insurer TOCs: streams them, HEADs each file, downloads no rate file
python ingest/tic_extract.py --url URL --insurer NAME   # streams one rate file, keeps our hospitals and codes
pytest
```

The export step needs a built copy of the hospital project at `~/Projects/hospital-price-transparency`. The NPI step looks up each hospital identifier in the CMS registry, which takes about 15 minutes the first time; later runs use saved responses.
