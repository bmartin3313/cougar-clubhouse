# Cougar Clubhouse

Baseball Reference meets Baseball Savant, for Cleary Baseball and its opponents.

- **site/**: the website (GitHub Pages). Staff page, a page for each pitcher with percentile bars, season tables and a game log.
- **scraper/**: the daily job. Reads Cleary's box scores and roster, and opponents' season stats pages, then computes percentiles.
- **supabase/schema.sql**: the database. Run it once in Supabase.
- **config/teams.json**: which teams to track, their stats pages, and settings (refresh window, innings minimums, playoff seasons).

## One-time setup

1. **Supabase**: create a project named `cougar-clubhouse`. Open SQL Editor, paste `supabase/schema.sql`, and click Run.
2. **GitHub secrets** (repo > Settings > Secrets and variables > Actions):
   - `SUPABASE_URL`: Supabase > Settings > API > Project URL
   - `SUPABASE_SERVICE_KEY`: Supabase > Settings > API > secret key (sb_secret_..., keep this one private)
3. **Website keys**: put the Project URL and the publishable key (sb_publishable_...) in `site/config.js`. The anon key is fine to publish, because it can only read.
4. **GitHub Pages**: repo > Settings > Pages > Source: **GitHub Actions**.
5. **First load**: Actions > *Daily stats refresh* > Run workflow > mode **backfill**. This pulls the 2022 through 2026 seasons.

After that, the refresh runs every morning from Feb 1 to Jun 30. You can also run it by hand at any time from the Actions tab.

## Roadmap

1. Cleary pitchers: website stats, player pages, game logs ✅ built
2. Game-chart photo upload, read by AI, which fills in the in-house stats
3. Every opponent's staff, plus percentiles vs NAIA and vs NAIA playoff teams (2021+)
4. All of NAIA
5. JUCO (one group, NJCAA division stored as a filter), then NCAA D3, D2 and D1
6. Hitters, and the transfer recruiting tool
