# Putting a demo online

This is optional. The project is made to run on your own machine with `docker compose up`.

## The free way: Render

[Render](https://render.com) runs the whole demo in one free container, including the database. You need an account there and nothing else: no key, no settings, no second service.

1. Sign up at Render, for example with your GitHub account.
2. Open `https://render.com/deploy?repo=` followed by the address of this repository on GitHub, and confirm. Render reads [`render.yaml`](../render.yaml) and builds the [`Dockerfile`](../Dockerfile).
3. After a few minutes the page has its own address, ending in `.onrender.com`.

If that page asks for something you don't want to give, there is a second way: choose **New**, then **Web Service**, then **Public Git Repository**, paste the address of this repository, and pick the **Free** plan.

What to expect, checked in December 2026. Plans change, so look before you rely on one:

- Render says that free services [need no credit card](https://render.com/hosting/docker). Its staff also write that they [sometimes ask for one](https://community.render.com/t/want-free-instance/18762) to stop abuse.
- A free service [stops after 15 minutes without visitors](https://render.com/docs/free), and the next visitor waits about a minute. In three of my four tests it was awake within 45 seconds, also after a whole night. Once it took 21 minutes, and I don't know why. **Open the page yourself shortly before you show it to somebody.**
- Nothing is updated by itself. After a change, choose **Manual Deploy** at Render.

### What is different online

| | On your machine | Online |
|---|---|---|
| Who answers | The model you choose, or the rules | Only the rules, even if there is a key |
| Visitors | You | Everybody shares one demo, and the page says so |
| Starting over | Delete the database | A button on the first page, and every time the server wakes up |
| Email | A local test mailbox | Off. Tickets through the portal work completely |
| Limits | None | 200 tickets and 2,000 messages, until somebody starts over |

**There are no passwords.** Anyone can pick any person, including a technician. That's on purpose: all of the data is invented, and visitors should see both sides. But anyone can also write anything, and the next visitor can read it until the demo starts over.

I tested the container with the limits of the free plan, 512 MB of memory and a tenth of a processor: it used less than 380 MB, the page opened after 19 to 26 seconds, and starting over took up to 30. On Render itself, the whole demo story worked too, and starting over took 10 seconds. To try the limits on your machine:

```bash
docker build -t tierzero-online .
```

```bash
docker run --rm --memory 512m --cpus 0.1 -p 8000:8000 tierzero-online
```

It works the same way on any other host that builds a Dockerfile. The container listens on the port in `PORT`, or on 8000.

## With your own database

For a demo that keeps its tickets, or that uses a language model, use the image that Docker Compose uses and a Postgres database with the pgvector extension. Build it with `docker build --target app`, and set this as the start command:

```bash
/app/one-container.sh
```

And these variables:

| Variable | Value |
|---|---|
| `TIERZERO_DATABASE_URL` | The address of your database, `postgresql://...` |
| `TIERZERO_SESSION_SECRET` | A long random value. The default is public, because it's in this repository |
| `TIERZERO_PORTAL_URL` | The public address of the app |
| `TIERZERO_MODEL__PROVIDER` | `baseline` for the rules, or see below |
| `TIERZERO_MAIL__ENABLED` | `false`. The app only sends mail to a mail server on the same machine, on purpose |
| `PORT` | Most hosts set this themselves |

The web page and the worker share this container. 512 MB is just enough: it used 467 MB in my test. The first start builds the search index, which took 9 seconds on my machine and takes much longer on a small host. The database needs about 15 MB. [Neon](https://neon.com/docs/introduction/plans) has a free plan with pgvector, but the worker asks for new jobs all the time, so the database only rests while the app is stopped. I haven't tried this setup on a real host.

To start over, delete the database, create it again and restart the app. The demo tickets are added when there are no tickets yet. Put a login in front if you can, for example the access control of your host.

## One key for everybody

This works with your own database, as described above, because the count of answers has to survive a restart. Visitors don't need a key of their own. Set yours on the server, and switch on the shared-key mode:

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
