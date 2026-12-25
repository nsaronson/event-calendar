# Deploying

The site runs on AWS. This page is for whoever runs it: publishing changes, and setting up a new copy.

## What a push to main does

GitHub tests every push and pull request (`.github/workflows/test.yml`). When a push to `main`
passes, `scripts/release.sh` publishes the code, `config.toml` and the pages, then checks that the site
answers. It never touches the database.

GitHub signs in to AWS as a role that can do only that, only from this repository's `main`.

If the push changed `template.yaml`, the GitHub deploy stops, publishes nothing, and says so. Run
`deploy.sh`, and that publishes everything.

## When to run deploy.sh

Run `scripts/deploy.sh` from your computer after changing:

- `template.yaml`, which describes everything on AWS
- `.secrets/keys.json`, which git doesn't have
- any of the settings below

Everything else goes live from `main`. Start from an up-to-date `main`, since it publishes
whatever is in your folder.

    ALERT_EMAIL=you@example.com SIGNIN_EMAILS=you@gmail.com \
      GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ./scripts/deploy.sh

Give every setting each time. Without `GOOGLE_CLIENT_ID`, nobody new can sign in. The script runs the
tests first, and is safe to rerun.

| Setting | What it is |
|---|---|
| `ALERT_EMAIL` | Gets an email when a source or the sync breaks. Change emails are sent from it, and the Google account with this address gets the Dashboard. Required |
| `SIGNIN_EMAILS` | Google accounts that can get change emails, separated by commas. Anyone can sign in without being here. Required |
| `GOOGLE_CLIENT_ID` | Turns on sign-in. From [step 4](#4-set-up-google-sign-in) |
| `DOMAIN` | The site's own domain: `godosmth.com` unless you set it. Empty (`DOMAIN=`) for none |
| `OLD_DOMAIN` | An earlier domain that redirects to it: `nathancalendar.com` unless you set it. Empty for none |
| `AWS_REGION` | `us-east-1` unless you set it. A site with its own domain has to be there |

## Set up a new copy

You need [uv](https://docs.astral.sh/uv/), an AWS account, and AWS credentials on your computer.
The scripts fetch the AWS tools themselves.

### 1. Choose an address

- **No domain**: use `DOMAIN= OLD_DOMAIN=` in every deploy, and the site gets a CloudFront address.
- **Your own domain**: it needs a public Route 53 hosted zone in the same AWS account. Use
  `DOMAIN=yourdomain.example OLD_DOMAIN=`. [Domain](#domain) has more.

Without these, the deploy looks for godosmth.com in your account and stops.

### 2. Add your keys

If you have any, put them in `.secrets/keys.json` ([keys](adding-sources.md#keys)). The deploy uploads them.
You can also add them later and deploy again.

### 3. Deploy

    DOMAIN= OLD_DOMAIN= ALERT_EMAIL=you@example.com SIGNIN_EMAILS=you@gmail.com ./scripts/deploy.sh

This creates everything. It ends by checking that the site shows events, and there are none yet, so the
first time it stops after a few minutes with "Published, but the site didn't answer properly
afterwards" and the site's address. That's expected. Note the address, then open your email:

- Confirm the alert subscription AWS sends to `ALERT_EMAIL`.
- Click the Amazon SES verification link sent to `ALERT_EMAIL` and to each address in
  `SIGNIN_EMAILS`. Without it, change emails can't be sent.

### 4. Set up Google sign-in

This takes about two minutes, at [console.cloud.google.com](https://console.cloud.google.com):

1. Create a project, or reuse one.
2. Under *Google Auth Platform*, set it up as External. While it's in **Testing**, only the accounts under
   *Audience* > *Test users* can sign in. To let anyone in, choose *Audience* > **Publish app**. Sign-in
   only asks for name and email, which aren't sensitive scopes.
3. Under *Clients*, create a **Web application** client. In *Authorized JavaScript origins*, add the site
   address from step 3, plus `http://localhost` and `http://localhost:8000` for local testing. No
   redirect URIs are needed.
4. Copy the client ID.

### 5. Copy what's on your computer

Do this once, before you start using the hosted site:

    ./scripts/copy-local-data.sh

It copies saved events, venue positions, and the sources and reminders added on the site. It also
copies saves, home address and hidden venues, but only those made [signed in with Google
locally](#try-google-sign-in-on-your-computer). Ones made without a sign-in belong to a test account and are
skipped. Anything already on AWS under the same key is overwritten. Nothing else is deleted.

If you skip this, the site stays empty until the 6:00 sync, and the next deploy ends with the same message
as the first.

### 6. Deploy again, with the client ID

    DOMAIN= OLD_DOMAIN= ALERT_EMAIL=... SIGNIN_EMAILS=... \
      GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ./scripts/deploy.sh

### 7. Let GitHub publish

1. In a copy of this repository, first change `SUBJECT` in `scripts/setup_github.sh` to your own.
2. Run `./scripts/setup_github.sh`. It makes the role GitHub signs in with, and prints its address.
3. On GitHub, add that address as a repository secret named `AWS_ROLE_ARN`.

From then on, pushing to `main` publishes.

## Domain

The site is at `godosmth.com`, registered at Squarespace with its DNS in Route 53. `nathancalendar.com`
redirects there; it's registered in the same AWS account. The deploy makes the certificate and DNS
records, and sends `www` and the CloudFront address to the domain.

To use another domain:

1. Give it a Route 53 hosted zone in the account.
2. Add its address to the Google client's *Authorized JavaScript origins*.
3. Deploy with `DOMAIN=` set to it. Change the default in `scripts/deploy.sh` to keep it.
4. Link previews name godosmth.com in full. Change it in `site/index.html` and
   `social_calendar/website/previews.py`.

## Secrets

- `.secrets/` is never committed. `deploy.sh` copies `keys.json` to AWS Parameter Store.
- The secret that signs logins and calendar feed links is made on the first deploy, as
  `/social-calendar/session-secret`. To sign everyone out and break every feed link, delete it there and
  deploy again.
- `ALERT_EMAIL`, `SIGNIN_EMAILS` and `GOOGLE_CLIENT_ID` are given to `deploy.sh`, not kept in the repository.

## Try Google sign-in on your computer

    GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ADMIN_EMAILS=you@gmail.com ./scripts/serve.sh

Open http://localhost:8000. Google needs "localhost", not 127.0.0.1. Any account can sign in.
`ADMIN_EMAILS` keeps the Dashboard to you. Without it, every account that signs in has it.
