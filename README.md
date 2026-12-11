# grind-backend

The engine behind [Grind](https://www.magbadelojr.com/grind): every 15 minutes it pulls the
public internship lists, merges duplicates, classifies each role (tier A/B/C, SWE/PM track),
records what's new in Postgres (Neon), and publishes the open-roles feed the site reads.

**Phase 1 (shadow mode):** it runs next to the original bot in
[`Omjnr06/Grind`](https://github.com/Omjnr06/Grind) with notifications **off**, and a daily
comparison proves both make the same decisions. Full plan: `context-grind-product.md`.

## Layout
```
engine/            the engine
  config.py sources.py classify.py   copied unchanged from Grind/internship-alerts
  pipeline.py      main.py's decision logic, ported 1:1 with no I/O
  store.py         Postgres (PgStore) and in-memory (MemoryStore, tests) state
  db.py            connection + migrations (db/migrations/*.sql), then db/grants.sql
  run.py           one run: fetch -> decide -> commit -> out/open_roles.json
  notify.py        NOTIFY_MODE gate (Phase 1: off only)
  ops.py           [ops] alerts to ntfy, muted while today < OPS_MUTE_UNTIL
scripts/
  import_legacy.py one-time import of the old bot's seen.json / seeded_sources.json / log.csv
  compare.py       daily shadow comparison vs the old bot
  record_fixtures.py  re-record tests/fixtures/sources from the live lists
tests/             parity with the old bot (tests/legacy), run behaviour, comparison, Postgres
```

## Workflows
| Workflow | When | What |
|---|---|---|
| `run` | every 15 min (cron-job.org dispatch, GitHub cron as backup) | migrate, run, force-push `out/open_roles.json` as the only commit on `feed`, then tell the site to refresh (needs the `GRIND_REVALIDATE_SECRET` secret, same value as in Vercel) |
| `compare` | daily 06:30 UTC, or by hand for a given day | old vs new; report in the run summary + `shadow_reports` |
| `import-legacy` | once, by hand | old bot state -> Neon (refuses if tables have data) |
| `ci` | every PR / push to main | all tests, with a real Postgres 17 |

## Settings
| Name | Kind | |
|---|---|---|
| `DATABASE_URL` | secret | Neon connection string (direct, not pooled) |
| `NTFY_TOPIC` | secret | where `[ops]` alerts go |
| `NOTIFY_MODE` | variable | `off` |
| `OPS_MUTE_UNTIL` | variable | optional `YYYY-MM-DD`; ops alerts are logged but not pushed before it |

## Tests
```
pip install -r requirements.txt
python -m unittest discover -s tests -t .
```
Postgres tests need a throwaway database:
```
docker run -d --name grind-test-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=grind_test -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/grind_test python -m unittest discover -s tests -t .
```
