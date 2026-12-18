# Social calendar

Every morning at 6:00 (Boston time) this collects events from the venues and
teams in `config.toml` and saves them to a DynamoDB table. A website for
searching, filtering and adding events to your calendar is next; see
`docs/PLAN.md`.

## Everyday use
Edit `config.toml`, then:

    ./run.sh preview            # show what would be saved
    ./run.sh preview wilbur     # just one source
    ./run.sh sync               # save to .data/events.json on this computer
    ./run.sh test
    ALERT_EMAIL=you@example.com ./scripts/deploy.sh

- If a site breaks, its saved events stay and you get an email.
- An event a venue stops listing is marked "gone", not deleted.
- Every source is a venue's or listing site's own public page or feed whose
  terms allow this kind of personal, low-volume use. Gillette Stadium's,
  JamBase's and ESPN's terms forbid automated access, so they are not used.

## Ticketmaster sources
Celtics, Orpheum, House of Blues, MGM Music Hall and Gillette concerts need
your own key from developer.ticketmaster.com (*My Apps*, "Consumer Key"),
saved as `.secrets/keys.json`: `{"ticketmaster": "YOUR_KEY"}`. Without one
they're skipped.

## Deploying
With working AWS credentials, run the deploy command above, then confirm the
alert subscription email.
