-- Usage totals for the owner's stats page and the public case study: counts only, never rows.
--
-- The website's `app` login can only ever see the signed-in person's own applications (row-level
-- security), so it can't add them up across everyone. This function runs with the table owner's rights
-- (security definer) and hands back nothing but numbers, so `app` can call it without being able to
-- read anyone's data. Archived (removed) applications aren't counted. Totals are given for everyone
-- and again without the owner, whose imported history would otherwise dominate a small beta.
create function grind_usage_stats() returns jsonb
  language sql stable security definer set search_path = public, pg_temp as $$
  with people as (
    select id, "role" = 'owner' as owner, "createdAt" as joined from "user"
  ),
  apps as (
    select a.user_id, a.status, a.created_at, a.company, p.owner
    from applications a join people p on p.id = a.user_id
    where a.archived_at is null
  ),
  active as (
    select "userId" as user_id, max("updatedAt") as at from "session" group by "userId"
    union all
    select user_id, max(updated_at) from applications group by user_id
  ),
  last_seen as (
    select user_id, max(at) as at from active group by user_id
  ),
  weeks as (
    select generate_series(date_trunc('week', now()) - interval '11 weeks', date_trunc('week', now()), interval '1 week') as wk
  )
  select jsonb_build_object(
    'generated_at', now(),
    'accounts', (select count(*) from people),
    'accounts_not_owner', (select count(*) from people where not owner),
    'accounts_7d', (select count(*) from people where not owner and joined > now() - interval '7 days'),
    'active_7d', (select count(*) from last_seen l join people p on p.id = l.user_id where not p.owner and l.at > now() - interval '7 days'),
    'active_30d', (select count(*) from last_seen l join people p on p.id = l.user_id where not p.owner and l.at > now() - interval '30 days'),
    'applications', (select count(*) from apps),
    'applications_not_owner', (select count(*) from apps where not owner),
    'applications_7d', (select count(*) from apps where not owner and created_at > now() - interval '7 days'),
    'people_with_applications', (select count(distinct user_id) from apps where not owner),
    'companies', (select count(distinct lower(company)) from apps),
    'interviews', (select count(*) from apps where status in ('Interviewing', 'Offer', 'Interview and Rejected')),
    'interviews_not_owner', (select count(*) from apps where not owner and status in ('Interviewing', 'Offer', 'Interview and Rejected')),
    'offers', (select count(*) from apps where status = 'Offer'),
    'offers_not_owner', (select count(*) from apps where not owner and status = 'Offer'),
    'by_status', (select coalesce(jsonb_object_agg(status, n), '{}'::jsonb)
                  from (select status, count(*) as n from apps where not owner group by status) s),
    'roles_tracked', (select count(*) from seen),
    'roles_open', (select count(*) from seen where is_open),
    'first_role_seen', (select min(first_seen) from seen),
    'runs_ok', (select count(*) from runs where status = 'ok'),
    'weekly', (select coalesce(jsonb_agg(jsonb_build_object(
                  'week', to_char(w.wk, 'YYYY-MM-DD'),
                  'signups', (select count(*) from people where not owner and joined >= w.wk and joined < w.wk + interval '1 week'),
                  'applications', (select count(*) from apps where not owner and created_at >= w.wk and created_at < w.wk + interval '1 week'))
                order by w.wk), '[]'::jsonb) from weeks w)
  );
$$;

revoke all on function grind_usage_stats() from public;
