-- Re-applied after every migrate. The website logs in as `app` created with SQL, never in the Neon console.
-- It gets the account tables only: nothing on seen / runs / detections / shadow_reports.
-- Fail closed: if `app` could bypass row-level security (superuser, BYPASSRLS, or a member of a
-- role that has them, e.g. a console-created Neon role in neon_superuser) it gets nothing at all.
do $$
begin
  if not exists (select from pg_roles where rolname = 'app') then
    return;
  end if;
  revoke all on all tables in schema public from app;
  if exists (select from pg_roles r
             where (r.rolsuper or r.rolbypassrls) and pg_has_role('app', r.oid, 'member')) then
    revoke usage on schema public from app;
    raise warning 'role app can bypass row-level security: it has been given NO access. Recreate it with SQL.';
    return;
  end if;
  grant usage on schema public to app;
  grant select, insert, update, delete on
    "user", "session", "account", "verification", "rateLimit", user_settings, applications
    to app;
  -- history is written only by the record_status trigger; the website just reads it
  if to_regclass('public.application_events') is not null then
    grant select on application_events to app;
  end if;
  -- totals only (counts, never rows): the owner's stats page and the public case study
  if to_regprocedure('public.grind_usage_stats()') is not null then
    grant execute on function grind_usage_stats() to app;
  end if;
end $$;
