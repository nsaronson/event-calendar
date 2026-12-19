# Event Calendar: progress

Last updated 2026-12-19. Decisions and their reasons are in `PLAN.md`; how to use
and deploy it is in `README.md`.

## Status

- **Works on this computer** at http://localhost:8000, with Google sign-in.
- **Not on AWS yet.** The template validates and the package builds, but nothing
  has been deployed, so the AWS parts are untested for real.
- About 2,060 upcoming events from 35 sources. A full sync takes 1 to 2
  minutes. 80 automated tests pass.

## Done

**Collecting**
- Sources by type:
  - Comedy: Goofs, Laugh Boston, Comedy Studio, Improv Asylum, the Wilbur, Chevalier
  - Music: Sinclair, Passim, Lizard Lounge, Middle East, Lilypad, Cantab, the Jungle,
    Big Night Live, Fenway concerts, Aeronaut, Lamplighter, the Druid
  - Theater: Boch Center, Broadway In Boston, Boston Ballet, Huntington, A.R.T.,
    Lyric Stage, the Rockwell
  - Film: Brattle, Coolidge, Harvard Film Archive
  - Sports: Red Sox, Bruins
  - Trivia and community: TriviaNearMe, Winter Hill, ICA, Somerville city calendar,
    Somerville Winter Farmers Market
- Obeys robots.txt and goes slowly, one request at a time per site.
- Saves each source as it finishes. A broken source keeps its old events and
  triggers an alert (the alert emails need AWS).

**The site**
- Four tabs (All, For you, Mine, Venues), each with its own search and filters.
- Filter bar: Category, When, Where, More (price, hidden things).
- Eight categories: Comedy, Sports, Live Music, Theater, Trivia, Film, Community, Other.
- Star, Going, Favorite and Hide, for an event, a series or a venue. Hidden venues
  fold away in Venues.
- Repeating events show once; opening one lists every date.
- Add to calendar, a private calendar feed, directions, distance from home.
- Add a source, a weekly event or a reminder from the site.

**Keeping data safe**
- Saves are locked and replaced whole, one change at a time, with 14 daily backups
  in `.data/backups/`.

## Next: deploy to AWS

1. Run `scripts/deploy.sh` (see "Deploying to AWS" in the README). It prints the
   site address.
2. Add that address to the Google client's *Authorized JavaScript origins*.
3. Run `./scripts/copy-local-data.sh` once, to copy events, stars and hidden venues.
4. Click the links in the two kinds of email AWS sends (alerts, and sending address).
5. Check it: sign in, favorite something, reload, and look at Settings > Source
   health after the first 6am sync. Some venue sites may treat AWS differently from
   a home connection.

After that, use the AWS site as the main one: changes on this computer and on AWS
don't sync with each other.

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
- Can't be read automatically: City Winery, Emerson Colonial, Crystal Ballroom,
  Somerville Theatre, Symphony Hall, Royale, Scullers, several bookstores and the
  libraries. Each is saved as a reminder (`./run.sh reminders`).
- A venue that changes its name completely has to be favorited or hidden again.
