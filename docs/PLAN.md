# Social calendar: plan

Last updated 2026-12-25. This is the living plan: decisions, open questions and next steps.
How to *use* the tool is in `README.md`.

## Problem

Venues in and around Boston each keep their own calendar, and combined listings are full of
junk. The goal is one place, Google Calendar, that shows the things I'd actually go to, sorted
by category and with favorites marked.

## Where things stand

See `PROGRESS.md`.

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
Parameter Store                  DynamoDB events table
(API keys)                       (add / update / mark gone; only what changed)
        │
        └──► email via SNS if a source breaks or the run crashes
```

Everything you'd normally change is in `config.toml`: categories, sources, keywords,
favorites and exclusions.

## Storage

One DynamoDB table, one item per event (`social_calendar/storage/events.py`). Off AWS, a local file
(`.data/events.json`) stands in for it. Each item has:

- **A stable id** built from the source and the source's own id for the event, so the same
  show maps to the same item every day.
- **A fingerprint of its contents.** If a venue changes the time or title, the item is
  updated. Otherwise nothing is written, so an ordinary day costs almost nothing.
- **`first_seen`**, for "new this week".
- **`status`**: `active`, or `gone` once a working source stops listing it. Gone events are
  kept, so stars and hides survive if a show comes back.
- **`expires_at`**: DynamoDB deletes the item a year after the event (an open question).

Events from a failed or skipped source are never touched, and past events are never
changed. The table keeps its data if the AWS stack is deleted, and can be restored to any
point in the last 35 days.

Next, a second table (or items in this one) holds my stars, hides and "going" flags, once
sign-in exists.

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
| 2026-12-18 | Events expire a year after they happen; "going" ones are copied to a permanent history | Small table, without losing where I've been |
| 2026-12-18 | Sign-in tokens checked in our code, against Google's public keys | No extra libraries or services; fully tested |
| 2026-12-18 | Site and API share one CloudFront address | No cross-site setup; one origin for Google sign-in |
| 2026-12-18 | "New" excludes everything from the very first collection | Otherwise the first week everything is "new" |
| 2026-12-18 | Distances are straight-line from a home address, venue positions from the US Census address lookup (free, no key) | Precise enough to filter; commute times would need a paid Google key, so a Directions link opens Google Maps instead |
| 2026-12-18 | Repeating events detected in the browser: same title at the same venue | No extra data needed; weekly if same weekday and time |
| 2026-12-18 | Hide a date, a whole series, or a venue; venue and series hides saved to the account | Clutter control without editing config |
| 2026-12-18 | Added Lilypad (Squarespace page), Middle East (TicketWeb list on its site), Cantab (TuneHatch public show list), Jungle open mic (weekly) | Each venue's own published listing |
| 2026-12-18 | Sources can be added on the website: event pages in a format already supported, weekly events, or reminders for later | Common cases need no code; the rest waits in a list |
| 2026-12-18 | Our own 30-day login after one Google sign-in (signed with a secret in Parameter Store) | Google's lasts an hour; phones drop it constantly |
| 2026-12-18 | Private calendar-feed link per person instead of one-time "add" copies | Time changes and cancellations reach your calendar by themselves |
| 2026-12-18 | Change emails via Amazon SES for starred/going events | You find out before you show up at the wrong time |
| 2026-12-18 | Sudden-drop guard and source health | A half-broken site can't quietly delete events |
| 2026-12-18 | Merge the same show from two sources; prefer the venue's own listing | Overlap grows as sources are added (Ticketmaster, trivia sites) |
| 2026-12-19 | No friends features: the site is just for me | Simpler; nothing shared |
| 2026-12-19 | City/neighborhood from map position using the cities' own neighborhood maps (Cambridge: its squares first) | Venue sites write addresses inconsistently; maps are public domain/PDDL |
| 2026-12-19 | Huntington: one entry per production from the public Plays and Events page | Performance times only come from its calendar data under /admin/, which robots.txt disallows |
| 2026-12-19 | Not added: Bow Market (saved as a reminder) | Its calendar is an Events Calendar (eventscalendar.co) widget with no public feed; not worked around |
| 2026-12-19 | Favorite venues and series, alongside per-event stars | Follow a place or a recurring night without starring each date |
| 2026-12-19 | Eventbrite venues (Jungle, Aeronaut, Lamplighter both taprooms) through Eventbrite's API with my own key, by organizer | The official API is allowed; scraping eventbrite.com isn't |
| 2026-12-19 | The Druid: weekly music nights from its own site's schedule | Its site has no dated calendar (the listings in its code are placeholders) |
| 2026-12-19 | Not added: Trina's, Parlor Sports (no websites), Tall Order (no calendar), Remnant (not on Eventbrite under its own name); saved as reminders | Nothing public to read |
| 2026-12-19 | Site renamed "Event Calendar"; UI redesigned (4 tabs, filter panel, details card) | |
| 2026-12-19 | New categories: Film, Open Mic & DJ, Markets & Food, Talks & Community, Classes, Festivals | Asked for; each has its own color and keywords |
| 2026-12-19 | Added Brattle, Coolidge (film pages; dated showtime pages are robots-disallowed), Harvard Film Archive, Comedy Studio, Boch Center (Wang/Shubert/Cutler Majestic), ICA calendar, Somerville city calendar (meetings filtered out), Somerville Winter Farmers Market | Each venue's own pages, robots.txt checked |
| 2026-12-19 | Not added: Somerville Theatre, Harvard Book Store, Porter Square Books, Brookline Booksmith, Gardner (block bots); Boston Calendar (terms ban scrapers); CCAE (private API); Boston.gov feed (mostly meetings); orpheumtheatremaboston.com (resale site, no times) | Respect site rules; saved as reminders where useful |
| 2026-12-19 | Eventbrite area search not used | The public search API was removed in 2020; the site's internal search endpoint isn't for outside use |
| 2026-12-19 | Free/cheap tags only from what listings say; dollar amounts only from a source's price field (descriptions mention prizes and drink specials) | Keeps the tags trustworthy |
| 2026-12-19 | Sync saves source by source; Goofs remembers show titles between runs | The polite pace made a full sync take 12 minutes; now about 1, and the site fills in as sources finish |
| 2026-12-20 | Not added: Elfsight calendars (Remnant) | The widget's data address answers "No widget token provided"; the token is issued to the page, so it isn't reused. Remnant's regular nights are weekly sources instead |
| 2026-12-20 | Not added: eventscalendar.co calendars (Mighty Squirrel, Bow Market) | Readable without a token, but its terms ban bots and scripts. Their ticketed events come through Eventbrite |
| 2026-12-20 | Added Harvard Book Store, Brookline Booksmith, Side Quest and Mighty Squirrel through Eventbrite's API; Global Arts Live and Handel and Haydn from their own sites; Remnant and Winter Hill weekly nights | Official publishers of events at places whose own sites can't be read |
| 2026-12-20 | Not used: Bowery Presents, Vivo Performing Arts, Live Nation (terms ban automated access); the Celtics' calendar file (robots.txt); TheSportsDB (free tier is for development and testing) | Respect site rules |
| 2026-12-20 | Venues became Preferences (venues, favorites, hidden) with its own filters; the shared filter bar isn't shown there | Asked for: choosing venues and undoing hides are the same job. Replaces the "N hidden" folds and the lists in Settings |
| 2026-12-20 | GitHub deploys code and pages only, with a role limited to that; template changes stay a local command | The repo is public and the AWS account has other projects in it |
| 2026-12-20 | Weekly events typed into config.toml can be edited, removed and put back on the site; edits are stored apart (`edit:<source>`) and win over config.toml. Preferences becomes Sources; Mine becomes My events in the profile menu | Asked for; the site can't write config.toml, and a deploy would undo it |
| 2026-12-20 | One date row (Upcoming is 14 days); Time filter is start time only; Venues becomes Preferences with Favorites and Hidden; map view | Dates were in two places; hiding and favorites were in three |
| 2026-12-20 | All opens on the next 7 days; regulars folded; Later leads with one-off shows | The site is for choosing something in the next week or two. No new-show alerts or weekend emails |
| 2026-12-19 | Events are public; anything personal needs a sign-in. Replaces "whole site behind sign-in" | Asked for. A separate public list that never reads the flags table, cached 10 minutes |
| 2026-12-19 | Hosted at nathancalendar.com; www and the CloudFront address redirect there | Google sign-in and the saved login belong to one address |
| 2026-12-19 | Favorites and hides: one change per save, locked or conditional writes, daily local backups (14 kept), names matched ignoring capitals, accents, punctuation and spacing | The sync and the site shared one file and could damage it; an old tab could undo newer changes |
| 2026-12-19 | One filter bar (Category, When, Where, More) replaces the category line, Filters button and pills; each tab keeps its own filters | Asked for: Filters more prominent, not shared between tabs |
| 2026-12-19 | Open Mic & DJ goes into Live Music; Markets & Food, Talks, Classes and Festivals into Community | Asked for: those categories weren't useful |
| 2026-12-19 | Hidden venues fold into one line per category in Venues | Asked for |
| 2026-12-19 | Added Sinclair, Passim, Lizard Lounge, Rockwell, Improv Asylum, A.R.T., Lyric Stage from their own websites | Asked for. Not possible: City Winery (robots.txt), Emerson Colonial and Crystal Ballroom (block tools), Symphony Hall and Royale (private data services), Scullers (no start times), Paradise and Brighton (Ticketmaster), Charles Playhouse (no site) |
| 2026-12-19 | The site ignores config entries it can't use; the local server restarts when code changes | A config change blanked the running site twice |
| 2026-12-19 | Removed "Free & cheap this week" from For you (tags and Price filter stay); categories in one line with a More menu | Asked for |
| 2026-12-19 | SeatGeek not added to the sync | Its API terms bar systematically downloading or storing its content, and require its logo wherever its data shows |
| 2026-12-19 | Venues tab: Favorite and Hide buttons on every venue | Asked for |
| 2026-12-19 | All fetching through one polite layer: robots.txt and its Crawl-delay, one request at a time per site 0.5 s apart, Retry-After, per-run cache | Avoids being blocked and respects sites |
| 2026-12-18 | Suggestions computed in the browser from your stars and history | No extra data or services; explains every suggestion |
| 2026-12-18 | Bruins switch to Ticketmaster automatically once there's a key; Cantab stays on TuneHatch | NHL data terms are unclear; TuneHatch's list is the venue's own public calendar |
| 2026-12-18 | Not added: Remnant's calendar (Elfsight requires a widget token); the Jungle's full calendar waited for an Eventbrite key (added 12-19) | Don't get around access controls; Eventbrite's terms forbid scraping |
| 2026-12-20 | Aeronaut's Somerville calendar added (`aeronaut-calendar`), read from the public JSON file its page loads. The Eventbrite source stays and wins shared events (`backup = true`) | The page now answers our normal requests and robots.txt allows it; no terms page, key or token. The sync used to keep whichever duplicate arrived first, which could change daily and lose stars |
| 2026-12-20 | Category and Where options can be included or excluded (closest rule wins between a city and its neighborhoods); Venues can be grouped by area, and its grid filters | Asked for |
| 2026-12-20 | Categories sit under Listen, Watch, Play and Explore; new Games & Socials category; Price filter removed (price tags stay) | Asked for |
| 2026-12-20 | Instagram: captions are pasted in and read with plain rules, then checked in a form; nothing signs in to or reads Instagram | Its terms bar automated collection |
| 2026-12-20 | Each day is split into Play, Listen, Watch and Explore, one color per group (replaces Daytime/Evening); each event keeps its category label | Asked for |
| 2026-12-20 | Prices no longer shown or asked for on the site (still collected in the data) | Too few listings give one to be consistent |
| 2026-12-20 | A category can be corrected from an event's details; it applies to every date of that show at that venue, and the daily update keeps it (`tag:` items, `social_calendar/tags.py`) | Asked for; keywords can't get everything right |
| 2026-12-20 | Header: title, tabs and account share a line that scrolls away; search and filters share one; the day strip is one line | It took too much of the screen |
| 2026-12-20 | Each day's group starts with 2 events and "Show N more", replacing the folded trivia/film/weekly lines; Goofs and anything picked out always show | Asked for; every group can be glanced at, with one kind of folding |
| 2026-12-20 | iPhone shortcut: a screenshot's words open the site as `/#post=…`, which fills in the add form; the part after # never reaches a server in the address, and nothing is saved until checked | Instagram's share menu passes only a link, and captions can't be copied in its app |
| 2026-12-20 | Each category has a small icon beside its name; on phones the venue has its own line | Long names were cut off |
| 2026-12-20 | GitHub publishes every push to main once the tests pass (`AWS_ROLE_ARN` is set) | No more publishing by hand |
| 2026-12-20 | Tabs and events have their own addresses (`#sources/favorites`, `#event/<id>`); an open event or window is one step, so Back closes it. Filters survive a reload | Back used to leave the site; links to one event can be shared |
| 2026-12-20 | Added by hand moved from Sources to the Dashboard | Sources is for choosing venues; the Dashboard is for upkeep |
| 2026-12-20 | The Dashboard asks "Still happening?" about weekly events not checked in 60 days (`weekly_checked` in config.toml, `checked:` items) | They never update themselves |
| 2026-12-20 | Delete protection on both DynamoDB tables | Stars and hand-added events can't be recollected |
| 2026-12-20 | Site renamed "Go Do Something" | Asked for |
| 2026-12-20 | Cambridge and Somerville public libraries added: Cambridge's RSS feed (LibCal), Somerville's month pages (Assabet, 20 seconds between requests as it asks). Left out: children's and teens' programs, English classes, tech help, appointments, older-adult programs, online-only, cancelled | Asked for; an earlier look had missed the public feeds |
| 2026-12-21 | Moved to godosmth.com; nathancalendar.com (and www, and the CloudFront address) redirect there | Matches the new name; old links and the iPhone shortcut keep working |
| 2026-12-21 | Lizard Lounge read from its Eventbrite page, not its own site. A show whose id changes but not its source, start, title or venue keeps its first id | Asked for; its site kept timing out. Stars carry over, with no "no longer listed" emails |
| 2026-12-21 | Added from Eventbrite: the Mad Monkfish (its jazz presenter's page), the Phoenix Landing (elements, Thursdays), Carrie Nation | Asked for. The Phoenix Landing's other nights aren't on that page |
| 2026-12-21 | A short welcome on the first visit ("How this works" in the footer reopens it); never over a shared event. Guests aren't promised stars, which need an account | New visitors had no introduction |
| 2026-12-21 | Days fold in the list, with a shaded heading, a count, and more space between days and groups | Asked for |
| 2026-12-21 | Each day is one card holding its events; Saved is a tab again (the title stacks on phones to make room) | Asked for |
| 2026-12-21 | Library events are all Community, except film screenings | Asked for: chess, knitting and embroidery there aren't Games & Socials |
| 2026-12-21 | Craft nights and clubs (fiber arts, collage, drawing, Aeronaut's Fermentation Club, run clubs) are Community everywhere, not Games & Socials | Asked for |
| 2026-12-21 | A Suggest page anyone can use (a place, an event, something wrong, a note); it points out what's already listed. Read at the top of the Dashboard, no emails. 40 a day and a hidden field against robots; no IP addresses kept (`_inbox` in the flags table) | Asked for |
| 2026-12-21 | The welcome is a note from Nathan, "Curated with love" | Worded together |
| 2026-12-21 | Dates: just Upcoming and Pick dates (Tonight and This weekend are at the top of its menu); the day strip shows a week, then Later | The strip already covers most shortcuts |
| 2026-12-21 | For you set aside, code kept; Saved uses the same folding day cards; How this works moves to the header; a green Go icon | Asked for |
| 2026-12-21 | Header: the green Go icon, then Do Smth, Say Smth (was Suggest), Somewhere (was Sources) and Saved; browser title Go Do Smth. Addresses #somewhere and #say-smth, old ones still work. The welcome note reworded together | The icon and first tab read "Go Do Smth", like the address |
| 2026-12-21 | Favorites are only what you favorite on the site; the list in config.toml is gone | It marked Aeronaut, Satellite and Winter Hill as favorites, with no way to undo it on the site |
| 2026-12-21 | Hide from the list: ✕ on each row, or swipe left; one date at a time, with "Hide every date" offered after | Asked for |
| 2026-12-21 | Starred and Going events can't be hidden, and stay when their venue or series is hidden | A star means you want to see it |
| 2026-12-23 | Added the Somerville Theatre and Capitol Theatre (`wp_theatre`): their feed lists the shows, each show's page its times. They get a plainer user agent, `social-calendar/1.0 (...)` | Their robots.txt allows everything, but their server hangs up on user agents starting `Mozilla/5.0 (compatible`. Giving just the tool's name works, so no pretending to be a browser |
| 2026-12-23 | Added the Crystal Ballroom from its own events page (`crystal_ballroom`), as a backup source | Same cause and same fix as the two theatres. One page has every show's date and times. Backup, so shows shared with Global Arts Live or Passim keep their entry and stars |
| 2026-12-23 | Hiding: a category can be "Only from favorites" (saved as `fav_only`); each day in Do Smth ends with a closed Hidden part; Unhide has Undo; the Hidden page has a search, day cards, and venues by event type | Over 50 trivia bars had been hidden one at a time |
| 2026-12-23 | Each task gets its own branch and folder, then a pull request; `main` takes nothing else. Rules in `CLAUDE.md` | Two agents were sharing one folder, and every push to `main` goes live |
| 2026-12-23 | Lists of picks: events of any kind, with notes, published at `#list/<id>`. Kept under `_lists:<email>` in the flags table, with an entry per published list under `_published`; seen only through the link, not on the main site. No comments, follows, likes or emails | A friend already sends out film picks. It's one person publishing, not the friends features removed on 12-19 |
| 2026-12-23 | Anyone with a Google account can sign in and make lists. Replaces "restricted to my email". The Dashboard stays the owner's, and lists published lists with Take down; readers can report one. Google rather than no sign-in at all, so a list has someone behind it and can be edited from any device | Asked for: making a list shouldn't need an invitation |
| 2026-12-23 | Change emails only for the accounts in `SIGNIN_EMAILS`; one address that fails no longer stops the rest | Amazon SES sends only to addresses it has verified |
| 2026-12-23 | Lists live under Saved (Events, Lists) at `#saved/lists`. Adding an event adds that one date; the list's page can add more or all. "Add events" browses Do Smth with an Add button on each row, replacing the search box on the list | Asked for: a list usually means one night, and the main page already has the search and filters |
| 2026-12-23 | A list can hold events typed in by its maker (title, place, optional date, time and link), kept only inside that list as a pick with `own` | Asked for: a film at AMC belongs on a list without joining the site |
| 2026-12-23 | A light/dark switch in the header, remembered per browser. Light until you pick, even on a device set to dark. On phones, visitors get it, How this works and Sign in under one gear | Asked for; before, the site only followed the device |
| 2026-12-23 | The page is 920px wide (the map still uses up to 1180), with the neighborhood beside the venue instead of in its own column | Wide rows left a big gap between an event and where it is |
| 2026-12-23 | Three or more times in a day: the first in the time column, the rest on one line under the title | Film rows were twice as tall as the others |
| 2026-12-23 | Once today is over, the strip starts on the next day with events, under "Nothing left tonight". Somewhere's type and area table starts folded, without the pink gaps, and only the owner sees source names | Today looked switched off; the table looked like errors to visitors |
| 2026-12-23 | Links and highlights are the logo's green; Explore moves from green to ochre; categories in wide lists are an icon and a word, not a filled pill; seven text sizes; one drawn arrow | Asked for. Rust sat too close to Watch's red |
| 2026-12-23 | "Closed" notices venues post as events ("club closed", "Closed Dec 24 & 25") are left out, from every source (`closure` in `collect.py`) | Asked for. Goes by the words around "closed", so a show called "Case Closed" stays |
| 2026-12-24 | Up to three times in a day stack in the time column; with more, the first and then "+3 more" | Asked for. Not "till 7:15", which could read as when it ends. Replaces an "Also 3:15, 6:15 PM" line under the title; every time is in the details |
| 2026-12-24 | The Time filter is one bar with two handles, 8 AM to midnight by the half hour, instead of preset windows. Notches every two hours, named every four. A handle at its end means no limit | Asked for |
| 2026-12-24 | A film at several theaters on a day is one row, with a line per theater: its times, then the theater. Titles match without the year or format ("The Debut (2026)", "in 70mm"); the format moves beside the theater. Only on dates within two weeks, where every date is shown | Asked for. The theaters share most new releases. Starring one asks which showing; hiding one hides it at all of them |
| 2026-12-24 | Filters choose which rows and times the list shows; a row's details always have every time that day, at every theater. The Time menu has its own Clear | Asked for |
| 2026-12-24 | Emerson Colonial added from BosTix, ArtsBoston's calendar, where the theater posts its own shows; Broadway In Boston's shows there come from its site | The Colonial's own site (ATG Tickets) answers now, but its terms ban robots. BosTix's robots.txt allows these pages and no terms against it were found. It has most shows, not all. Fore.events not used: it copies other sites, and its terms bar copying |
| 2026-12-24 | Broadway, ballet and the Huntington have one entry per performance, replacing one block per run; a run stays a block when its times aren't known | The site now folds repeats, so a run is still one row, and the Time filter needs times. The opening performance keeps the run's id, so stars stay |
| 2026-12-24 | The Huntington's times come from its BosTix listings; its own page still decides the dates | Its site keeps times under /admin/ (robots.txt). When the dates disagree, the run stays one block. Weekday-morning school matinees are left out |
| 2026-12-24 | AMC Assembly Row's showtimes, every film, come from Google's results through SerpApi, with my own key (free: 250 searches a month, and a sync uses one or two). `http.py` skips robots.txt for that one API address | Asked for, as an exception to respecting site rules: AMC blocks automated visits, and its own API needs a vendor key. No prices or ticket links, only the next 7 days; the format (IMAX, Dolby) is in the details |
| 2026-12-24 | Of the Mugar Omni Theater's films, only the ticket site's "Omni Hollywood" category is listed | Asked for: no regular showings of educational films |
| 2026-12-24 | Kendall Square Cinema's showtimes come from Google through SerpApi, like AMC's. A sync now uses two to four searches | Landmark's terms rule out automated reading of its site |
| 2026-12-24 | MGM Music Hall, House of Blues, Paradise, Brighton Music Hall, City Winery and Scullers come from Google's events through SerpApi, with dates but no times ("Check time"), linking to the venue's page. Each is looked up once a week, two searches each. A show missing from the results stays two weeks before it counts as gone | Asked for. No Ticketmaster key available; City Winery's own site keeps robots out, so this is the same exception as AMC. At MGM, Google had about half the shows and its times were often wrong. Weekly keeps all of it within 250 free searches a month |
| 2026-12-24 | Not added that way: Orpheum and Roadrunner (few dates), Royale and Symphony Hall (mixed or repeated results), Celtics and Gillette (other events mixed in) | One test search each |
| 2026-12-24 | Hide a film everywhere ("Hide at all theaters"): ✕ still hides that day, and the message after it (or the Hide menu) hides the film at every theater, date and format, now and later. Saved by film name in `hidden_films`, with the year when a theater gives one, so a remake stays | Asked for, in that order. "Hide every date" only covered the theaters in that row |
| 2026-12-24 | Search matches word beginnings, with a short table of everyday words for kinds of event, one or two misspelled letters forgiven, and street addresses as a last resort. "play" means theater, not the Play group, and "play", "free" and "broadway" aren't looked for in the details. Results stay in date order | "stand-up" and "karoke" found nothing, "free music" found The Freestyle Clinic, and "broadway" found bars on that street |
| 2026-12-24 | Say what each event is: a short excerpt of the venue's own description (`about`), in the details sheet, with one line in the main list for one-off shows only. Kept apart from `text` (which can be category words) and `details` (now only logistics). Prices and categories don't read it. No new page requests, AI-written text or images | Asked for: a title, time and place don't say whether a show is worth it. One line at most, because clutter is the thing being fought |
| 2026-12-24 | Filters and venues have readable addresses (`#events?…`, `#venue/<name>`), rewritten in place so Back skips filter changes; personal filters are left out. Events and published lists are shared as `/api/public/event/<id>` and `/api/public/list/<id>`, small pages with preview tags that open the site | Asked for: a texted link should show what it is. The part after # never reaches a server. That path already goes to the API and is cached, so `template.yaml` is unchanged; filtered views get the general preview |
| 2026-12-25 | Two sources' events count as the same show only if the venue names share a word (and are within 0.15 miles) or the address is the same spot | Distance alone merged Club Passim's Open Mic with the Comedy Studio's, 350 feet away, and which one stayed depended on which site answered first |
| 2026-12-25 | Rules for which of a day's events come first (`site/picks.js`), kept apart from the page: a few per part of the day, scored by how rare they are, with each pick making similar ones less likely (and, only to settle ties, ones starting around the same time). All comedy counts as one of a kind; community events score lower, and a library's own classes and clubs only fill a place nothing else could (by source, not venue: a bookstore's talk at a library counts as usual); what you've starred, and Goofs, always shows and takes nobody's place. A film's last listed date doesn't count as closing, and nothing is added just to fill a day | Two rows from each of Play, Listen, Watch and Explore gave a dull category as much room as a good one. Theaters only list films a week or two ahead |
| 2026-12-25 | Each day opens with picked events in time order, with the rest in closed lines (`site/day.js`), instead of Play, Listen, Watch and Explore; those stay in the Category menu. A day is chosen once per page load or change of filters, so starring, favoriting and hiding never reshuffle it. Trivia opens to five, starred first, then nearest or earliest; starred trivia stays on its line. A day with fewer than four picked is filled up to four from what's left, never with anything hidden, and with big releases last. In the movies, a film AMC lists on any date is a big release and the rest are independent or classic. With a search or a category, everything is listed in time order | Asked for, from a mockup: a day should start with a few good, varied things to do. No theater says which films are big releases, and AMC having it divides them cleanly |
| 2026-12-25 | Each category has its own color (`color` in `config.toml`); Play, Listen, Watch and Explore keep theirs for their headings. A map marker takes a category's color when at least 80% of its events are that category, else gray | Comedy and live music were both purple, film and theater both red. One color each for light and dark, kept off the links' green. Nine can't all look different to every color-blind eye, so the icon and name stay beside the color |
| 2026-12-25 | A signed-in person can ask for More or Less of a category (saved as `more_of` and `less_of`, never in both; Balanced is neither). It's for choosing what each day opens with and hides nothing | People differ on what a good day looks like, and hiding a whole category is too blunt |
| 2026-12-25 | 👍 and 👎 on every event replace the star and ✕. Each only shapes the picks; saving (still `star`) and hiding are the second step in the message. They count from the next visit, by show, venue and category, and a disliked show is folded, not hidden. Hides don't count as dislikes. The walking time beside distances is gone | Hiding was the only way to say "less of this", and too blunt; liking something isn't always wanting that date in your calendar. Hides are often just tidying |
| 2026-12-25 | At the movies lists every film that day, even one picked above. A film at one theater shows its times without opening, and thumbs are on the film, not each theater. Daytime, Evening, Late and Everything else fold | Opening a film to find one line was a wasted tap, and a list missing the picked films wasn't what's on |
| 2026-12-25 | Hiding for the day is one step again, apart from 👎: a ✕ when you point at a row, a swipe on any row (films and trivia too), and "Hide on <day>" in the details. It hides every time that day, for a film at every theater, and isn't a dislike | Asked for: clearing away what you won't go to is tidying, and having to dislike a film to do it would skew the picks |
| 2026-12-25 | Notices of closing early, "no show tonight", holiday hours, private rentals and placeholders are left out too, from every source, but only when that's the whole title (`NOTICE` in `collect.py`). Unclear titles stay ("Private Party", "TBA"), as do sold-out shows. Someone who saved an event that turns into a notice still gets the "no longer listed" email | Each day opens with only a few picks, so a notice can take a show's place. Losing a real event is worse than showing a notice |
| 2026-12-25 | Hiding a third day of the same show asks plainly whether to hide it all: "That's 3 days of … hidden. Hide it everywhere?", with a main button, Undo and 20 seconds. Counted in days, from the hides on upcoming dates (`daysToOffer` in `site/day.js`), with nothing new saved. Ignored, it asks again after three more days that visit, or at the next hide on a later visit; between, the ordinary message still has the button. Earlier single-day hides stay as they are | The same film was being hidden day after day, dozens of times: the button was easy to miss. Asking every time would nag, and hiding everything unasked would be a guess |
| 2026-12-25 | The whole list still comes in one answer, not two weeks first. Instead the page asks for it before `app.js` has loaded, works out each day and time once, and visitors get CloudFront's older copy (up to an hour) while a new one is fetched | On a simulated mid-range phone on 4G the first events showed in 2.0 s, or 4.1 s when CloudFront had no copy; now 1.2 s and 3.2 s. Reading the JSON takes under 10 ms and it's already compressed (2.6 MB to 0.4 MB), so loading in stages would add a lot of rules (picks, repeats, counts) for little |
| 2026-12-25 | The list everyone gets is made once, after a sync or a change, and kept compressed in the Flags table (`prebuilt.py`). Signed in, `/api/mine` adds what's personal and names the version of the list to use, which is part of the list's address (`/api/public/events/<version>`). A missing, damaged or out-of-date list is made again by whoever asks first. The page leaves out what has ended | Reading the whole events table took about 2.3 s, on every signed-in visit and whenever CloudFront had no copy. The Flags table because both functions can already use it, so `template.yaml` needn't change; S3 would need new permissions. A version, not a time limit, so an edit shows at once |
| 2026-12-25 | The search index is built when it's first needed (the search box is tapped, or a link has a search in it), not on every visit. Drawing the first days first and the rest a moment later was tried and left out, as was `content-visibility` on days | On a simulated mid-range phone the index held up the first events by about 0.11 s. Splitting the drawing would show them about 0.1 s sooner again, but finish the list 0.1 s later and need care wherever a day isn't drawn yet; `content-visibility` saved 0.05 s and cuts off menus that open past the end of a day |
| 2026-12-25 | The code is grouped by what it does: `social_calendar/` into `sources`, `collecting`, `storage` and `website`, and the page into files under `site/js` and `site/css`. Rows above this one use the old names (`sources.py`, `app.js`). The page's files stay plain scripts, loaded in order and sharing names; `scripts/build_site.py` joins them when publishing. The README is split too, with the details in `docs/`: using the site, how it works, adding sources and deploying | One file had grown to 4,672 lines and another to 2,046, and names like `store.py` and `tags.py` didn't say what was in them. Joined, because on a simulated mid-range phone 17 scripts and 11 stylesheets showed the first events about 0.17 s later than before; joined, it's the same as before. And the page's code arrives whole or not at all |

## Open questions

1. What time is Winter Hill's Thursday trivia? It's hidden until we know.
2. Should Big Night Live's dance parties (Bingo Loco, Shrek Rave…) go to Other?
3. Ticketmaster: get our own key, or leave those five sources out?
4. How should the calendars be used day to day? See "Fighting clutter".
5. ~~Website address~~ Decided: godosmth.com.
6. ~~Past events~~ Decided: deleted after a year, except ones marked "going", which are kept
   in the Been to history.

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
- **Version control.** Done: it's on GitHub, and changes reach `main` by pull request.
- **Tests on real pages.** Save one copy of each site's page and test against it, so a site
  change shows up as a failing test, not a 6am email.
- **Politeness.** Each site is fetched once a day, a few pages at a time, with an honest
  user agent.
- **Cost.** AWS: effectively $0 (Lambda, Scheduler, Parameter Store and SNS free tiers).
  Google: free.

## Next steps

See `PROGRESS.md`.

## Places we can't collect from

Looked into in December 2026 and taken off the reminders list. Worth another try
if their websites change. Regular nights can always be added by hand.

| Place | Why |
|---|---|
| Gardner Museum | Its site refuses automated requests (403) |
| Some Emerson Colonial shows | Those it doesn't post on BosTix; its own site's terms (ATG Tickets) ban robots. Add them by hand |
| Trina's Starlite Lounge, Parlor Sports | No website |
| Tall Order | No calendar on its site; events are on Instagram |
