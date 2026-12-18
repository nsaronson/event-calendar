# Going Out (social calendar)

Every morning at 6:00 (Boston time) this collects events from the venues and
teams in `config.toml` into a DynamoDB table. A small website lets you browse
them: Tonight, This weekend, Upcoming, New, Starred and Been to views, plus
search, category filters, distance from your home address, and star, hide and
going. Repeating events (weekly trivia, multi-night runs) are spotted
automatically, and you can hide one date, a whole series, or a venue. Each event has
"Add to Google Calendar" and `.ics` buttons. You sign in with your Google
account; only the accounts you list can get in.

Plans and decisions: `docs/PLAN.md`.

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

## What the site does for you
- **Stays signed in** for 30 days after one Google sign-in. Settings → Sign out.
- **Calendar feed** (Settings): subscribe once in Google Calendar; your starred
  and going events stay in sync, including time changes and cancellations.
  "Make a new link" retires the old one.
- **Change emails**: if something you starred or are going to changes time,
  is renamed, moves or disappears from the venue's listing, you get one email
  listing the changes. Off switch in Settings.
- **For you**: suggestions from what you've starred and gone to (more dates of
  the same show, the same performer, venues you like, what friends are going to).
- **Friends**: everyone on the sign-in list sees each other's stars and
  "going" (Friends view), unless they switch sharing off in Settings.
- **Source health** (Settings): when each source last worked and how many
  events it found. If a source suddenly finds far fewer events than usual, its
  saved events are kept and you get an alert; if the lower number holds for 3
  days it's accepted.
- **Duplicates**: the same show from two sources is shown once, preferring the
  venue's own listing.

## Adding friends
1. Add their Gmail address to `SIGNIN_EMAILS` (comma-separated) and redeploy.
2. While the Google sign-in app is in Testing, also add them under Google
   Auth Platform → Audience → Test users.
3. The deploy asks Amazon SES to verify each address (they get a link to
   click) so change emails can reach them.

## Adding sources from the website
Settings → **Add or suggest a source…**
- Paste a venue's events page. It's checked (robots.txt, then whether its
  events can be read on their own: schema.org event data or a Squarespace
  events page) and shows a preview. **Add source** collects it straight away
  and every morning after that.
- **Add a weekly event** for regular nights (trivia, open mics).
- Anything else: **Save as a reminder**. `./run.sh reminders` lists them, so
  they can be added by hand later.

Only add sites whose terms allow automated reading; the app can check
robots.txt but not a site's terms.

## Deploying to AWS
You need working AWS credentials. Then:

1. **First deploy** (creates everything and prints the site address):

       ALERT_EMAIL=you@example.com SIGNIN_EMAILS=you@gmail.com ./scripts/deploy.sh

   Confirm the alert subscription email AWS sends you.
2. **Google sign-in** (about two minutes). At console.cloud.google.com:
   - Create a project (or reuse one).
   - Under *Google Auth Platform*, set it up as External. Leave it in
     **Testing** and add your Google account under *Audience* > *Test users*;
     then only those accounts can sign in at all. (Sign-in only asks for name
     and email, so the 7-day expiry and verification don't apply.)
   - Under *Clients*, create a **Web application** client. In *Authorized
     JavaScript origins*, add the site address from step 1, plus
     `http://localhost` and `http://localhost:8000` for local testing. No
     redirect URIs are needed.
   - Copy the client ID.
3. **Deploy again** with it:

       ALERT_EMAIL=... SIGNIN_EMAILS=... GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ./scripts/deploy.sh

Rerun the same command after any change.

4. **Once, after the first deploy**: copy what's on this computer (stars,
   home address, hidden venues, sources and reminders added on the site) to AWS:

       ./scripts/copy-local-data.sh

5. Click the Amazon SES verification link emailed to each address, or change
   emails can't be sent.

## Ticketmaster sources
Celtics, Orpheum, House of Blues, MGM Music Hall and Gillette concerts need
your own key from developer.ticketmaster.com (*My Apps*, "Consumer Key"),
saved as `.secrets/keys.json`: `{"ticketmaster": "YOUR_KEY"}`. Without one
they're skipped.
