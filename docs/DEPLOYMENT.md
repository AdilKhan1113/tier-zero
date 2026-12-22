# Putting a demo online

This is optional. The project is made to run on your own machine with `docker compose up`.

## Before you do

- **There are no passwords.** Anyone who opens the page can pick any person, including a technician. All of the data is invented, so nothing real can leak, but visitors can write anything into tickets. Put a login in front if you can, for example the access control of your host.
- **Leave out the API key.** With a key, every visitor's ticket costs you money. Without one, the rule-based agent answers for free.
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

## Free plans

Checked in December 2026. Plans change, so look before you rely on one.

- **Render** can run the image as a free web service. It [stops after 15 minutes without visitors](https://render.com/docs/free), and the next visitor waits about a minute. There is no free plan for separate background workers, which is why both parts share one container here. While it sleeps, no deadlines or reminders run.
- **Neon** has a [free Postgres plan](https://neon.com/docs/introduction/plans) with 1 GB of storage per project and 100 compute hours per month (an hour of the smallest size counts as a quarter). The worker asks for new jobs all the time, so the database only rests while the app is stopped.

I tested the single container with 512 MB of memory and a local database. I haven't deployed it to either of these hosts.

## Starting over

The demo tickets are added when there are no tickets yet. To reset the demo, delete the database, create it again and restart the app.
