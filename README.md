# Go Do Something

**[godosmth.com](https://godosmth.com)** lists what's on around Boston, Cambridge and
Somerville: comedy, live music, theater, films, trivia, games, sports and community events.
It's for anyone looking for something to do tonight, this weekend or later. Browsing
needs no account. Signing in with Google lets you save events and make lists to share.

What you can do on the site is in [Using the site](docs/using-the-site.md).

## How it works

1. Every morning at 6:00, Boston time, a sync reads the sources in `config.toml`:
   venues' own pages and calendars, and a few listing services.
2. It sorts events into categories, merges duplicates, works out each venue's
   neighborhood, and saves everything in a database.
3. The website shows what was saved. If a source breaks, its saved events stay up and
   the site's owner gets an email.

It runs on AWS. On your own computer, files in `.data/` stand in for the database.
More in [How it works](docs/how-it-works.md).

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/), which fetches the right Python by itself.
[Node](https://nodejs.org) is only for the tests of the page's code, which are skipped
without it.

1. Get the code:

       git clone https://github.com/nsaronson/godosmth.git
       cd godosmth

2. Collect events. This takes a minute or two, and the website won't start until it
   has been done once:

       ./run.sh sync

3. Start the website, then open http://localhost:8000. There's no sign-in here, and
   you see everything the owner does:

       ./scripts/serve.sh

No keys are needed. Sources that use one are skipped until you add it
([keys](docs/adding-sources.md#keys)).

Other commands:

    ./run.sh preview                      # show what a sync would find, without saving
    ./run.sh preview wilbur               # just one source, by its name in config.toml
    ./run.sh test                         # run the tests
    ./run.sh test tests.site.test_search  # just one file of them
    PORT=8123 ./scripts/serve.sh          # the website on another port

## Where things are

| Path | What's there |
|---|---|
| `config.toml` | Sources, categories, and other settings you'd normally change |
| `social_calendar/` | The Python code: the sync (`main.py`) and the website's API (`api.py`) |
| `social_calendar/sources/` | Reading each kind of site or feed |
| `social_calendar/collecting/` | Running the sources: fetching pages politely, descriptions, prices, source health, the email about a sync |
| `social_calendar/storage/` | Saved events, people's choices, places, keys, and the ready-made list visitors get |
| `social_calendar/website/` | Sign-in, lists, notes, link previews, calendar feeds, emails about changes, and what the owner adds or corrects |
| `site/` | The pages: `index.html`, `privacy.html`, icons, `js/` and `css/`. `vendor/` holds the map library |
| `scripts/` | Running the site here, deploying it, and rebuilding the neighborhood maps |
| `tests/` | The tests |
| `template.yaml` | Everything the site uses on AWS |

## Making a change

Work on a branch and open a pull request. GitHub runs the tests on every push. Merging
to `main` puts the change live at godosmth.com, once the tests pass there too. The full
steps are in [CLAUDE.md](CLAUDE.md).

## Deploying

- Most changes go live by themselves when they reach `main`.
- Changes to `template.yaml` or `.secrets/` need `./scripts/deploy.sh`, run from your
  computer: [when to run it](docs/deploying.md#when-to-run-deploysh).
- For a new copy of the site, including `GOOGLE_CLIENT_ID` and the `AWS_ROLE_ARN` secret,
  follow [Deploying](docs/deploying.md) from the top.

## More to read

- [Using the site](docs/using-the-site.md): every feature, by what you want to do
- [Adding sources](docs/adding-sources.md): venues, weekly events, keys, and collecting politely
- [How it works](docs/how-it-works.md): syncing, choosing events, where data is kept, who sees what
- [Deploying](docs/deploying.md): setting it up on AWS, and publishing changes
- [Plan](docs/PLAN.md): decisions and their reasons
- [Progress](docs/PROGRESS.md): what's done and what's next
