# Adding sources

A source is one place events come from: a venue's page, a calendar feed, a listing
service, or a weekly night typed in by hand. There are two ways to add one:

- [On the website](#add-one-on-the-website), for the site's owner. No code, and its events
  appear straight away.
- [In `config.toml`](#add-one-in-configtoml), for everything else.

Read [Collect politely](#collect-politely) first. Only add sites whose terms allow automated reading.

## Add one on the website

Open the account menu → **Dashboard**.

### A web page or calendar feed

1. Go to **Status → Add a web page**.
2. Paste a venue's events page, its home page, or a calendar feed (`.ics`) link, and choose
   **Check**.
3. If it finds events, check the name, venue and category, then choose **Add source**. It
   collects what it found straight away, and again every morning. If a site is too slow for
   that, its events arrive with the next morning's sync.
4. If it can't, choose **Save as a reminder**, to add by hand later.

The check looks for schema.org event data, a Squarespace events page, a WordPress site using
The Events Calendar, or a calendar feed linked from the page. From a home page it also
tries up to two links that look like the events page. It reads up to 8 pages, in about 15
seconds. Every address it reads, including links it finds and redirects, must be a public
website whose robots.txt allows it.

When a page can't be added, it says why: nothing upcoming, no start times, a widget it
can't read, events that only appear after the page runs its own code, robots.txt, or an error.

A calendar covering many places is all listed at the one venue you enter. The check warns you.

### A one-time event

Choose **Add an event** in the account menu, or **Added by hand → + Add an event**. Paste the
caption of a post or the text of a flyer, and it fills in a form for you to check. Or choose
**one-time event** and fill it in yourself. The same window explains how to add events from a
screenshot on an iPhone. Nothing is read from Instagram itself.

### A weekly event

For regular nights, such as trivia or open mics: choose **Add an event**, then **weekly event**.
It can be every week, or the first, second, third or fourth such day of the month, and it can
have first and last dates and dates it's not happening.

Weekly events typed into `config.toml` can be edited and removed here too. Your edits are kept
with the site's data and win over `config.toml`, until you choose **Undo my edits**. Weekly
events never update themselves, so the Dashboard asks every 60 days whether each is still
happening.

### See what's been added

    ./run.sh reminders          # on this computer's copy of the site
    ./run.sh reminders --live   # on the hosted site

Both list the sources and reminders added on the website. `--live` reads them from AWS. It needs
AWS credentials and changes nothing.

## Add one in config.toml

1. Copy a source of the same `type` in [`config.toml`](../config.toml), and give it a new name:

       [sources.the-club]
       type = "jsonld"
       url = "https://theclub.example/events"
       venue = "The Club, 1 Main St, Cambridge, MA"
       category = "music"

2. See what it finds:

       ./run.sh preview the-club

3. Open a pull request. It goes live when it's merged, and its events arrive with the next
   morning's sync.

These types work for any site of their kind:

| Type | For | Main settings |
|---|---|---|
| `jsonld` | A page with schema.org event data | `url`, `venue` |
| `squarespace_events` | A Squarespace events page | `url`, `venue` |
| `tribe` | WordPress with The Events Calendar | `site`, `venue` |
| `ical` | A calendar feed | `feed`, `url`, `venue` |
| `weekly` | A regular night, typed in | [below](#weekly-events) |
| `eventbrite` | An organizer on Eventbrite | [below](#eventbrite) |
| `google_showtimes`, `google_events` | A movie theater or music hall, as Google lists it | [below](#serpapi) |
| `ticketmaster` | A venue on Ticketmaster | [below](#ticketmaster) |

Most of the others were written for one site. A site that needs its own reader gets one in
`social_calendar/sources/`.

Any source can also have these:

| Setting | What it does |
|---|---|
| `category` | Its category. With `classify`, the one used when no keyword fits |
| `classify = true` | Picks each event's category from the keywords in `config.toml` |
| `exclude` | Drops events with any of these words in the title |
| `horizon_days` | How many days ahead to list, if fewer than the usual 270 |
| `backup = true` | When another venue source has the same event, keeps that one |
| `show_unknown_times = true` | Lists events with no start time, as "Check time". Otherwise they wait until a time is posted |
| `partial = true` | For a source that misses shows. One it stops listing stays two weeks |
| `allow_empty = true` | Finding nothing is normal, so don't send an alert |

`config.toml` also has settings for the whole site:

- `[categories.*]`: each category's name, color, heading and keywords. The headings and their
  colors are `category_groups`.
- `[[overrides]]`: sets the category of titles the keywords get wrong.
- `exclude`: title words to drop from every source.
- `[places]`: a venue's position on the map, for listings with no street address.
- `[neighborhoods]`: a venue's neighborhood, when the maps give an odd one.

## Weekly events

    [sources.pub-trivia]
    type = "weekly"
    title = "Trivia at The Pub"
    weekday = "thursday"
    time = "19:00"
    venue = "The Pub, 2 Elm St, Somerville, MA"
    url = "https://thepub.example/"
    category = "trivia"
    horizon_days = 14

- For several days, use `days = { monday = "20:00", saturday = "16:00" }` in place of
  `weekday` and `time`.
- For a monthly night, add `week_of_month = 1` (the first such weekday), and set `horizon_days` to 45
  so the next one always shows.
- `from`, `until` and `skip_dates` set a season and its gaps. `details` and `price` are optional.
- One with no time isn't shown until it has one.

When you've checked that the weekly events in `config.toml` are still right, update
`weekly_checked` at the top of the file.

## Keys

Some sources need a free key of your own. Put them all in one file, `.secrets/keys.json`:

    {"eventbrite": "...", "serpapi": "...", "ticketmaster": "..."}

Leave out any you don't have; those sources are skipped. Git ignores the `.secrets` folder. After
changing a key, [run `deploy.sh`](deploying.md#when-to-run-deploysh) to send it to the hosted site.

### Eventbrite

Used for the Jungle, Aeronaut, Lamplighter, Lizard Lounge, the Mad Monkfish, the Phoenix Landing,
Carrie Nation, Harvard Book Store, Brookline Booksmith, Side Quest (Bow Market) and Mighty
Squirrel, through Eventbrite's API.

To add another, copy one of their blocks and change `organizer_id`. It's in the organizer link
on any of the venue's Eventbrite event pages. To keep only some of an organizer's places, use
`cities = ["Boston"]` or `venue_names = ["The Mad Monkfish"]`.

Aeronaut's free nights (music, trivia, clubs) come from a second source, `aeronaut-calendar`: the
public data file behind the calendar on its own page. It has `backup = true`, so an event on
both keeps its Eventbrite listing.

### SerpApi

[SerpApi](https://serpapi.com) gives us what Google shows, for places whose own sites can't be read.

- **AMC Assembly Row and Kendall Square Cinema** (`google_showtimes`): showtimes for the next 7
  days. Each sync uses one or two searches per theater.
- **MGM Music Hall, House of Blues, Paradise, Brighton Music Hall, City Winery and Scullers**
  (`google_events`): two searches a week for each. Google lists perhaps half the shows and
  often has the time wrong, so they appear with a date and "Check time", and link to the venue's
  page. One that Google stops listing stays for two weeks, since its results vary from day to day.

The free plan's 250 searches a month are plenty for the daily sync. A full `./run.sh preview` looks up
all of them each time, about 15 searches, so preview one source by name instead.

### Ticketmaster

Used for the Celtics, the Orpheum and concerts at Gillette Stadium. The Bruins use it too once
there's a key; until then they come from the NHL's own feed. Get a key from
[developer.ticketmaster.com](https://developer.ticketmaster.com) (*My Apps*, "Consumer Key").

## Collect politely

Every source is a venue's or listing service's own public page, feed or API, chosen because its terms allow
this kind of personal, low-volume use. The app can check robots.txt, but not a site's terms, so
read those yourself. Gillette Stadium's, JamBase's and ESPN's terms forbid automated access, so
their sites are not used. [PLAN.md](PLAN.md) records the others that were turned down, and why.

Everything a sync reads goes through `social_calendar/collecting/fetching.py`, which:

- names the tool in its user agent
- obeys each site's robots.txt, including `*` and `$` rules
- sends one request at a time to each site, at least half a second apart, or longer if its
  robots.txt asks (up to 20 seconds)
- backs off on errors, honoring Retry-After
- reads each page at most once per run

A source whose page is disallowed fails with a clear message instead of reading it. The one
exception is SerpApi's API address: its robots.txt keeps crawlers off, but it's also where its customers'
requests go.

The Dashboard's page check follows the same robots.txt rules and pauses.
