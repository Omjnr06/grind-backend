-- Phase 2: per-user settings and applications.
-- Row-level security: the website sets `app.user_id` for each transaction and these policies
-- only ever expose that user's rows. Unset -> no rows. The engine (table owner) is unaffected.

create table user_settings (
  user_id      text primary key references "user" ("id") on delete cascade,
  tracks       text[] not null default '{}',
  regions      text[] not null default '{}',
  terms        text[] not null default '{}',
  targets      text[] not null default '{}',
  onboarded_at timestamptz,
  updated_at   timestamptz not null default now()
);

create table applications (
  id             uuid primary key default gen_random_uuid(),
  user_id        text not null references "user" ("id") on delete cascade,
  company        text not null check (length(company) between 1 and 200),
  role           text check (length(role) <= 300),
  location       text check (length(location) <= 300),
  link           text check (length(link) <= 2000 and link ~* '^https?://'),
  url_key        text,
  source         text check (length(source) <= 100),
  status         text not null default 'Applied'
                 check (status in ('Applied', 'Interviewing', 'Offer', 'Interview and Rejected', 'Rejected')),
  date_applied   date not null default current_date,
  notes          text check (length(notes) <= 10000),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  archived_at    timestamptz,
  notion_page_id text unique
);

create index applications_user_created on applications (user_id, created_at desc);
create unique index applications_one_per_link on applications (user_id, url_key)
  where archived_at is null and url_key is not null;

create function touch_updated_at() returns trigger language plpgsql as $$
begin
  new.updated_at := now();
  return new;
end $$;

create trigger user_settings_touch before update on user_settings
  for each row execute function touch_updated_at();
create trigger applications_touch before update on applications
  for each row execute function touch_updated_at();

alter table user_settings enable row level security;
alter table user_settings force row level security;
alter table applications enable row level security;
alter table applications force row level security;

create policy own_rows on user_settings
  using (user_id = current_setting('app.user_id', true))
  with check (user_id = current_setting('app.user_id', true));
create policy own_rows on applications
  using (user_id = current_setting('app.user_id', true))
  with check (user_id = current_setting('app.user_id', true));

-- the engine (owner) still needs every row: imports, purges, future alert fan-out
create policy engine_all on user_settings to current_user using (true) with check (true);
create policy engine_all on applications to current_user using (true) with check (true);
