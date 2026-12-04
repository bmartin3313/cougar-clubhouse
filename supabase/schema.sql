-- Cougar Clubhouse database schema
-- Run once in the Supabase SQL editor (Project > SQL Editor > New query > paste > Run).
-- Safe to re-run: every object uses IF NOT EXISTS / OR REPLACE.

-- ---------------------------------------------------------------
-- Teams: Cleary, every opponent, and later every team at every level
-- ---------------------------------------------------------------
create table if not exists teams (
  id            text primary key,           -- slug, e.g. 'cleary'
  name          text not null,              -- 'Cleary'
  short_name    text,
  level         text not null,              -- 'NAIA' | 'JUCO' | 'NCAA D1' | 'NCAA D2' | 'NCAA D3'
  njcaa_div     text,                       -- 'D1' | 'D2' | 'D3' (JUCO only; used as a filter later)
  conference    text,
  stats_site    text,                       -- base URL of the team's athletics site
  platform      text,                       -- 'presto' | 'sidearm'
  presto_slug   text,                       -- PrestoSports team slug, e.g. 'clearymi'
  logo_url      text,
  is_cleary     boolean default false,
  updated_at    timestamptz default now()
);

-- ---------------------------------------------------------------
-- Players (one row per player per team; transfers get a new row and are linked by person_id)
-- ---------------------------------------------------------------
create table if not exists players (
  id            text primary key,           -- '<team_id>:<name-slug>'
  person_id     text,                       -- links the same person across teams (transfers)
  team_id       text references teams(id),
  name          text not null,              -- 'Ryan Lieng'
  first_name    text,
  last_name     text,
  number        text,
  position      text,
  class_year    text,
  throws        text,
  bats          text,
  height        text,
  weight        text,
  hometown      text,
  photo_url     text,
  updated_at    timestamptz default now()
);
create index if not exists players_team_idx on players(team_id);

-- ---------------------------------------------------------------
-- Games (one row per box score)
-- ---------------------------------------------------------------
create table if not exists games (
  id            text primary key,           -- box score file id, e.g. '20260419_al30'
  season        int not null,               -- spring year, e.g. 2026
  game_date     date,
  away_team_id  text references teams(id),
  home_team_id  text references teams(id),
  away_name     text,
  home_name     text,
  away_score    int,
  home_score    int,
  innings       int,
  location      text,
  box_url       text,
  updated_at    timestamptz default now()
);
create index if not exists games_season_idx on games(season);

-- ---------------------------------------------------------------
-- Pitching line for one pitcher in one game (from the box score)
-- ---------------------------------------------------------------
create table if not exists pitching_lines (
  game_id       text references games(id) on delete cascade,
  player_id     text references players(id),
  team_id       text references teams(id),
  opponent_id   text references teams(id),
  season        int not null,
  game_date     date,
  appearance_order int,                     -- 1 = starter
  started       boolean default false,
  decision      text,                       -- 'W' | 'L' | 'S' | null
  outs          int default 0,              -- innings pitched stored as outs (5.2 IP = 17)
  h int default 0, r int default 0, er int default 0,
  bb int default 0, so int default 0, hr int default 0,
  wp int default 0, hbp int default 0,
  bf int, ab int,
  pitches int, strikes int,
  source        text default 'website',
  primary key (game_id, player_id)
);
create index if not exists pitching_lines_player_idx on pitching_lines(player_id);

-- ---------------------------------------------------------------
-- Season pitching totals for players we don't have box scores for
-- (other teams' cumulative stats pages; used for percentile pools)
-- ---------------------------------------------------------------
create table if not exists pitching_seasons_external (
  player_id     text references players(id),
  team_id       text references teams(id),
  season        int not null,
  level         text not null,
  app int, gs int, w int, l int, sv int,
  outs int, h int, r int, er int, bb int, so int, hr int,
  hbp int, wp int, ab int, bf int,
  source_url    text,
  updated_at    timestamptz default now(),
  primary key (player_id, season)
);
create index if not exists pse_level_season_idx on pitching_seasons_external(level, season);

-- ---------------------------------------------------------------
-- NAIA postseason teams (Opening Round + World Series), for the playoff comparison pool
-- ---------------------------------------------------------------
create table if not exists playoff_teams (
  season   int not null,
  level    text not null default 'NAIA',
  team_id  text references teams(id),
  team_name text not null,
  primary key (season, level, team_name)
);

-- ---------------------------------------------------------------
-- Percentiles, computed by the daily job
-- pool examples: 'NAIA', 'NAIA Playoff (2021+)', later 'JUCO', 'NCAA D3', 'NCAA D2', 'NCAA D1'
-- ---------------------------------------------------------------
create table if not exists percentiles (
  player_id   text references players(id),
  season      int not null,
  pool        text not null,
  stat        text not null,                -- 'era', 'k_pct', ...
  value       numeric,
  percentile  int,                          -- 0-100, higher is always better
  pool_size   int,
  updated_at  timestamptz default now(),
  primary key (player_id, season, pool, stat)
);

-- ---------------------------------------------------------------
-- In-house stats from game charts (Phase 2). Kept flexible until the chart redesign is final.
-- ---------------------------------------------------------------
create table if not exists chart_uploads (
  id           uuid primary key default gen_random_uuid(),
  game_id      text references games(id),
  image_path   text,                        -- Supabase Storage path
  status       text default 'pending',      -- pending | parsed | confirmed
  parsed_json  jsonb,
  uploaded_by  text,
  created_at   timestamptz default now()
);

create table if not exists inhouse_pitches (
  id           bigserial primary key,
  upload_id    uuid references chart_uploads(id) on delete cascade,
  game_id      text references games(id),
  player_id    text references players(id),
  inning       int,
  batter       text,
  pitch_num    int,                         -- pitch number in the at-bat
  balls        int, strikes int,            -- count before the pitch
  pitch_type   text,                        -- FB, CB, SL, CH, ...
  result       text,                        -- ball, called, swinging, foul, in play ...
  velo         numeric,
  zone         text,
  extra        jsonb                        -- anything else the chart tracks
);

-- ---------------------------------------------------------------
-- Season totals view: one row per pitcher per season (website box scores)
-- ---------------------------------------------------------------
create or replace view pitching_seasons as
select
  pl.player_id,
  pl.team_id,
  pl.season,
  count(*)                                   as app,
  count(*) filter (where pl.started)         as gs,
  count(*) filter (where pl.decision = 'W')  as w,
  count(*) filter (where pl.decision = 'L')  as l,
  count(*) filter (where pl.decision = 'S')  as sv,
  sum(pl.outs) as outs, sum(pl.h) as h, sum(pl.r) as r, sum(pl.er) as er,
  sum(pl.bb) as bb, sum(pl.so) as so, sum(pl.hr) as hr, sum(pl.wp) as wp, sum(pl.hbp) as hbp,
  sum(pl.bf) as bf, sum(pl.ab) as ab,
  sum(pl.pitches) as pitches, sum(pl.strikes) as strikes
from pitching_lines pl
group by pl.player_id, pl.team_id, pl.season;

-- ---------------------------------------------------------------
-- Read access for the website (anon key). Writes only from the daily job (service key).
-- ---------------------------------------------------------------
alter table teams                     enable row level security;
alter table players                   enable row level security;
alter table games                     enable row level security;
alter table pitching_lines            enable row level security;
alter table pitching_seasons_external enable row level security;
alter table playoff_teams             enable row level security;
alter table percentiles               enable row level security;
alter table chart_uploads             enable row level security;
alter table inhouse_pitches           enable row level security;

-- The website (anon) can read; the daily job (service_role) can do everything.
grant usage on schema public to anon, authenticated, service_role;
grant select on all tables in schema public to anon, authenticated;
grant all on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
alter default privileges in schema public grant select on tables to anon, authenticated;
alter default privileges in schema public grant all on tables to service_role;

do $$
declare t text;
begin
  foreach t in array array['teams','players','games','pitching_lines','pitching_seasons_external',
                           'playoff_teams','percentiles','chart_uploads','inhouse_pitches']
  loop
    if not exists (select 1 from pg_policies where tablename = t and policyname = 'public read') then
      execute format('create policy "public read" on %I for select using (true)', t);
    end if;
  end loop;
end $$;
