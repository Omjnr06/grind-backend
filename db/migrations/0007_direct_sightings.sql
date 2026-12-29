-- Direct sources, test mode (engine/direct.py): when a role first appeared on the company's own job
-- board, and when the public trackers first listed it. Matched by the role's id in its hiring tool
-- (ats_key, e.g. 'greenhouse:8128745'), not by link, because the same role has different links.
-- Rows are only ever added. `baseline` marks what already existed when a board (or the whole check)
-- was first read: kept, but left out of the "who saw it first" comparison.
create table direct_sightings (
  ats_key     text primary key,
  board       text not null,              -- 'greenhouse/stripe'
  company     text not null,
  title       text not null,
  location    text,
  url         text not null,
  department  text,                       -- as the board says; feeds the business tracks later
  posted_at   timestamptz,                -- when the board says it was posted, if it says
  first_seen  timestamptz not null,       -- the run that first saw it on the board
  baseline    boolean not null
);

create table tracker_sightings (
  ats_key     text primary key,
  board       text,                       -- null when the tracker links to the company's own site
  source      text not null,              -- the tracker that listed it first
  first_seen  timestamptz not null,
  baseline    boolean not null
);
