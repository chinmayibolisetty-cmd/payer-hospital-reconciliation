# Compliance issues found in the published files

Problems in how files are published, collected for the audit report and the "compliance problems found" item for regulators (docs/guide.md). Each entry names the file and what was seen; none is a judgment about intent, and none uses a rate value.

| Date seen | Insurer | File | Issue | Evidence |
|---|---|---|---|---|
| 2026-12-29 | Kaiser Permanente Insurance Company (KPIC), Northern and Southern California | 2026-12-01_KPIC_NC-COMMERCIAL_in-network-rates.zip, 2026-12-01_KPIC_SC-COMMERCIAL_in-network-rates.zip | KPIC PPO file labeled "COMMERCIAL (HMO,DHMO)" | The file's network_name (first 64 KB) is "COMMERCIAL (HMO,DHMO)", while every plan pointing to it in KPIC's table of contents (2026-12-01_KPIC-NC_index.json, 2026-12-01_KPIC-SC_index.json) is a PPO plan |
| 2026-12-29 | Kaiser Foundation Health Plan (KFHP) and KPIC | 2026-12-01_KFHP_SC-COMMERCIAL_in-network-rates.zip, 2026-12-01_KPIC_NC-COMMERCIAL_in-network-rates.zip | Files are not valid UTF-8 JSON | Provider names contain Latin-1 bytes (e.g. byte 0xD3 in "BAY?N", a non-breaking space byte 0xA0) and raw tab characters inside strings; standard JSON parsers stop on them. Read here only with a repair fallback (invalid bytes → U+FFFD, control bytes → space) that changes name text only |
