# Social calendar: plan

Last updated 2026-12-18. This is the living plan: decisions, open questions and next steps.
How to *use* the tool is in `README.md`.

## Problem

Venues in and around Boston each keep their own calendar, and combined listings are full of
junk. The goal is one place, Google Calendar, that shows the things I'd actually go to, sorted
by category and with favorites marked.

## Where things stand

Built and tested locally, **not yet live**. Website build step 1 (DynamoDB) is done.

- 12 sources are working, giving about 630 upcoming events with known times across 6
  categories.
- Events are saved to DynamoDB on AWS, or `.data/events.json` locally, with first-seen dates
  and a "gone" status.
- Publishing to Google Calendar has been removed.
- The Ticketmaster sources are on hold (see Decisions).

| Category | Sources |
|---|---|
| Comedy | Goofs, Laugh Boston, Wilbur and Chevalier (shared with other categories) |
| Sports | Red Sox (MLB feed), Bruins (NHL feed) |
| Live Music | Big Night Live, Fenway concerts, Wilbur and Chevalier |
| Theater | Broadway In Boston (Opera House only), Boston Ballet |
| Trivia | TriviaNearMe (nearby towns, 2 weeks ahead), Winter Hill (typed in by hand) |
| Other | Leftovers from the Wilbur and Chevalier |

**On hold (need a Ticketmaster key of our own):** Celtics, Orpheum, House of Blues,
MGM Music Hall, Gillette concerts.

## How it works

```
EventBridge Scheduler (6am Boston time)
        │
        ▼
Lambda ──► each source's page or feed ──► filter (dates, exclusions, unknown times)
        │                                    │
        │                                    ▼
        │                          pick a category, mark favorites
        │                                    │
        ▼                                    ▼
Parameter Store                  Google Calendar API: one calendar per category
(Google login, keys,             (add / update / remove only what changed)
 calendar ids)
        │
        └──► email via SNS if a source breaks or the run crashes
```

Everything you'd normally change is in `config.toml`: categories, sources, keywords,
favorites and exclusions.

## Storage: do we need a database?

**Not yet. Google Calendar already serves as the store.** Each event is saved with:

- **A stable id** built from the source and the source's own id for the event. The same show
  maps to the same calendar entry every day.
- **A fingerprint of its contents**, in a private field on the event. If a venue changes the
  time or title, the fingerprint changes and the entry is updated in place. Otherwise nothing
  is sent.
- **The source's name**, so events from a broken source are left alone, and events dropped
  by a working source are removed.

So updates work today without a database. The only other stored data is the calendar ids and
logins, kept in Parameter Store.

**Where a small database would earn its keep.** If we want any of these, add one DynamoDB
table (free at this size):

| Feature | Why Google alone can't do it |
|---|---|
| "Newly announced" digest | Needs to know when each event was *first seen* |
| Keep "not interested" through a reschedule | A reschedule can give the event a new id, so a deleted show could come back |
| Source health over time | Needs history, e.g. "Goofs returned 0 events 3 days running" |
| Avoid re-asking an AI to categorize | Only if we add AI categorization (see below) |
| Price drops or sold-out changes | Needs the previous value |

Recommendation: stay database-free until we commit to one of these. The digest is the most
likely trigger.

## Is this the right design?

Mostly yes, for one person and roughly 20 sources:

- **Lambda plus a schedule** costs about nothing, and there's no server to look after.
- **Writing to Google directly**, rather than publishing a feed for Google to subscribe to,
  means changes show up within minutes instead of 12–24 hours.
- **The weak spot is the sources, not the plumbing.** Every venue site is a reader that can
  break when the venue redesigns. The defenses so far:
  - Sites with structured data are preferred.
  - A broken source keeps its existing events.
  - Zero results counts as a failure.
  - Problems trigger an email.

**Alternatives considered and set aside:**
- An event API like Ticketmaster for everything: it doesn't cover small clubs like Goofs, and
  it needs a key.
- A full web app with its own database: more to run, and Google Calendar already is the app.

## Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-12-18 | Build rather than use FanFeed, Calico, etc. | Nothing combined small venues with Google sync |
| 2026-12-18 | One Google Calendar per category | Each can be switched on and off; less clutter |
| 2026-12-18 | Google permission limited to calendars the app creates | It can't see personal calendars |
| 2026-12-18 | Keep all Goofs shows, including "Secret Headliner" | User preference |
| 2026-12-18 | Hide events with no start time; keep multi-day theater runs | Less clutter; runs are deliberate |
| 2026-12-18 | Opera House via Broadway In Boston and Boston Ballet | Works without Ticketmaster |
| 2026-12-18 | Broadway and ballet shown as one block per run | Avoids 48 separate Nutcracker entries |
| 2026-12-18 | Trivia limited to nearby towns and 2 weeks ahead | About 65 bars a week; more would swamp the calendar |
| 2026-12-18 | Not using Crossroads' Ticketmaster key | It belongs to Crossroads; needs our own key |
| 2026-12-18 | Dropped ESPN (Celtics), JamBase and Gillette's site | Their terms forbid automated access |
| 2026-12-18 | Bruins stay on the NHL feed for now | Public, keyless feed; terms are a gray area; revisit |
| 2026-12-18 | The website is the product; Google gets "add to calendar" links only | Solves clutter; removes the Google API and its tokens |
| 2026-12-18 | Sign in with Google (name and email only), restricted to my email | No passwords; simplest secure option |
| 2026-12-18 | DynamoDB for events and personal flags | Needed for stars, hides, "new this week" and learning |

## Open questions

1. What time is Winter Hill's Thursday trivia? It's hidden until we know.
2. Should Big Night Live's dance parties (Bingo Loco, Shrek Rave…) go to Other?
3. Ticketmaster: get our own key, or leave those five sources out?
4. How should the calendars be used day to day? See "Fighting clutter".
5. Website address: the free CloudFront address, or a custom domain?
6. Past events: delete them, or keep a "been to" history?

## Proposal: a small website backed by DynamoDB

**Decided (2026-12-18):** the website is the product. Google Calendar becomes a one-tap
**"Add to my calendar"** export per event, not something we publish to.

```
Daily Lambda (collect, as now) ──► DynamoDB: events, first/last seen, my stars, hides, going
                                          │
                                          ▼
                     Small API (Lambda function URL): checks Google sign-in
                                          │  events list; save star, hide, going
                                          ▼
                     Static website (S3 + CloudFront), phone-first
                       search · filter · tonight / this weekend · new this week
                       each event: [Add to Google Calendar] [.ics] [★] [hide]
```

**Choices and recommendations:**

| Question | Recommendation | Why |
|---|---|---|
| Calendar export | A Google "add event" link with details filled in, plus a `.ics` download | No Google permissions or tokens at all; works for any calendar app |
| Sign-in | "Sign in with Google" button; the API accepts only my email | No password; only name and email are requested, so no "unverified app" warning; no Cognito |
| Checking sign-in | The API checks the Google sign-in token on each request, with Google's signing keys or Google's token-check service | A few lines of code; low traffic |
| Who can see it | The whole site behind sign-in; events come through the API | Keeps stars and hides private; it's still simple |
| Database | One DynamoDB table: an item per event, and an item per flag | Free tier; first-seen dates give "new this week" |
| Front end | One page, plain HTML and JavaScript; no build step | Easy to change |
| Cost | About $0 (S3, CloudFront, DynamoDB, Lambda free tiers); a custom domain is about $1/month, optional | |

**What changes in today's code:**
- Removed: publishing to Google Calendar (`google.py`, `sync.py`), the Google sign-in
  scripts, and the stored calendar ids. That's the most fragile part of the current build.
- Kept: every source, categories, favorites, exclusions, the hide-unknown-times rule and the
  failure emails.
- New: writing to DynamoDB (add, update, mark gone), the API, and the website.

**"Learning" features, now that stars and hides are recorded:**
1. Suggested stars: rank events by venue, category and performer, based on what I've starred
   and hidden. Simple counting first; an AI can come later.
2. Follow a performer: star a comedian or band once, and their future shows anywhere get
   flagged.
3. "New this week": newly announced events that match my taste.
4. Optional subscription link for starred events only, a private calendar feed URL that
   Google refreshes about once a day. It needs no Google permissions either.

**Build order:**
1. DynamoDB in place of Google publishing; the daily run keeps it current.
2. API and "Sign in with Google".
3. Website: search, filters, tonight/weekend views, add-to-calendar.
4. Stars, hides, "new this week".
5. Learning features.

## Fighting clutter

About 700 events is a lot. In rough order of value:

1. **Favorites calendar.** A seventh calendar holding only starred events, kept on all the
   time, with category calendars switched on only when browsing.
2. **"Up this week" calendar or email.** The next 7 days of favorites and new announcements.
   An email needs the database (first-seen dates).
3. **Follow performers, not just venues.** Star a comedian or band anywhere they play. This
   uses the existing `favorites` list.
4. **Thin out the busiest sources.** For example, only weekend Goofs shows, or trivia only at
   favorite bars.
5. **Smarter categories.** Swap keyword rules for an AI (Claude) to categorize mixed venues
   like the Wilbur. Cost is pennies a month if results are cached.

## Other things to consider

- **Ticket on-sale alerts.** Often more useful than the show date itself. Needs Ticketmaster
  or each venue's announcement pages.
- **Same show listed twice.** If two sources ever overlap (e.g. a venue site and Ticketmaster),
  match on venue, time and title.
- **Sharing.** Each category calendar can be shared with friends from Google Calendar settings.
- **Version control.** The project isn't a git repo yet. It should be before deploying.
- **Tests on real pages.** Save one copy of each site's page and test against it, so a site
  change shows up as a failing test, not a 6am email.
- **Politeness.** Each site is fetched once a day, a few pages at a time, with an honest
  user agent.
- **Cost.** AWS: effectively $0 (Lambda, Scheduler, Parameter Store and SNS free tiers).
  Google: free.

## Next steps

1. `git init` so the change to the website is tracked.
2. Follow the website build order above, starting with DynamoDB.
3. Deploy, then use it for a week or two and tune categories, exclusions and favorites.
