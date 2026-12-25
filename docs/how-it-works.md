# How it works

What happens behind the pages: the daily sync, how a day's events are chosen, where data is
kept, and who can see it.

## The daily sync

At 6:00 every morning, Boston time, the sync runs every source in `config.toml` and every one
added on the website. Sources run side by side, but each site gets one request at a time
([collecting politely](adding-sources.md#collect-politely)). A full sync takes a minute or two.

- Each source is saved as soon as it finishes. New events show up while slower sources are
  still running, and what's already saved stays on the site throughout.
- Some sources that read one page per show remember what they learned. Goofs re-reads only new
  shows and those in the next two days.
- An event a venue stops listing is marked "gone", not deleted.
- Events are deleted a year after they happen. Ones you marked Going are kept in Been to
  for good.

### When a source breaks

- Its saved events stay. On the hosted site, the owner gets an email.
- If a source suddenly finds far fewer events than usual (under 40%), that counts as breaking
  too. If the lower number holds for 3 days, it's accepted. This doesn't apply to sources marked
  `allow_empty`, or that usually find fewer than 10.
- If the whole sync crashes, a separate alarm sends the email.

### Duplicates

The same show from two sources is shown once. The venue's own listing wins, then a source marked
`backup`, then a listing service such as Ticketmaster, TriviaNearMe or Google.

### Neighborhoods

Every venue gets a city and neighborhood from its position on the map: the neighborhood maps
of Boston, Cambridge and Somerville, and the Census town elsewhere. Positions come from the
source, from `[places]` in `config.toml`, or from the US Census Bureau's address lookup, and are
remembered. Fix an odd neighborhood in `config.toml` under `[neighborhoods]`. The maps rarely
need rebuilding; the command is at the top of `scripts/build_areas.py`.

### Descriptions

Where a venue's site describes a show, `social_calendar/collecting/about.py` keeps an excerpt of
up to 300 characters, without ticket policies and the like. It comes only from pages the sync
already reads, so some venues have none.

## Choosing a day's events

`site/js/picks.js` chooses a short, varied set for each part of a day (`pickDay`) and leaves
the rest to be folded:

- Rare things score highest: one date, a run opening or closing, a film at few theaters.
- Each one chosen lowers the score of others in its category or at its venue, and slightly of
  those starting around the same time.
- Weekly events stay folded, except comedy, where who's on isn't listed.
- A library's own classes and clubs only fill a place nothing else could.

`site/js/day.js` turns a day's shows into the rows `picks.js` asks for, and says which line each of the rest
goes in. A day with fewer than four picks is filled up to four from the rest, big releases last.
What you've hidden is never used. It also works out what your thumbs mean (`tasteFor`).

Search is in `site/js/search.js`. The everyday words for kinds of event are `SEARCH_KINDS`, at the
top of that file.

The map's background comes from [OpenFreeMap](https://openfreemap.org) (free, no key, OpenStreetMap
data), and is only requested once Map is opened. MapLibre, which draws it, is in `site/vendor/`.

**For you**, a page of suggestions from what you've saved and gone to (more dates of the same show,
venues you like), is set aside for now. Its code is still there.

## Who sees what

- **Anyone** can read the list of upcoming events, a page for a single event, and published lists.
  None of these has anything personal in it, beyond the name and words someone chose to put on
  their list.
- **Signed in**, your saves, Going, thumbs, favorites, hidden things, address and lists come
  separately, and the page adds them. A draft list is only sent to the person who made it.
- **Anyone with your calendar feed's link** can see the events in it. A new link retires the old one.
- **The owner** (`ALERT_EMAIL`) also gets the Dashboard. It shows the account that made each
  published list. That address is never sent to readers.
- **Change emails** go only to the accounts in `SIGNIN_EMAILS`, since Amazon SES sends only to
  addresses it has verified. Nobody else sees that setting.

Say Smth takes up to 40 notes a day, and keeps up to 300 until the owner clears them.

The addresses behind this:

| Address | What it gives |
|---|---|
| `/api/public/events` | Everyone's list of events |
| `/api/mine` | Your own things (needs a sign-in) |
| `/api/public/lists/<id>` | A published list |
| `/api/public/event/<id>`, `/api/public/list/<id>` | Small pages that show a name and details when texted, then open the event or list (`social_calendar/website/previews.py`) |

The full set is at the top of `social_calendar/api.py`.

## The ready-made list

Everyone gets the same list of events. It's made once, when the sync ends or when events are next
asked for after a change, and kept ready (`social_calendar/storage/public_events.py`). Without that copy
the site still works, only slower.

CloudFront, which delivers the site, keeps the list for 10 minutes. Then it shows that copy for up
to an hour in all while it fetches a new one, so visitors can be an hour behind a sync. Signed
in, you always get the current one. Published lists are kept for a minute.

## Where data is kept

| What | On AWS | On this computer |
|---|---|---|
| Events | The Events table (DynamoDB) | `.data/events.json` |
| Saves, hides, lists, notes, settings, what's added on the website | The Flags table (DynamoDB) | `.data/flags.json` |
| The ready-made list | The Flags table | `.data/flags-list.json` |
| Venue positions | Parameter Store | `.data/places.json` |
| Keys, and the secret that signs logins and feed links | Parameter Store | `.secrets/` |

The two don't share changes. In the code and data, Saved is called `star`.

### Backups

- **On AWS**, both tables have DynamoDB's point-in-time recovery. They're also protected from deletion.
- **On this computer**, `.data/backups/` has a copy of `flags.json` from each of the last 14 days it
  changed. The newest is used automatically if the file is ever damaged.
