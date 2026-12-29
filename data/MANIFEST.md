# Data manifest

Data files are never committed. This file records what was used so the work stays reproducible.

## From the hospital project

Exported 2026-12-20 by `ingest/export_from_hospital_project.py` into `data/from_hospital_project/`.

- **Hospital repo commit:** `b3c58e40156d0410da6a629784d3174c9ed6a6c2` ([hospital-price-transparency](https://github.com/chinmayibolisetty-cmd/hospital-price-transparency), `main`, no uncommitted changes)
- **Source database:** `data/processed/hpt.duckdb` in that repo, last built 2026-12-20 15:30, SHA-256 `39ce63410ebb130504679921140fd9fd85b648c1e05d2b49809ae4cbf24231a8`. The dbt code has not changed since commit `e7709ae` (2026-12-20 15:32), which committed the switch to the 2026-12-20 price file.
- **Check:** every Parquet file was compared with its source query in both directions; no rows differ.

| File | Source table | One row per | Rows | SHA-256 |
| --- | --- | --- | --- | --- |
| stg_prices.parquet | `stg_prices` | published hospital rate | 281087 | 65ad7112a904f6a1aca7126e3ca3f6d91c52ce139dc90d980b3455d3cc12a5f1 |
| int_facility_ccn.parquet | `int_facility_ccn` | hospital facility in the price data | 419 | 97d899301ca1081dae27e0dfa5648700a7bb3e549be60822f4801ac0729c924f |
| analysis_hospitals.parquet | `analysis_hospitals` | California CMS hospital (CCN) | 378 | 812c2e45ec66bfff35a0d29759256a20d7fe8cf562a1f96c714c6b67c7bca2cb |
| stg_facilities.parquet | `stg_facilities` | hospital facility, with published and Trilliant directory NPIs | 419 | 4d9cd149644343b33f4c7ffd00be4fc77fd814379db74fc64246d341672f40ee |
| state_ccn_npi_pairs.parquet | the two state files below | state facility record with both a CCN and an NPI | 14691 | b160cdb87da86cbced2035de7033a971f725c8549fa2bf8af1b9672426c595af |
| state_facility_sites.parquet (added 2026-12-21, same hospital repo commit) | the state facility listing below | state facility record, with address and coordinates | 14878 | fcc44571f8115a1ca8b8f94525f34a559e0595e551f0fc0353d658c28584355b |

The two `state_` files come from Parquet files in the hospital repo's `data/raw/`, not from its database:

| Input | Rows used in `state_ccn_npi_pairs` | SHA-256 |
| --- | --- | --- |
| cdph_facility_locations_2026-12-16.parquet ([facility listing](https://data.chhs.ca.gov/dataset/healthcare-facility-locations)) | 7070 | 330baab593f9cc31746cac22dd8af3fc92748c7e76d7992908cc63fe269f36f8 |
| chhs_elms_aspen_crosswalk_2026-12-16.parquet ([facility crosswalk](https://data.chhs.ca.gov/dataset/licensed-facility-crosswalk)) | 7621 | 9d6b4033c88cb45877c700abb2a6ffc2aa93e11653f9d77160405faaff5be947 |

Notes for using these files:

- `stg_prices` keeps flagged rows. 100,112 of its 281,087 rows have `is_comparable_dollar = true` (fixed dollar prices that pass every quality flag). Rates come from 305 price lists covering 15 services, crawled 2026-10-02 to 2026-10-27.
- Join `stg_prices` to `int_facility_ccn` on `price_list_id`, not `facility_id`. A price list can cover several facilities, and `stg_prices.facility_id` names only one of them. The join repeats a rate for each facility on the list.
- In `int_facility_ccn`, 379 of 419 facilities have `is_usable = true`. They map to 283 CCNs, all present in `analysis_hospitals`.
- `analysis_hospitals.county_hhi_hospitals` was cast from HUGEINT to BIGINT because Parquet has no 128-bit integer. Everything else is unchanged.

- `state_ccn_npi_pairs` keeps both files and all facility types as published, so one CCN-NPI pair can appear several times, and some NPIs are clinics or nursing units that share a hospital's CCN.

## NPPES (CMS NPI registry)

Fetched 2026-12-20 by `ingest/validate_npis.py` from the [NPPES API](https://npiregistry.cms.hhs.gov/api-page), version 2.1: 1,106 NPIs, one cached JSON response each in `data/cache/nppes/`.

| File | One row per | Rows | SHA-256 |
| --- | --- | --- | --- |
| data/interim/npi_validated.parquet (rebuilt 2026-12-21 with the state and ownership rules) | hospital (CCN) and NPI | 1115 | 96e58a3f9198fa5f38790d4dadeaef6ccec5157e743051efd2a898399fa17600 |
| data/interim/npi_review.csv (working copy) | NPI whose owner needed a manual decision | 68 | 3febf3d5a597c0cf8a972711f595cedacb5672b50fe5db4560163faae66a5b3a |

- Covers 199 of the 200 primary-model hospitals. Kaiser Vacaville (050767) has no NPI in any source, so it has no row.
- `keep_flag` is true when an NPI passes the type rule (`type_ok`) and either belongs to the hospital (`owned`, explained in `ownership_reason`, which also covers the California rule) or was marked `keep` in review: 660 rows, down from 730 on type alone.
- Decisions come only from `ingest/npi_decisions.csv` (in git): all 68 review rows, 28 keep and 40 reject. `npi_review.csv` is rewritten on every run as a working copy, and the run stops if it holds a decision that is not in `npi_decisions.csv`.
- `tests/test_rerun_from_clean.py` rebuilds everything in an empty folder, answering NPPES requests from the cache, and checks the kept set against a pinned count (660) and checksum.
- `suggested_decision` comes from `ingest/npi_suggestions.csv` (in git) and never keeps an NPI by itself.
- `distance_km` is empty when the state listing has no facility at the NPPES address.
- 28 NPIs were not found in NPPES (`in_nppes = false`).

## Insurer files

Transparency in Coverage tables of contents (TOCs), streamed with ijson on 2026-12-21; nothing saved but the inventory below. In-network files themselves are not downloaded locally (see CLAUDE.md).

Found through AccessMRF.com source pages: Blue Shield's own page (https://www.blueshieldca.com/en/home/help-and-resources/machine-readable-files) links to a HealthSparq portal (insurerCode BSCA_I, brandCode BSCA) that blocks automated clients, and Aetna's portal is https://health1.aetna.com/app/public/#/one/insurerCode=AETNACVS_I&brandCode=ALICFI (fully insured). Aetna's under-100 (ALICUNDER100) and self-insured (ALICSI) brands publish one TOC per employer and are not inventoried.

| Insurer | TOC URL | Posting date | Last-Modified | Bytes (gz) | Files listed | SHA-256 |
|---|---|---|---|---|---|---|
| Blue Shield of California | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-12-01/tableOfContents/2026-12-01_Blue-Shield-of-California_index.json.gz | 2026-12-01 | 2026-11-24 21:07:36 GMT | 76,153,008 | 1,749 | 35c97684ded32f4fb79f45eee6772e8907a8fdac59cdc3f005a5070c123a3090 |
| Aetna Health of California Inc. | https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/mrf/AETNACVS_I/ALICFI/2026-12-05/tableOfContents/2026-12-05_Aetna-Health-of-California-Inc-_index.json.gz | 2026-12-05 | 2026-12-04 19:33:24 GMT | 461 | 8 | c15e5df6df431cb67b80ba869a9e5b3e38d7359d1f6c62b961483f2445ed59ae |
| Aetna Life Insurance Company | https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/mrf/AETNACVS_I/ALICFI/2026-12-05/tableOfContents/2026-12-05_Aetna-Life-Insurance-Company_index.json.gz | 2026-12-05 | 2026-12-05 04:27:33 GMT | 83,949 | 2,002 | 9bbf76ebb76b59bd920c172389f03831e8eefae5eaa0bcf7bdac83bd9478bf88 |
| Anthem Inc (read 2026-12-21; ingest/inventory_insurers.py) | https://antm-pt-prod-dataz-nogbd-nophi-us-east1.s3.amazonaws.com/anthem/2026-12-01_anthem_index.json.gz | 2026-12-01 | 2026-11-30 09:31:36 GMT | 11,645,022,656 (confirmed by streaming; 8,110 s, no resume needed) | 11,636 in-network | 67b414c8b950d64ebd2f7a595e1089e5f3c5316a3c7d848590fc0f249f96c755 |
| UnitedHealthcare of California (read 2026-12-21) | https://transparency-in-coverage.uhc.com/api/v1/uhc/blobs/download/2026-12-01/2026-12-01_UnitedHealthcare-of-California_index.json | 2026-12-01 | not given | 2,186,458 (plain JSON) | 10 in-network | c4edb3d05f0e9beb1b2cd74c1d2a62b9df0cedb050d8705c5db497b0a2f6a9b5 |
| UHC of California (read 2026-12-21) | https://transparency-in-coverage.uhc.com/api/v1/uhc/blobs/download/2026-12-01/2026-12-01_UHC-of-California_index.json | 2026-12-01 | not given | 2,810,278 (plain JSON) | 7 in-network | eecea872976a2f084b63055ddc2d17662ffb4e947c879b141cbcb7d8ad4e8cd1 |
| UnitedHealthcare Benefits Plan of California (read 2026-12-21) | https://transparency-in-coverage.uhc.com/api/v1/uhc/blobs/download/2026-12-01/2026-12-01_UnitedHealthcare-Benefits-Plan-of-California_index.json | 2026-12-01 | not given | 2,788,493 (plain JSON) | 20 in-network | a6479598d06c9c093d5e80f125d8d835bf0cf5476a77cdf340554a34e32191d1 |
| UnitedHealthcare Benefits Plan of CA (read 2026-12-21) | https://transparency-in-coverage.uhc.com/api/v1/uhc/blobs/download/2026-12-01/2026-12-01_UnitedHealthcare-Benefits-Plan-of-CA_index.json | 2026-12-01 | not given | 29,140 (plain JSON) | 17 in-network | 941dc7e1370db2c24de99b5004eee5e54dfee76d80f6b9f81e917c89b526c8a2 |
| Cigna Health and Life Insurance Company, AccessMRF mirror (read 2026-12-21; Cigna's own links are signed and expire; file URLs inside point to Cigna's host) | https://data.accessmrf.com/toc-mirrors/cigna/2026-12-01/2026-12-01_cigna-health-life-insurance-company_index.json.gz | 2026-12-01 | 2026-12-06 15:10:45 GMT | 2,903,062 | 121 in-network | a8705b80cb82210bf4203d2b64a804c5f8a714a6c780990d73a1cf10ab83285f |
| Health Net, Centene Management Company LLC (read 2026-12-21) | https://www.centene.com/content/dam/centene/Centene%20Corporate/json/DOCUMENT/2026-12-03_healthnet_index.json | 2026-12-03 | 2026-12-10 14:04:52 GMT | 441,964 (plain JSON) | 2 in-network | 7a8b4220bb6576427acbdea8b37bda86f45d044677ab2d74d5ab6fc8a71912b2 |
| Kaiser Foundation Health Plan, Northern California Region (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/nc/2026-12-01_KFHP-NC_index.json | 2026-12-01 | 18 Nov 2026 07:42:16 GMT | 23,302 (plain JSON) | 1 in-network (zip) | 7fd6f59c09be1eb52db00371bc0455a2f38eaa82aa95f56894f52d06e1d5a436 |
| Kaiser Permanente Insurance Company, Northern California (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/nc/2026-12-01_KPIC-NC_index.json | 2026-12-01 | 18 Nov 2026 07:42:17 GMT | 3,512 (plain JSON) | 1 in-network (zip) | 3e5ecf2e8262c15007c5a5ad34d02873e900914914dced29f1cd3aa846a6536e |
| Kaiser self-funded plans (issuer KPIC), Northern California (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/nc/2026-12-01_SF-NC_index.json | 2026-12-01 | 18 Nov 2026 07:42:17 GMT | 67,298 (plain JSON) | 1 in-network (zip) | 3c3dd39967a49fe20c01fa4f9a4527b79dbc0f1e1802d818d8ea4158750bce9f |
| Kaiser Foundation Health Plan, Southern California Region (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/sc/2026-12-01_KFHP-SC_index.json | 2026-12-01 | 18 Nov 2026 07:40:58 GMT | 23,307 (plain JSON) | 1 in-network (zip) | 541d803404ff3f9668d032aeeb0e24f5ec6708aa5211713f939b3af1e6ef8f58 |
| Kaiser Permanente Insurance Company, Southern California (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/sc/2026-12-01_KPIC-SC_index.json | 2026-12-01 | 18 Nov 2026 07:40:58 GMT | 2,970 (plain JSON) | 1 in-network (zip) | 6aa5cd41bddcbaa2c831997cee2e0b2dac9bafb71b7e62a6594ae4368849f625 |
| Kaiser self-funded plans (issuer KPIC), Southern California (read 2026-12-29) | https://healthy.kaiserpermanente.org/pricing/innetwork/sc/2026-12-01_SF-SC_index.json | 2026-12-01 | 18 Nov 2026 07:40:57 GMT | 73,135 (plain JSON) | 1 in-network (zip) | e1cce1a4820c533e8e07a0df17e532a37df838ac855fcd0b4a8937a7dd9f8d5b |

TOC URLs for the rows read 2026-12-21 were found through AccessMRF's source API (https://www.accessmrf.com/api/sources/&lt;source&gt;?month=2026-12-01, for the Anthem, UnitedHealthcare, Cigna and Centene Wellcare sources), read the same day; those listings were not kept. Kaiser's six California TOCs were found on 2026-12-29 in AccessMRF's source list (https://www.accessmrf.com/api/sources/csv) and its Kaiser Permanente source for month 2026-12-01, and read from Kaiser's own host; the listings were not kept. SHA-256 is of the bytes as served, computed while streaming.

| File | Rows | SHA-256 | Notes |
|---|---|---|---|
| data/interim/tic_inventory.parquet | 3,759 | fa50c5ca7bd2634fa49643a5d6993f9e7ba18e3ecbfd4fe690e1af7cf0030c58 | One row per file listed in the TOCs, written by ingest/inventory_tic.py. 2,817 marked is_relevant (Aetna 1,970, Blue Shield 847; 2,433.8 GB gzipped). Sizes from HEAD requests (all HTTP 200), cached in data/cache/tic_head.parquet; network names from the first 64 KB of one file per network, cached in data/cache/tic_network_names.parquet. Aetna TOC locations are missing the egress folder and are repaired in resolved_url |
| data/interim/tic_inventory_insurers/uhc.parquet | 54 | fce7ac3d935eb9776a07a45b93aaf4ecb6d786db229082232664c0b96c43adae | One row per in-network file in the 4 UHC California TOCs; 41 candidates, 324.1 GB. Written by ingest/inventory_insurers.py, with uhc_streamed.parquet (the TOC summary before HEAD requests) |
| data/interim/tic_inventory_insurers/cigna.parquet | 121 | 1fe2ad78defb98388490bb8fefcb819816ae29009eaa177409d401fef1db14a5 | 14 candidates, 16.4 GB |
| data/interim/tic_inventory_insurers/anthem.parquet | 11,636 | 2d8e46d5f87e16879542a8a577ebe291d783a253f7ffcc83d7a08946c408dc1b | One row per in-network file in Anthem's national TOC; 157 California candidates, 194.7 GB, all HEAD HTTP 200 (Last-Modified 2026-11-30). With anthem_streamed.parquet (SHA-256 1d81426cef96a15e87db2b61cb1228a27bc6aafa7cafe0cd93f52fb51b782fee) |
| data/interim/tic_screen/anthem_CA_PPO_SELECT_test.parquet | 2 | d8a381c30497e99e6798d96f53340e5670f469da49a6817ebd398bb5591fc267 | Pass-1 screening test (provider references only, no rates) of the two smallest Anthem CA PPO Select parts, CA_HNCAMEDCAB6 and CA_HNCAMED23EB (2026-12-21): 15 kept NPIs at 10 hospitals each; 10.5 of 21.3 MB read per part. Written by ingest/network_extract.py |
| data/interim/tic_inventory_insurers/healthnet.parquet | 2 | c91862a3510ce5aa4940995396d8f47e2c62d335e11d61f78aa75b56396b9625 | 1 candidate (California), 0.20 GB |
| data/interim/tic_inventory_insurers/kaiser.parquet | 6 | 5721ab61e44665b5c8c278d2606260f3c42d2ae372f5e2531a772d3953a39c94 | One row per in-network file in Kaiser's 6 California TOCs (2026-12-29); 6 candidates (single-member zips), 1.10 GB, all HEAD HTTP 200 (Last-Modified 2026-12-03). Written by ingest/inventory_insurers.py |
| data/interim/tic_inventory_insurers/kaiser_streamed.parquet | 6 | 3c52f51bb806441b9f748572ebd9eee52c0d2f4b6c703c6336c17d4acd84036e | The same rows before HEAD sizes and network names |
| data/cache/tic_network_names_insurers.parquet | – | 364df4977a7732b3695b14b37cde81ebf556e09182911b683edc12bc59ad1a73 | Cache of network names read from the first 64 KB of insurer files; replaced 2026-12-29 (6 Kaiser files added) |

### Extracts (ingest/tic_extract.py; streamed, the source file is never saved)

| File | Source | Rows | SHA-256 | Notes |
|---|---|---|---|---|
| data/interim/tic/2026-12-01_1009-Blue-Shield-of-California_Blue-Shield-of-California.parquet | Blue Shield 1009 IFP PPO DOI, https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-12-01/inNetworkRates/2026-12-01_1009-Blue-Shield-of-California_Blue-Shield-of-California.json.gz (19,998,502 bytes gz, 264,217,718 bytes JSON), extracted 2026-12-21 | 18 | 65175d3c4ca2e7b699760cc622ca883733c0de7c1f975607f52728790b12fb8c | Parser test. 1 hospital (050254), 9 codes, all professional |
| data/interim/tic/2026-12-01_1009-Blue-Shield-of-California_Blue-Shield-of-California.log.json | same run | – | d316e9bad4a1b6df48c1c1a33a12ff4a855deaede84fe98c4b86d272c4ca9907 | Rows seen and kept, bytes, timing, ijson backend (yajl2_c) |
| data/interim/tic/2026-12-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt-INF_Blue-Shield-of-California.parquet | Blue Shield 1344 PPO SG DMHC, https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-12-01/inNetworkRates/2026-12-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt-INF_Blue-Shield-of-California.json.gz (970,482,464 bytes gz, 5,432,940,122 bytes JSON), extracted 2026-12-21. The first of the 49 files for network 1344 by name; the 49 differ in size by under 0.01% | 4,589 | cb0dad706cbf30f96fc9d34d731453a4ff6ed8512cca492e7d77df626f293830 | Institutional-rate gate file: 1,399 institutional rows, 130 hospitals, 12 codes. Gate PASS (76 hospitals) |
| data/interim/tic/2026-12-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt-INF_Blue-Shield-of-California.log.json | same run | – | 65a43655c964403dab5b0570f93d904c2e41ce0b705a8c7db8f08f6f23bc4d33 | yajl2_c, 105 s |
| data/interim/tic/2026-12-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt-INF_Blue-Shield-of-California.institutional_counts.csv | ingest/tic_gate.py on the Parquet above | 130 | bb657ed87e288ccd38f2df38df9bea63d1ed7e42fdc7fedd4b28e5ad1910f776 | Hospital x code institutional row counts (counts only) |
| data/interim/tic/2026-12-01_1341-Blue-Shield-Access-Gold-80-HMO-250-35-Child-Dental-INF_Blue-Shield-of-California.parquet | Blue Shield 1341 SG Access+ HMO CAP, https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-12-01/inNetworkRates/2026-12-01_1341-Blue-Shield-Access-Gold-80-HMO-250-35-Child-Dental-INF_Blue-Shield-of-California.json.gz (1,696,827,511 bytes gz, 7,033,910,776 bytes JSON), extracted 2026-12-21. The first of the 13 files for network 1341 by name | 4,559 | 6b593dcfa7defd05860836e99dff137adeadc499647a0c30a04f1ecc83950c33 | 1,387 institutional rows, 128 hospitals, 12 codes; 76 hospitals on 5 or more codes |
| data/interim/tic/2026-12-01_1341-Blue-Shield-Access-Gold-80-HMO-250-35-Child-Dental-INF_Blue-Shield-of-California.log.json | same run | – | 6f11c5835d09a24a3a6136cbc2b570695bc523317d16677ab98859e332a67d96 | yajl2_c, 149 s |
| data/interim/tic/2026-12-01_1341-Blue-Shield-Access-Gold-80-HMO-250-35-Child-Dental-INF_Blue-Shield-of-California.institutional_counts.csv | ingest/tic_gate.py on the Parquet above | 128 | f65c2e0861c3eeb358de939b479367e7d66e5dd2bacdf7e51b51df3a2b4ca1d2 | Hospital x code institutional row counts (counts only) |

## CMS Hospital Enrollments (Cross-check A)

| File | Source | Release | Rows | Bytes | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| data/raw/cms_hospital_enrollments_2026-11-12.csv | https://data.cms.gov/sites/default/files/2026-11/68a679e0-ec3c-4c6f-98cf-566084547755/Hospital_Enrollments_2026.11.12.csv, found through https://data.cms.gov/data.json (dataset "Hospital Enrollments", provider characteristics / hospitals and other facilities); downloaded 2026-12-21; Last-Modified 2026-11-16 15:13:08 GMT | 2026-11-01 (file dated 2026-11-12) | 9,120 (551 in California) | 3,089,060 | d7ce302f73195b3ce6018291f3ee82af0ec026e51a3145bb9af41be8fbaa194e |
| ingest/npi_enrollment_review.csv (tracked; written by analysis/crosschecks.py) | kept NPIs enrolled under a different CCN, for manual review | – | 5 | – | f9727009f95ecbda743d15cdb03fbd28de44721941bea8acf6b333ce4f7075b0 |

<!-- other-insurers:start -->

## Other insurers' extracts (PLAN.md 4A; `python ingest/network_extract.py run`)

Streamed from the insurers' servers and filtered while reading; the source files were never saved. Per-part extracts sit in `data/interim/tic/<insurer>/`, pass-1 screens and `run_report.json` in `data/interim/tic_screen/<insurer>/`. Pooled files are de-duplicated across parts and networks (rule 5).

| File | Source files (distinct) | File dates | Rows | SHA-256 |
|---|---|---|---|---|
| data/interim/tic/cigna_primary.parquet | 2026-12-01_cigna-health-life-insurance-company_national-ppo_in-network-rates.json.gz | 2026-12-01 | 1051 | 2b0a79e55f5b2f009374ec9407b7e9a78b51f659af0c619742b94f013ec25fb7 |
| data/interim/tic/healthnet_primary.parquet | 2026-12-03_centene-management-company-llc_healthnet-ca_in-network.json | 2026-12-03 | 3 | cca238aa9bcc4231982f355cb3d0ce9b1bf95ae5055072057c81ccc0965cc8d0 |
| data/interim/tic/kaiser_primary.parquet | 2026-12-01_KFHP_NC-COMMERCIAL_in-network-rates.zip; 2026-12-01_KFHP_SC-COMMERCIAL_in-network-rates.zip | 2026-12-01 | 12336 | b34b075256d69fba31e77285ea56d593721f374952b74aae39ef6c2f614f4c10 |
| data/interim/tic/cigna_replication.parquet | 2026-12-01_cigna-health-life-insurance-company_southern-ca-hmo_in-network-rates.json.gz | 2026-12-01 | 647 | 43103d327480eda4bfdf9c8367cb99be7d2843aed647a206a25578ec620f1757 |
| data/interim/tic/kaiser_replication.parquet | 2026-12-01_KPIC_NC-COMMERCIAL_in-network-rates.zip | 2026-12-01 | 7786 | 704bb0089f377c8f07392fa9402202b7391949fdd6e142640b1476bf0d70cd49 |

<!-- other-insurers:end -->

<!-- bsc-monthly:start -->

## Blue Shield 1344, earlier 2026 months (timing step 2; `python ingest/bsc_monthly.py`)

Each month's TOC was streamed to confirm it lists a 1344 file; that file was streamed and filtered, never saved. Jan–Apr files were last modified 2026-05-14 on Blue Shield's host (likely regenerated).

| File | Source (from the month's TOC) | Rows | SHA-256 |
|---|---|---|---|
| data/interim/tic/bsc_1344_monthly/2026-01-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-01-01/inNetworkRates/2026-01-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3475 | e07b2ae1a440537b3f6e54d430583bee177c35fadc31436a17bd5ce5e5ee537c |
| data/interim/tic/bsc_1344_monthly/2026-02-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-02-01/inNetworkRates/2026-02-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3475 | 937e5c876cbc5e049822fb9f7bc74edd6c457ef9d9197f3e6de05e9927644b7a |
| data/interim/tic/bsc_1344_monthly/2026-03-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-03-01/inNetworkRates/2026-03-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 1359 | 377c2628b3b790323d758b743ebfb2426e9991473139ab52c7711053dc8e45d1 |
| data/interim/tic/bsc_1344_monthly/2026-04-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-04-01/inNetworkRates/2026-04-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 1391 | 694a02b2e31178f86d13945d24d023e4196b0ebba8ba1900aca166605a2c3da7 |
| data/interim/tic/bsc_1344_monthly/2026-05-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-05-01/inNetworkRates/2026-05-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 4085 | 881c7841328ff9c76ec7042b7346ed24e29df4f8ec9d0fc3bdf31a17706d275e |
| data/interim/tic/bsc_1344_monthly/2026-06-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-06-01/inNetworkRates/2026-06-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 2962 | 1f381fb85a18271d4c50801cb7b2963801b69db9bd56859eb8850bc4251c0e62 |
| data/interim/tic/bsc_1344_monthly/2026-07-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-07-01/inNetworkRates/2026-07-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 4119 | 66ef157d09f9793c1180adbbb370288bdf7375fc78a1261e03f2c334482f76d5 |
| data/interim/tic/bsc_1344_monthly/2026-08-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-08-01/inNetworkRates/2026-08-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3262 | fb21e0296ae6a37b33d1700d3fcb079719d599b1b731aa27af564945165ff997 |
| data/interim/tic/bsc_1344_monthly/2026-09-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-09-01/inNetworkRates/2026-09-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3294 | 88cddc9b8cd9f7e840630e364c3e5d4bdddcef39f51f12f55905758600aed32b |
| data/interim/tic/bsc_1344_monthly/2026-10-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-10-01/inNetworkRates/2026-10-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3306 | 48e1c98bbecbf9fbdaad41e49dfa3e91576293e653788def42a04e4363ce3fe3 |
| data/interim/tic/bsc_1344_monthly/2026-11-01_1344.parquet | https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-11-01/inNetworkRates/2026-11-01_1344-Blue-Shield-Bronze-60-HDHP-PPO-7500-0-Child-Dental-Alt_Blue-Shield-of-California.json.gz | 3255 | 0d88a67b021bac64c18c6b72f2495d6d4d03aa8c1b9c05cf4bc23df65c1337e0 |

<!-- bsc-monthly:end -->
