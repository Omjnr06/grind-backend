-- Status history: one row when an application is created and one each time its status changes,
-- so the site can show things like "days until you heard back". It counts from this migration on;
-- rows that existed before have no history.
--
-- Only the trigger below writes here. It runs with the table owner's rights (security definer),
-- so the website's `app` login can read its own history but can't add, change or delete events.
create table application_events (
  id             uuid primary key default gen_random_uuid(),
  application_id uuid not null references applications (id) on delete cascade,
  user_id        text not null references "user" (id) on delete cascade,
  from_status    text,
  to_status      text not null,
  at             timestamptz not null default now()
);

create index application_events_app on application_events (application_id, at desc);
create index application_events_user on application_events (user_id, at desc);

alter table application_events enable row level security;
alter table application_events force row level security;
create policy own_rows on application_events
  using (user_id = current_setting('app.user_id', true));
create policy engine_all on application_events to current_user using (true) with check (true);

create function record_status() returns trigger
  language plpgsql security definer set search_path = public, pg_temp as $$
declare
  last application_events%rowtype;
begin
  if tg_op = 'INSERT' then
    insert into application_events (application_id, user_id, from_status, to_status)
      values (new.id, new.user_id, null, new.status);
    return null;
  end if;
  if new.status is not distinct from old.status then
    return null;
  end if;
  -- A quick change-and-undo shouldn't leave noise: within a minute of the last change,
  -- fold this one into it (or drop it entirely if it puts the status back).
  select * into last from application_events
    where application_id = new.id order by at desc, id desc limit 1;
  if found and last.at > now() - interval '1 minute' and last.to_status = old.status then
    if last.from_status is not distinct from new.status then
      delete from application_events where id = last.id;
    else
      update application_events set to_status = new.status, at = now() where id = last.id;
    end if;
  else
    insert into application_events (application_id, user_id, from_status, to_status)
      values (new.id, new.user_id, old.status, new.status);
  end if;
  return null;
end $$;

revoke all on function record_status() from public;

create trigger applications_status after insert or update of status on applications
  for each row execute function record_status();
