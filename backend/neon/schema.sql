-- Gather — Neon schema
-- Run after enabling the Data API (with Neon Auth, WITHOUT default grants): the roles
-- "anonymous" and "authenticated" are created by that step.
-- Safe to re-run: drops and recreates the policies, grants and indexes (the tables are kept).
--
-- Access model
--   anonymous (visitors, through the backend with a Neon Auth anonymous token):
--     SELECT  only rows with status = 'active', and never the poster_contact column
--     no INSERT into events, no UPDATE or DELETE
--   authenticated (signed-in users; sign-up is open to anyone):
--     SELECT  the same as visitors
--     INSERT  only private submissions: origin = 'private' AND status = 'draft', as themselves
--   database owner (pipeline/publish.py and the Neon Console) bypasses RLS.

create extension if not exists pgcrypto;  -- gen_random_uuid() (built in on PG13+, harmless otherwise)

create table if not exists public.events (
  id             uuid        primary key default gen_random_uuid(),
  title          text        not null check (char_length(title) between 1 and 300),
  description    text                 check (description is null or char_length(description) <= 5000),
  start_time     timestamptz not null,
  end_time       timestamptz,
  venue_name     text,
  address        text,
  lat            double precision     check (lat is null or lat between -90 and 90),
  lng            double precision     check (lng is null or lng between -180 and 180),
  source_url     text,
  source_name    text,
  origin         text        not null check (origin in ('collected', 'private')),
  is_free        boolean     default true,  -- NULL = unknown (collected events)
  price_text     text,
  payment_link   text                 check (payment_link is null or payment_link ~* '^https?://'),
  status         text        not null default 'draft'
                             check (status in ('draft', 'active', 'cancelled', 'past')),
  dedup_key      text        unique,  -- NULLs allowed (private submissions have none)
  poster_contact text                 check (poster_contact is null or char_length(poster_contact) <= 200),
  created_at     timestamptz not null default now(),
  constraint events_end_after_start check (end_time is null or end_time >= start_time)
);

create index if not exists events_start_time_idx on public.events (start_time);
create index if not exists events_status_idx     on public.events (status);

-- Target audiences (see .claude/agents/activity-audience-classifier.md); NULL = not classified.
alter table public.events add column if not exists audiences text[]
  check (audiences <@ array['adults', 'students', 'family', 'parents_kids']::text[]);

-- What the poster of a private event wrote, before pipeline/polish.py reworded the draft.
-- Not granted to the site's roles below, so only the team sees it.
alter table public.events add column if not exists original_description text;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------
alter table public.events enable row level security;

-- Who posted a private event; filled from the signed-in user's token, not sent by the site.
alter table public.events add column if not exists user_id text default (auth.user_id());
alter table public.events alter column user_id set default (auth.user_id());

drop policy if exists "public reads active events"    on public.events;
drop policy if exists "public submits private drafts" on public.events;

create policy "public reads active events"
  on public.events
  for select
  to anonymous, authenticated
  using (status = 'active');

create policy "public submits private drafts"
  on public.events
  for insert
  to authenticated
  with check (origin = 'private' and status = 'draft' and user_id = (select auth.user_id()));

-- No UPDATE / DELETE policies → those are denied by RLS.

revoke all on public.events from public, anonymous, authenticated;

grant usage on schema public to anonymous, authenticated;

-- Read: every column except poster_contact (matches PUBLIC_COLS in server.py).
grant select (
  id, title, description, start_time, end_time, venue_name, address, lat, lng,
  source_url, source_name, origin, is_free, price_text, payment_link, status, dedup_key, audiences
) on public.events to anonymous, authenticated;

-- Write: exactly the fields clean_submission() in server.py sends.
grant insert (
  title, description, start_time, end_time, venue_name, address, lat, lng,
  is_free, price_text, payment_link, poster_contact, origin, status, audiences
) on public.events to authenticated;

-- ===========================================================================
-- Contact form ("צרו קשר") — messages to the app owners
--   visitors: INSERT only (name, contact, topic, message). No SELECT / UPDATE / DELETE,
--   so nobody can read other people's messages from the public site.
--   Read them in the Neon Console → Tables → contact_messages.
-- ===========================================================================
create table if not exists public.contact_messages (
  id          uuid        primary key default gen_random_uuid(),
  name        text        not null check (char_length(name)    between 1 and 80),
  contact     text        not null check (char_length(contact) between 3 and 120),
  topic       text        not null default 'general'
                          check (topic in ('general', 'suggestion', 'bug', 'accessibility', 'event')),
  message     text        not null check (char_length(message) between 1 and 2000),
  handled     boolean     not null default false,
  created_at  timestamptz not null default now()
);

create index if not exists contact_messages_created_idx on public.contact_messages (created_at desc);

alter table public.contact_messages enable row level security;

drop policy if exists "public sends contact messages" on public.contact_messages;

create policy "public sends contact messages"
  on public.contact_messages
  for insert
  to anonymous, authenticated
  with check (handled = false);

revoke all on public.contact_messages from public, anonymous, authenticated;

-- Write: exactly the fields clean_contact() in server.py sends.
grant insert (name, contact, topic, message) on public.contact_messages to anonymous, authenticated;

-- ===========================================================================
-- Known venues: exact address and coordinates per venue.
--   Edited in backend/data/venues.json; pipeline/publish.py copies it here on every run,
--   so do not edit the rows in the Console.
--   visitors: SELECT only. No INSERT / UPDATE / DELETE.
-- ===========================================================================
create table if not exists public.venues (
  name     text             primary key check (char_length(name) between 1 and 160),
  aliases  text[]           not null default '{}',
  address  text,
  lat      double precision not null check (lat between -90 and 90),
  lng      double precision not null check (lng between -180 and 180),
  position integer          not null default 1000  -- order in the file; the form's quick picks use it
);

alter table public.venues enable row level security;

drop policy if exists "public reads venues" on public.venues;

create policy "public reads venues"
  on public.venues
  for select
  to anonymous, authenticated
  using (true);

revoke all on public.venues from public, anonymous, authenticated;

grant select on public.venues to anonymous, authenticated;
