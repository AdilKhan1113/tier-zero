# Putting a demo online

This is optional. The project is made to run on your own machine with `docker compose up`.

## Before you do

- **There are no passwords.** Anyone who opens the page can pick any person, including a technician. All of the data is invented, so nothing real can leak, but visitors can write anything into tickets. Put a login in front if you can, for example the access control of your host.
- **Decide who answers.** Without an API key, the rule-based agent answers for free, and nothing leaves your server. With a key, a language model answers, and everybody uses your key: see [One key for everybody](#one-key-for-everybody). Never set a paid key without the limit described there.
- **Set `TIERZERO_SESSION_SECRET`** to a long random value. The default is public, because it's in this repository.
- **Email won't work.** The app only sends mail to a mail server on the same machine, on purpose. Tickets through the portal work completely. Pause "email_intake" on the Automations page, or the log fills up with failed attempts to reach a mailbox.

## What it needs

| | |
|---|---|
| Containers | One, with the web page and the worker together |
| Memory | 512 MB is just enough: it used 467 MB in my test |
| Database | Postgres with the pgvector extension, about 15 MB. Tested with versions 16 and 17 |

## One container

The image can run both parts. Set this as the start command:

```bash
/app/one-container.sh
```

And these variables:

| Variable | Value |
|---|---|
| `TIERZERO_DATABASE_URL` | The address of your database, `postgresql://...` |
| `TIERZERO_SESSION_SECRET` | A long random value |
| `TIERZERO_PORTAL_URL` | The public address of the app |
| `TIERZERO_MODEL__PROVIDER` | `baseline` |
| `PORT` | Most hosts set this themselves |

The first start builds the search index. That took 9 seconds on my machine and will take longer on a small host.

## One key for everybody

Visitors don't need a key of their own. Set yours on the server, and switch on the shared-key mode:

| Variable | Value |
|---|---|
| `TIERZERO_MODEL__PROVIDER` | `auto` |
| `GOOGLE_API_KEY` or `ANTHROPIC_API_KEY` | Your key, as a secret of your host. Never put it into the repository |
| `TIERZERO_SHARED_KEY__ENABLED` | `true` |
| `TIERZERO_SHARED_KEY__TICKETS_PER_DAY` | How many tickets the model may answer in any 24 hours, for all visitors together. 60 by default |

What happens then:

- When the allowance is used up, the rule-based agent answers new tickets.
- When the model can't be reached, the rules start the ticket again from the beginning, and nothing from the interrupted run is sent. New tickets go straight to the rules for ten minutes.
- The pages say who answers, how many tickets are left, and that the text goes to the company behind the model.
- The key stays on the server. No page and no answer contains it.

The limit is for everybody together, because the demo can't tell visitors apart. One person can use up the whole day. The demo keeps working after that, with the rules.

**Google's rules for free keys.** I read these in the 2025 versions of the [terms for the Gemini API](https://ai.google.dev/gemini-api/terms), so check the current text before you go online:

- A service for people in the EU, Norway, Iceland, Liechtenstein, Switzerland or the UK has to use a paid key. A public page can be opened from there, so **a free key is for your own use and for showing the demo yourself**, not for a page that is open to the world.
- Google may read what a free key sends, and use it to improve its products. Nobody should enter anything personal.
- The service must not be aimed at people under 18.

## Free plans

Checked in December 2026. Plans change, so look before you rely on one.

- **Render** can run the image as a free web service. It [stops after 15 minutes without visitors](https://render.com/docs/free), and the next visitor waits about a minute. There is no free plan for separate background workers, which is why both parts share one container here. While it sleeps, no deadlines or reminders run.
- **Neon** has a [free Postgres plan](https://neon.com/docs/introduction/plans) with 1 GB of storage per project and 100 compute hours per month (an hour of the smallest size counts as a quarter). The worker asks for new jobs all the time, so the database only rests while the app is stopped.

I tested the single container with 512 MB of memory and a local database. I haven't deployed it to either of these hosts.

## Starting over

The demo tickets are added when there are no tickets yet. To reset the demo, delete the database, create it again and restart the app.
