# Go Do Something

Every morning at 6:00 (Boston time) this collects events from the venues and
teams in `config.toml` into a DynamoDB table. A small website lets you browse
them: Tonight, This weekend, Upcoming, New, Starred and Been to views, plus
search, category filters, distance from your home address, star, hide and
going, and lists of picks to share. Repeating events (weekly trivia, multi-night runs) are spotted
automatically, and you can hide one date, a whole series, or a venue. Each event has
"Add to Google Calendar" and `.ics` buttons. Anyone can sign in with a
Google account, and make lists of events to share.

Progress and next steps: `docs/PROGRESS.md`. Plans and decisions: `docs/PLAN.md`.

## Everyday use
Edit `config.toml`, then:

    ./run.sh preview            # show what would be saved
    ./run.sh preview wilbur     # just one source
    ./run.sh sync               # save to .data/ on this computer
    ./scripts/serve.sh          # the website at http://localhost:8000 (no sign-in locally)
    ./run.sh test

- If a site breaks, its saved events stay and you get an email.
- An event a venue stops listing is marked "gone", not deleted.
- Events are deleted a year after they happen; ones you marked "going" are kept
  in your Been to history permanently.
- Every source is a venue's or listing site's own public page or feed whose
  terms allow this kind of personal, low-volume use. Gillette Stadium's,
  JamBase's and ESPN's terms forbid automated access, so they are not used.

## Who sees what
Anyone can browse the events (All and Venues, with search and filters). Stars,
Going, Saved, hidden things, distance and Profile need a
sign-in. Everyone gets the same list of events (`/api/public/events`), which has nothing
personal in it; signed in, your own things come separately (`/api/mine`) and the page adds
them. The list is made once, when the sync ends or whenever events are next asked for after
a change, and kept ready in the Flags table (`social_calendar/prebuilt.py`). Without that
copy the site still works, only slower. CloudFront keeps the list for 10 minutes, then shows
that copy for up to an hour while it fetches a new one, so visitors can be an hour behind a
sync. Signed in, you always get the current one. A published list
(`/api/public/lists/<id>`) is the one other thing visitors can read. The preview pages for links show only what's in those two. Lists are kept apart
from stars and hides, and the owner's email is never sent out.

**Anyone with a Google account can sign in**, once the Google project is published (see
"Deploying to AWS"). They get their own stars, favorites and lists. The Dashboard stays with
`ALERT_EMAIL`. Change emails go only to the accounts in `SIGNIN_EMAILS`, since Amazon SES
sends only to addresses it has verified; nobody else sees that setting.

**Published lists** are on the Dashboard under Lists, with who made each. Take down removes one from
view and stops it being published again until you choose Allow again. Readers can use "Report this
list", which arrives in the Dashboard with the other notes. A person can have 20 lists.

## What the site does for you
- **Opens on Upcoming, the next 14 days.** The row at the top of All is the one place to
  choose dates: Upcoming, Tonight (from 5 PM), This weekend, Later, or Pick dates
  (tomorrow, weeknights, a from/to range and so on). Each day opens with a few
  picked events in time order (Daytime, Evening and Late at weekends; from 5 PM on weekdays).
  Above them are closed lines for Trivia and what's on every week; below, one for each kind of
  everything else, the movies (each film, then its theaters and times) and events with no time
  listed. Goofs and anything you've saved, favorited or are going to always show; trivia
  you've saved is named first on its line. A day's events are chosen once and stay put while
  the page is open, so a thumb never moves anything. Searching or picking a category lists
  everything in time order instead. Later puts one-off shows first
  and leaves weekly events out until you ask. A search that finds nothing in these dates
  says how many matches there are on others.
- **Search** (`site/search.js`) goes by word: each word typed must begin a word in the title,
  venue, neighborhood, city, category or details, in any order. Capitals, accents, punctuation
  and hyphens don't matter. Everyday words find a kind of event too ("stand-up" finds comedy,
  "free" what costs nothing; the list is `SEARCH_KINDS`, at the top of that file). A word found nowhere is
  taken for a misspelling, and the page says "Showing results for karaoke". Street addresses
  count only if nothing else matches or the search looks like one ("harvard st", "328 broadway").
  Descriptions count least: by whole word, and not for the name of a kind of event.
- **Which events come first** (`site/picks.js`): `pickDay` chooses a short, varied set for each part
  of a day and leaves the rest to be folded. Rare things score highest (one date, a run opening or
  closing, a film at few theaters), and each one chosen lowers the score of others in its category
  or at its venue, and slightly of those starting around the same time. Weekly
  events stay folded, except comedy, where who's on isn't listed. A library's own classes and
  clubs only fill a place nothing else could. `site/day.js` turns a
  day's shows into the rows it asks for and says which line each of the rest goes in.
  A day with fewer than four picked is filled up to four from the rest, big releases last;
  what you've hidden is never used.
- **Map** (All → Map): the events your filters leave, one marker per place, with the
  places listed beside it. It follows the same dates. The background
  comes from [OpenFreeMap](https://openfreemap.org) (free, no key, OpenStreetMap data) and
  is only requested once Map is opened; MapLibre, which draws it, is in `site/vendor/`.
- **Tabs**: Do Smth (every upcoming event, with a 2-week strip to jump to a day),
  Saved (Events: going, saved, favorites,
  been to; and your Lists), Somewhere (every venue) and Say Smth (anyone can leave a suggestion or a note; the owner
  reads them in the Dashboard).
- **Light or dark**: the moon (or sun) at the top right switches; on phones it's in the
  account menu, or under the gear (with Sign in and How this works) if you're not signed in. It starts light, whatever the device is set to,
  and this browser remembers your choice.
- **Filter bar**: Category, Time (when it starts), Where (cities and
  neighborhoods, plus distance from home).
  Each button shows its current value. Every tab keeps its own filters and search.
- **Links**: what Do Smth is filtered to is in its address, such as
  `#events?category=comedy&where=somerville&when=weekend`, and a venue has its own, such as
  `#venue/the-druid`. Share, beside Clear filters, copies it (or opens a phone's share sheet).
  "weekend" means the coming one for whoever opens it; picked dates that have passed fall back to Upcoming. Distance from
  home and anything liked, hidden, saved or favorited are never in a link.
  Share on an event, and Copy link on a list, give `/api/public/event/<id>` and `/api/public/list/<id>`:
  small pages that show a name and details when texted, then open the event or list (`social_calendar/previews.py`).
- **Include or exclude** (Category and Where): tap a name for only that, or
  Exclude for everything but that. A neighborhood's own choice beats its city's,
  so you can have Cambridge but not Inman Square.
- **Colors**: each category has its own, always beside its icon and name; Play, Listen, Watch
  and Explore have theirs for their headings (`color` and `category_groups` in `config.toml`).
- **Somewhere** has sections whose groups fold away (this browser remembers
  which; Collapse all does every group at once). Venues: every venue, with its own search,
  grouped by event type or by area (city, then neighborhood), and sorted within each group
  by most events, A–Z, next date or favorites first (this browser remembers); the type × area table
  (under Browse by type and area) is also the filter (a picked city opens into its neighborhoods).
  Picking a venue opens All with just that venue. Favorites and Hidden: everything
  you've favorited or hidden (venues, shows, single events), each with a button to
  undo it. Hidden starts with single events, in day cards that fold like the main
  list's, then repeating shows and venues (by event type); it has its own search.
  Opening something there shows its events even if it's hidden.
- **Only from favorites** (Somewhere → Hidden, or an event's Hide menu): pick a
  category, such as Trivia, to see it only from venues and shows you've favorited.
- **More or less of a category**: signed in, pick just one category in Do Smth and choose
  Less, Balanced or More above the list. It sets how much of that category each day opens
  with, and hides nothing. Somewhere → Hidden lists the ones you've set; Balanced undoes one.
- **Hidden, by day**: in Do Smth each day ends with a closed Hidden part holding what
  you've hidden that day, in time order. Unhiding offers Undo, and says if
  something else (its venue, say) still hides the event.
- **Added by hand** (in the Dashboard): weekly events, including the ones
  typed into `config.toml`, can be added, edited, removed and put back. An event's
  own page has Edit too. Edits are kept with the site's data and win over
  `config.toml` until you use "Undo my edits".
- **Hiding** an event, a series, a film (at every theater) or a venue takes it out of every list and the map;
  a message offers Undo for a few seconds.
- **Lists of picks** (Saved → Lists, or Make a list at the foot of the page): put events of any kind on a list, say why each is worth
  going to, order them, and publish it as a link anyone can open without signing in.
  "Add events" on a list opens Do Smth with an Add button on each row, until you tap Done.
  Adding a repeating event adds only the date you chose; "Select additional showtimes" on the list
  adds others, or all of them (which includes dates added later). Weekly events also offer "Add every date" as you add them.
  "Add your own" puts on something that isn't on the site (a movie at AMC, say); it stays on that list only. Times stay current. Picks with
  no dates left move to Been and gone, or to No longer listed if the venue dropped a date still ahead. "Add to list" is also in an event's details, and "Copy as text" gives
  a version to paste into a message. Drafts are private, and each person sees only their own lists.
  Published changes reach visitors within about a minute.
- **Repeating events**: a "Next date | Every date" switch above the list (All
  tab). Each repeating event's `↻ +N` button opens just that one.
- **Event details**: tap an event for Going, Star, Add to calendar, Directions,
  Favorite and Hide. A repeating event also lists all its dates there, with each
  one's times and notes; pick one to see it in full. The same show twice in a night is one row with both times.
- **What it is**: where the venue's site describes a show, its details start with a short
  excerpt (up to 300 characters, in the venue's own words, without ticket policies and the like;
  see `social_calendar/about.py`). One-off shows also get one line of it in the main list;
  films, trivia and weekly nights don't. Search looks in it too. It comes only from pages the
  sync already reads, so some venues have none.
- **Neighborhoods**: every venue is tagged with its city and neighborhood,
  worked out from its map position (Boston, Cambridge and Somerville
  neighborhood maps; the Census town elsewhere). Fix an odd one in
  `config.toml` under `[neighborhoods]`. Rebuild the maps rarely with
  `scripts/build_areas.py`.
- **Hide from the list**: swipe a row left, or click its ✕, to hide it for that day. The message that follows has Undo, and "Hide every date" for repeating events.
  For a film it's "Hide at all theaters": every theater, date and format, including ones
  added later. Undo that in Somewhere → Hidden, under Films.
  On the third day you hide of the same show, the message asks: "That's 3 days of … hidden. Hide it everywhere?"
  (or "Hide the rest too?"), if it has other dates left. Ignore it and it asks again after three more days, or
  on your next visit. Nothing is hidden everywhere unless you say so.
  Saved and Going events can't be hidden, and stay when their venue, series or film is.
- **Favorites**: open an event → Favorite for its show or venue, or ♡ a venue
  under Somewhere. They're listed in Saved, and under Somewhere to remove.
- **Stays signed in** for 30 days after one Google sign-in. Profile menu → Sign out.
- **Calendar feed** (Profile): subscribe once in Google Calendar; your saved
  and going events stay in sync, including time changes and cancellations.
  "Make a new link" retires the old one.
- **Change emails**: if something you saved or are going to changes time,
  is renamed, moves or disappears from the venue's listing, you get one email
  listing the changes. Off switch in Profile.
- **For you** (set aside for now; the code is still there): suggestions from what you've saved and gone to (more dates of
  the same show, the same performer, venues you like).
- **Dashboard** (profile menu, owner only: the `ALERT_EMAIL` account): the last update's
  summary, reminders, adding sources, and source health: when each source last worked and how many
  events it found. If a source suddenly finds far fewer events than usual, its
  saved events are kept and you get an alert; if the lower number holds for 3
  days it's accepted.
- **Duplicates**: the same show from two sources is shown once, preferring the
  venue's own listing.

## Thumbs, saves, favorites and hides
Every event has 👍 and 👎. Each gently shapes what days open with from your next visit: most for
that show, some for its venue, a little for its category (`tasteFor` in `site/day.js`). A show that's
not for you stays in its line but is never picked. The message after a thumb offers the second step,
**Save it too** or **Hide it too**; a lit thumb offers them again. Saved (`star` in the data) keeps that
date in Saved and your calendar feed, emails you if it changes, and can't be hidden; saving or going
also counts as a like. To just tidy up, swipe a row left, or click the ✕ that shows when
you point at it: that hides every time that day, for a film at every theater, and doesn't count as a dislike. Somewhere → Hidden lists every
thumb, to take back.

Saved to your account, not the browser. On this computer they're in
`.data/flags.json`, with a copy from each of the last 14 days it changed in
`.data/backups/` (used automatically if the file is ever damaged). On AWS they're
in the Flags table, with DynamoDB's point-in-time recovery. Names match even if a
venue changes capitals, accents, punctuation or spacing; Somewhere points out any
favorite or hidden name that no upcoming event has.

## Polite collecting
Every request goes through `social_calendar/http.py`, which names the tool in
its user agent, obeys each site's robots.txt (including `*` and `$` rules),
sends one request at a time to each site, at least half a second apart (longer if its robots.txt asks), backs off on errors
(honoring Retry-After), and reads each page at most once per run. A source
whose page is disallowed fails with a clear message instead of reading it.

A sync saves each source as soon as it finishes, so new events show up while
slower sources are still running, and what's already saved stays on the site
throughout. Sources that read one page per show remember what they learned
between runs (Goofs re-reads only new shows and the next two days), which keeps
a full sync to about a minute.

## Eventbrite venues
The Jungle, Aeronaut, Lamplighter, Harvard Book Store, Brookline Booksmith, Side Quest
(Bow Market) and Mighty Squirrel come from Eventbrite's API using your
own key in `.secrets/keys.json` (`{"eventbrite": "..."}`; uploaded to AWS by the
deploy). To add another Eventbrite venue, copy one of their `[sources.*]`
blocks in `config.toml` with the venue's organizer ID (from the organizer link
on any of its Eventbrite event pages). `cities = ["Boston"]` keeps only some of an
organizer's locations.

Aeronaut's free nights (music, trivia, clubs) come from a second source,
`aeronaut-calendar`: the public data file behind the calendar on its own page.
It is marked `backup = true`, so an event on both keeps its Eventbrite listing.

For a monthly night, add `week_of_month = 1` (first such weekday) to a `weekly` source.

## Adding sources from the website
Profile menu → **Dashboard**
- Paste a venue's events page, its home page, or a calendar feed (`.ics`) link.
  The check reads up to 8 pages in at most about 15 seconds, and looks for:
  schema.org event data, a Squarespace events page, a WordPress site using The
  Events Calendar, or a calendar feed linked from the page. From a home page it
  also tries up to two links that look like the events page. **Add source**
  collects what it found straight away and every morning after that. (If a site
  is too slow for that, its events arrive with the next morning's sync.)
- When it can't be added, it says why: nothing upcoming, no start times, a
  widget it can't read, events that only appear after the page runs its own
  code, robots.txt, or an error.
- A calendar covering many places is all listed at the one venue you enter; the
  check warns you.
- **Add a weekly event** for regular nights (trivia, open mics).
- Anything else: **Save as a reminder**, to be added by hand later.

`./run.sh reminders --live` lists what's been added on the hosted site, reading
it from AWS (it needs AWS credentials and changes nothing). Without `--live`,
it lists this computer's own copy.

Every address the check reads, including links it finds and redirects, must be
a public website whose robots.txt allows it.

Only add sites whose terms allow automated reading; the app can check
robots.txt but not a site's terms.

## Deploying to AWS

**Pushing to `main` deploys.** GitHub tests every push (`.github/workflows/test.yml`);
when a push to `main` passes, `scripts/release.sh` publishes the code and the pages,
then checks that the site answers. GitHub signs in to AWS as a role that can do only
that, only from this repository's `main` (`scripts/setup_github.sh` makes it; its
address is the repository secret `AWS_ROLE_ARN`).

Changes to `template.yaml` or `.secrets/` need `scripts/deploy.sh` run from this
computer. If a push changes `template.yaml` first, the GitHub deploy stops and says
so; run `deploy.sh`, and that publishes everything.

1. **First deploy** (creates everything and prints the site address):

       ALERT_EMAIL=you@example.com SIGNIN_EMAILS=you@gmail.com ./scripts/deploy.sh

   Confirm the alert subscription email AWS sends you.
2. **Google sign-in** (about two minutes). At console.cloud.google.com:
   - Create a project (or reuse one).
   - Under *Google Auth Platform*, set it up as External. While it's in
     **Testing**, only the accounts under *Audience* > *Test users* can sign in.
     To let anyone in, choose *Audience* > **Publish app**. Sign-in only asks for
     name and email, which aren't sensitive scopes.
   - Under *Clients*, create a **Web application** client. In *Authorized
     JavaScript origins*, add the site address from step 1, plus
     `http://localhost` and `http://localhost:8000` for local testing. No
     redirect URIs are needed.
   - Copy the client ID.
3. **Deploy again** with it:

       ALERT_EMAIL=... SIGNIN_EMAILS=... GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ./scripts/deploy.sh

Rerun the same command after any change.

**Domain**: the site is at `godosmth.com` (registered at Squarespace, DNS in Route 53).
`nathancalendar.com` redirects there; it's registered in the same AWS
account. The deploy makes its certificate and DNS records, and sends `www` and
the CloudFront address to it. To use another domain, set `DOMAIN=` to one with a
Route 53 hosted zone in the account (or to nothing, for the CloudFront address),
and add it to the Google client's JavaScript origins.

4. **Once, after the first deploy**: copy what's on this computer (stars,
   home address, hidden venues, sources and reminders added on the site) to AWS:

       ./scripts/copy-local-data.sh

5. Click the Amazon SES verification link emailed to each address, or change
   emails can't be sent.

## AMC Assembly Row and Kendall Square Cinema
Their showtimes for the next 7 days are the ones Google shows, through
[SerpApi](https://serpapi.com) with your own key, saved in `.secrets/keys.json`:
`{"serpapi": "YOUR_KEY"}`. The free plan's 250 searches a month are plenty: each
sync uses one or two per theater. Without a key they're skipped.

## MGM Music Hall, House of Blues, Paradise, Brighton Music Hall, City Winery and Scullers
Also from Google through SerpApi, with the same key: two searches a week for each. Google
lists perhaps half the shows and often has the time wrong, so they appear with a date
and "Check time", and link to the venue's page. One that Google stops listing stays
for two weeks, since its results vary from day to day.

## Ticketmaster sources
Celtics, Orpheum and Gillette concerts need
your own key from developer.ticketmaster.com (*My Apps*, "Consumer Key"),
saved as `.secrets/keys.json`: `{"ticketmaster": "YOUR_KEY"}`. Without one
they're skipped.
