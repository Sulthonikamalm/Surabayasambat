# Baseline Freeze Report

Tanggal: 17 Juli 2026  
Monitoring commit: `72cdd8fed9baaea7fde734292f58accf390e7460`  
Monitoring branch: `main` tracking `origin/main`  
Pre-existing working-tree change: `data/api_usage_log.json` (milik pengguna, tidak diubah/direvert).  
Dashboard lama tidak mempunyai repository Git.

## Backup boundary

Dua folder lama tidak diubah. Snapshot data disimpan di `surabayasambat_unified/baseline/legacy_data/`. Runtime checks memakai `baseline/runtime_copy/`, sehingga initial sync lama tidak menyentuh database atau CSV sumber.

Snapshot mencakup CSV/JSON collector, dua database dashboard, dan pasangan WAL/SHM aktif. `.env` sengaja tidak disalin untuk mencegah duplikasi secrets.

## Source data checksums

| File | Record/entry | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| `raw_comments.csv` | 2609 CSV records | 977768 | `82A5BD602F9F09392B44A8BF41DE361FCBCC3D82FA6070315FE431BEF43086E3` |
| `raw_instagram_posts.csv` | 230 CSV records | 22791584 | `EBAD0A3C5D05C0CC6FB3421C270711F15F3654DE88D8FBB3D231BD9397C20778` |
| `post_queue.csv` | 203 CSV records | 42596 | `ACAA2EF7D3C736CC1F1DC91568DC84B7EBE7FFC5CDC18FB5DE14F5D2B8A3C2B4` |
| `source_registry.csv` | 5 CSV records | 486 | `E7B45D7E84B6DF60461D06619F7B5E88626AADB3A0ABB9299C3E066D20141A07` |
| `api_usage_log.json` | 212 entries | 58218 | `1DA5DC047897D622682823423358F16AEB9D7F380361D1F32E6691353FBD6CD1` |
| `scrape_history.json` | 1 entry | 355 | `ECDBB3896B3AA8BD4B15CA17CDD50700EE46C0E2B54653AA4A7E1360DA81C32F` |

`raw_comments.csv` mempunyai 2579 baseline, 30 new/non-baseline, 2609 unique `comment_id_hash`, dan 19 empty-text rows. `raw_instagram_posts.csv` mempunyai 219 unique hashes dan 11 duplicate extra rows lintas sumber.

## Database checksums and row counts

| File | Bytes | SHA-256 | Tables/rows |
| --- | ---: | --- | --- |
| `complaints.db` | 2174976 | `C621FE76936E1B86F8E9E93001DDD04D62CEA429D14E0B59599454DF145BC5A9` | complaints=5, sync_status=1, scraping_sessions=0 |
| `complaints_v2.db` | 139264 | `6A0D96B35E58FE93DC271CD9EB52E64F091F8277C234D49688A7DEEDF34B7F68` | complaints=470, sync_status=1, scraping_sessions=0 (dibaca bersama WAL) |
| `complaints_v2.db-shm` | 32768 | `2FB65C2B2BD12B77E4331B491A08A5BC33568FBA55BB658FAA44CD829638A59D` | SQLite shared memory |
| `complaints_v2.db-wal` | 4049992 | `A01BB458F0A58175550D9D01CA95D40EB19AF053AFC37266F03DA1A7555E28D1` | uncheckpointed WAL |

Snapshot checksum dibandingkan kembali dengan sumber setelah baseline run dan seluruh pasangan cocok.

## Dependency/runtime baseline

- Python 3.11.0 (`C:\Program Files\Python311\python.exe`).
- FastAPI 0.110.0; Uvicorn 0.27.1; SQLAlchemy 2.0.38; pandas 2.2.0; Pydantic 2.13.4; APScheduler 3.11.3.
- Flask 3.0.3; Flask-SocketIO 5.6.1; requests 2.32.3.
- OpenAI client 2.44.0; httpx 0.28.1; tenacity 9.1.4.
- Legacy requirements are unpinned or broadly bounded, so the installed environment is the reproducible baseline, not the text files alone.

## Legacy test results

Command:

```text
cd surabayasambat_demo_monitoring
python tests\acceptance_stage4.py
```

Result: **63/63 PASS**, exit code 0, duration approximately 5.7 seconds. FakeScraper was used; no Apify credit was consumed.

Dashboard utama tidak mempunyai test suite.

## Actual server checks (isolated copy)

### Flask collector

- Launched with Flask CLI on `127.0.0.1:15000` from isolated copy and a dummy, unused token.
- `GET /` -> HTTP 200.
- `GET /api/status` -> HTTP 200 and contained `system_active` plus `tier_info`.
- Server process started successfully.

### FastAPI dashboard

- Launched with Uvicorn on `127.0.0.1:18000` from isolated copy.
- `GET /` -> HTTP 200.
- `GET /api/stats` -> HTTP 200 with `total` field.
- `GET /api/sync-status` -> HTTP 200 and reported `is_running=true`.
- Startup immediately resumed initial sync and advanced only the copied database from 470 to 500 rows before process termination. This proves that mere startup mutates data and that the stale `is_running` state does not prevent a new sync.
- The old sync sent extracted location strings to public Nominatim despite the README/config claim of fully offline edge processing.

Clean shutdown of the legacy apps was not established because the baseline processes were terminated after bounded HTTP checks. `[UNVERIFIED]`

## Local Sahabat-AI baseline

- Ollama 0.32.1 available at `127.0.0.1:11434`.
- Installed model: `csalab/sahabatai1:llama3_instruct_Q4_K_M`, Q4_K_M, disk size 4,920,735,478 bytes.
- OpenAI-compatible `/v1/models` exposed the same model ID.
- Synthetic JSON inference succeeded; warm latency 2951 ms, JSON parse true, finish reason `stop`.
- A prior structured synthetic complaint inference also returned parseable JSON with evidence field.
- No model was downloaded and no user comment was used for these checks.

## Pre-existing errors and limitations

- Active DB is a partial import (470/2609) with stale `is_running=true`.
- CSV progress count is wrong because it counts physical lines (2741) rather than records (2609).
- Legacy dashboard status patch route does not match the URL called by its frontend.
- All 470 old cases use model output directly as truth and are not human-verified.
- Legacy runtime can perform external geocoding on startup.
- Token verification test was not run because it would contact Apify with active secrets; token values were never printed.

