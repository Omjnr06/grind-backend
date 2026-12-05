-- Phase 1: mirror the old bot's state files so parity is easy to prove.

-- seen.json: one row per URL key
create table seen (
  url_key      text primary key,
  is_open      boolean not null,
  tier         text not null,
  track        text,                       -- null on records from before tracks existed
  company      text not null,
  title        text not null,
  first_seen   timestamptz not null,
  last_changed timestamptz not null,       -- replaces the old per-run last_seen
  seeded       boolean not null default false
);

-- seeded_sources.json
create table seeded_sources (
  source     text primary key,
  seeded_at  timestamptz not null default now()
);

-- one row per engine run
create table runs (
  id            bigint generated always as identity primary key,
  started_at    timestamptz not null,
  finished_at   timestamptz,
  status        text not null check (status in ('running', 'ok', 'failed', 'aborted')),
  source_counts jsonb,
  errors        jsonb,
  postings      int,
  new_a         int,
  new_b         int,
  new_total     int,
  flood         boolean not null default false,
  note          text
);
create index runs_started_at on runs (started_at desc);

-- log.csv: every role the engine detected (in shadow mode: would have alerted)
create table detections (
  id          bigint generated always as identity primary key,
  run_id      bigint references runs (id),   -- null for rows imported from log.csv
  ts          timestamptz not null,
  url_key     text not null,
  tier        text not null,
  track       text,                          -- null for imported rows (log.csv had no track)
  company     text not null,
  title       text not null,
  location    text,
  season      text,
  sponsorship text,
  source      text not null,
  url         text not null
);
create index detections_ts on detections (ts);
create index detections_url_key on detections (url_key);

-- daily shadow comparison results (scripts/compare.py)
create table shadow_reports (
  day        date primary key,
  ok         boolean not null,
  summary    jsonb not null,
  created_at timestamptz not null default now()
);
