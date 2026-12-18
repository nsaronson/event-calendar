# Social calendar

Every morning at 6:00 (Boston time) this collects events from the venues and
teams in `config.toml` and publishes them to Google Calendar, one calendar per
category.

## Everyday use
Edit `config.toml`, then:

    ./run.sh preview            # show what would be published
    ./run.sh preview wilbur     # just one source
    ALERT_EMAIL=you@example.com ./scripts/deploy.sh

- Delete an event in Google Calendar and it stays deleted.
- If a site breaks, its existing events stay and you get an email.
- Every source is a venue's or listing site's own public page or feed whose
  terms allow this kind of personal, low-volume use. Gillette Stadium's and
  JamBase's terms forbid automated access, so they are not used directly.

## One-time setup
1. **Google.** At console.cloud.google.com create a project and enable the
   *Google Calendar API*. Under *Google Auth Platform*, set the audience to
   External and **publish the app to production** (in Testing, the login
   expires every 7 days). Create a client of type *Desktop app* and download
   its JSON file. Then run:

       ./scripts/authorize.sh ~/Downloads/client_secret_XXXX.json

   Google will warn that the app is unverified, because it's your own; choose
   Advanced, then continue. The app can only see calendars it creates.
2. **Ticketmaster** (Celtics, Orpheum, House of Blues, MGM Music Hall,
   Gillette concerts). Sign up at developer.ticketmaster.com; a key is
   created automatically under *My Apps* ("Consumer Key"). Save it as
   `.secrets/keys.json`:

       {"ticketmaster": "YOUR_KEY"}

   Until then those sources are skipped and everything else works.
3. **Try it** from this computer: `./run.sh sync`
4. **AWS.** With working AWS credentials, run the deploy command above, then
   confirm the alert subscription email.

Once deployed, use the deployed version rather than `./run.sh sync`: the two
keep separate records of which calendars they created.
