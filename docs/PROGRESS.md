# Go Do Something: progress

Last updated 2026-12-19. Decisions and their reasons are in `PLAN.md`; how to use
and deploy it is in `README.md`.

## Status

- **On AWS** (us-east-1) since 2026-12-19, at https://godosmth.com since 2026-12-21 (nathancalendar.com redirects there). The first sync
  there took 140 seconds and every source worked. It runs by itself at 6am.
- Also runs on this computer at http://localhost:8000. The two don't share changes;
  the AWS site is the main one.
- About 2,060 upcoming events from 35 sources. A full sync takes 1 to 2
  minutes. 119 automated tests pass.

## Done

**Collecting**
- Sources by type:
  - Comedy: Goofs, Laugh Boston, Comedy Studio, Improv Asylum, the Wilbur, Chevalier
  - Music: Sinclair, Passim, Lizard Lounge, Middle East, Lilypad, Cantab, the Jungle,
    Big Night Live, Fenway concerts, Aeronaut (Eventbrite and its own calendar), Lamplighter, the Druid
  - Theater: Boch Center, Broadway In Boston, Boston Ballet, Huntington, A.R.T.,
    Lyric Stage, the Rockwell
  - Film: Brattle, Coolidge, Harvard Film Archive, Capitol Theatre (Arlington), Somerville
    Theatre (also concerts and stage shows)
  - Concerts and events: Crystal Ballroom
  - Sports: Red Sox, Bruins
  - Trivia and community: TriviaNearMe, Winter Hill, ICA, Somerville city calendar,
    Somerville Winter Farmers Market
- Obeys robots.txt and goes slowly, one request at a time per site.
- Saves each source as it finishes. A broken source keeps its old events and
  triggers an alert email: what failed first, in plain words, then a short summary.

**The site**
- Dashboard, for the owner: last update, source health, reminders, adding sources.
- Anyone can browse events; personal features appear after signing in.
- Three tabs (All, For you, Sources; visitors see All and Sources), plus Saved in the profile menu, each with its own search and filters.
- Filter bar: Category, When, Where, Price. Categories and
  areas can each be included or excluded.
- Sources: weekly events typed in by hand (editable by the owner), venues (own search), favorites, and everything hidden. Venues grouped by event type or by area, with a grid that doubles as a filter.
- Eight categories: Comedy, Sports, Live Music, Theater, Trivia, Film, Community, Other.
- Star, Going, Favorite and Hide, for an event, a series or a venue. Hiding
  offers Undo.
- Repeating events show once; opening one lists every date.
- Add to calendar, a private calendar feed, directions, distance from home.
- Add a source, a weekly event or a reminder from the site.

**Keeping data safe**
- Saves are locked and replaced whole, one change at a time, with 14 daily backups
  in `.data/backups/`.

## Next

1. Add `https://godosmth.com` to the Google client's *Authorized JavaScript
   origins*, then sign in on the site.
2. Click the links in the two kinds of email AWS sends (alerts, and sending address).
3. After any change, rerun `scripts/deploy.sh` (README, "Deploying to AWS").

## Waiting on a decision or a key

- **Ticketmaster key** (free, developer.ticketmaster.com): would add the Celtics,
  House of Blues, MGM Music Hall, Orpheum and Gillette concerts. Paradise and
  Brighton Music Hall are also only on Ticketmaster and would need adding.
- **Venue newsletters by email**: needs a domain, and a choice between AI parsing
  (small cost) and simple pattern matching (misses a lot).
- **SeatGeek**: key saved but unused; its terms bar storing the data.
- **Winter Hill trivia**: hidden until we know the start time.

## Known gaps

- Broadway In Boston, Boston Ballet and the Huntington have date ranges only, no
  showtimes.
- Can't be read automatically: City Winery, Emerson Colonial,
  Symphony Hall, Royale, Scullers and Porter Square Books.
  (Handel and Haydn covers part of Symphony Hall.) Each is saved as a reminder (`./run.sh reminders --live`).
- A venue that changes its name completely has to be favorited or hidden again.
