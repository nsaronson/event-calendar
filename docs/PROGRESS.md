# Go Do Something: progress

Last updated 2026-12-23. Decisions and their reasons are in `PLAN.md`; how to use
and deploy it is in `README.md`.

## Status

- **On AWS** (us-east-1) since 2026-12-19, at https://godosmth.com since 2026-12-21 (nathancalendar.com redirects there). The first sync
  there took 140 seconds and every source worked. It runs by itself at 6am.
- Also runs on this computer at http://localhost:8000. The two don't share changes;
  the AWS site is the main one.
- About 2,780 upcoming events from 55 sources. A full sync takes 1 to 2
  minutes. 158 automated tests pass.
- Pushing to `main` publishes the site, once the tests pass. Changes get there by pull
  request (`CLAUDE.md`).

## Done

**Collecting**
- Sources by type:
  - Comedy: Goofs, Laugh Boston, Comedy Studio, Improv Asylum, the Wilbur, Chevalier
  - Music: Sinclair, Passim, Lizard Lounge, Middle East, Lilypad, Cantab, the Jungle,
    Big Night Live, Fenway concerts, Aeronaut (Eventbrite and its own calendar), Lamplighter, the Druid, Global Arts Live,
    Handel and Haydn
  - Theater: Boch Center, Broadway In Boston, Boston Ballet, Huntington, Emerson Colonial (BosTix), A.R.T.,
    Lyric Stage, the Rockwell, Central Square Theater
  - Film: Brattle, Coolidge, Harvard Film Archive, Capitol Theatre (Arlington), Somerville
    Theatre (also concerts and stage shows), AMC Assembly Row and Kendall Square Cinema
    (through SerpApi), Mugar Omni Theater (feature films only)
  - Concerts and events: Crystal Ballroom, and through SerpApi (dates only, not every show)
    MGM Music Hall, House of Blues, Paradise, Brighton Music Hall, City Winery, Scullers
  - Sports: Red Sox, Bruins
  - Trivia, games and community: TriviaNearMe, Winter Hill, Remnant, Side Quest, Mighty
    Squirrel, ICA, Somerville city calendar, Somerville Winter Farmers Market, the Cambridge
    and Somerville public libraries
  - Books: Harvard Book Store, Brookline Booksmith
- Obeys robots.txt and goes slowly, one request at a time per site.
- Saves each source as it finishes. A broken source keeps its old events and
  triggers an alert email: what failed first, in plain words, then a short summary.

**The site**
- Dashboard, for the owner: last update, source health, events added by hand, published
  lists, reminders, adding sources.
- Anyone can browse events; personal features appear after signing in, which anyone with
  a Google account can do.
- Lists of picks: anyone signed in can make one, with notes, and publish it as a link.
- Four tabs: Do Smth, Say Smth, Somewhere and Saved (Saved needs a sign-in). For you is set aside for now.
- Filter bar: Category, Time, Where. Categories and areas can each be included or
  excluded. Dates are chosen in the row at the top, and there's a map.
- Somewhere: venues (own search), favorites, and everything hidden. Venues grouped by event type or by area, with a grid that doubles as a filter.
- Nine categories: Comedy, Sports, Live Music, Theater, Trivia, Film, Games & Socials,
  Community, Other. They sit under Play, Listen, Watch and Explore.
- Star, Going, Favorite and Hide, for an event, a series or a venue. Hiding
  offers Undo.
- Repeating events show once; opening one lists every date.
- Add to calendar, a private calendar feed, directions, distance from home.
- Add a source, a weekly event or a reminder from the site.

**Keeping data safe**
- Saves are locked and replaced whole, one change at a time, with 14 daily backups
  in `.data/backups/`.

## Next

- If sign-in doesn't work at `https://godosmth.com`, check it's in the Google client's
  *Authorized JavaScript origins*.
- Run `scripts/deploy.sh` only after changing `template.yaml` or `.secrets/` (README,
  "Deploying to AWS").

## Waiting on a decision or a key

- **Ticketmaster key** (free, developer.ticketmaster.com): would add the Celtics,
  Orpheum and Gillette concerts, and the shows and times Google misses at MGM Music Hall,
  House of Blues, Paradise and Brighton Music Hall.
- **Venue newsletters by email**: needs a domain, and a choice between AI parsing
  (small cost) and simple pattern matching (misses a lot).
- **SeatGeek**: key saved but unused; its terms bar storing the data.
- **Winter Hill trivia**: hidden until we know the start time.

## Known gaps

- A Huntington run whose dates differ between its site and BosTix shows as a date range, with no
  showtimes. The Emerson Colonial has only the shows posted on BosTix.
- Can't be read automatically: Symphony Hall, Royale and Porter Square Books.
  (Handel and Haydn covers part of Symphony Hall.) Each is saved as a reminder (`./run.sh reminders --live`).
- A venue that changes its name completely has to be favorited or hidden again.
- To fix later: Passim's Open Mic and the Comedy Studio's Free Comedy Open-Mic are sometimes merged
  as one show, being close by at the same time. Which one is kept can change between syncs (seen on
  three dates), which could send a false "no longer listed" email.
