-- A counter that goes up every time `seen` changes, by anyone (the engine, imports, a manual fix).
--
-- Each run keeps a copy of `seen` between runs (GitHub Actions cache) so it doesn't have to download
-- the whole table from Neon every 15 minutes. Neon bills data sent out of the database, and that
-- download was most of it. A run only trusts its copy when the copy's version equals this counter, so
-- the copy can't be out of date: if anything else touched `seen`, the counter won't match and the
-- run reads the table again.
create table seen_version (
  id      boolean primary key default true check (id),  -- exactly one row
  version bigint not null
);
insert into seen_version (id, version) values (true, 0);

create function bump_seen_version() returns trigger
  language plpgsql set search_path = public, pg_temp as $$
begin
  update seen_version set version = version + 1;
  return null;
end $$;

create trigger seen_version_bump
  after insert or update or delete or truncate on seen
  for each statement execute function bump_seen_version();
