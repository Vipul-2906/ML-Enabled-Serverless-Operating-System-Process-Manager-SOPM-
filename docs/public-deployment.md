# Public deployment

SOPM serves a public demo that runs three attributed examples through the same database queue and worker as the private workspace. Guests can submit those published examples and see the results from their own browser session. Google sign-in, when configured, unlocks the workspace for custom inputs and saved workflows.

## Run on a host with Docker Compose

1. Copy `.env.public.example` to `.env.public`. Set `SOPM_PUBLIC_URL` to your exact external HTTPS origin. Generate independent values for `SOPM_SESSION_SECRET`, `SOPM_INTERNAL_TOKEN`, and `POSTGRES_PASSWORD`. For each value, use `openssl rand -hex 32` or your host's secret manager.
2. Start the four services. A separate project name gives the public installation its own persistent database volume.

   ```bash
   docker compose --project-name sopm-public --env-file .env.public \
     -f compose.yaml -f compose.public.yaml up --build --detach --wait
   ```

3. Point your domain to the host and configure an HTTPS reverse proxy. The gateway listens on the host's loopback interface. For example, use this Caddy configuration with your domain and the configured `SOPM_PORT`. Allow inbound ports 80 and 443 to the proxy. [Caddy reverse proxy setup](https://caddyserver.com/docs/quick-starts/reverse-proxy)

   ```caddyfile
   sopm.example.org {
       reverse_proxy 127.0.0.1:8080
   }
   ```

4. Verify the externally reachable URL before putting it on a resume. Run a guest example in the browser and run the public smoke test from a machine outside the host network.

   ```bash
   node --env-file=.env.public backend/scripts/public-smoke.mjs
   ```

For an existing platform with a managed database, use `DATABASE_URL` for the scheduler's PostgreSQL connection and supply the trusted CA when using `SOPM_DB_SSLMODE=verify-full`. The Compose overlay enables database TLS with a short-lived certificate for its private database network. The scheduler requires encryption in public mode. Expose only the gateway. The scheduler and worker address settings accept either `SOPM_SCHEDULER_URL` and `SOPM_WORKER_URL`, or the corresponding `_ADDRESS` values in `host:port` form.

## Enable account sign-in

The guest demo runs with no identity-provider credentials. To enable Google sign-in, create a Google OAuth web client and register `https://your-domain/auth/callback`, using the exact configured origin. Add `SOPM_GOOGLE_CLIENT_ID` and `SOPM_GOOGLE_CLIENT_SECRET` to the gateway's secret configuration, redeploy, then verify sign-in and sign-out from the public URL. Google supplies a stable account identifier, which SOPM uses to scope jobs and workflows. [Google OpenID Connect setup](https://developers.google.com/identity/openid-connect/openid-connect)

The local profile uses API tokens. Public mode uses secure browser sessions, checks the origin of mutation requests, and caps both simultaneous jobs and submission rates. Set the exact origin again if you move to another domain. Keep the session secret stable across gateway instances.

## Operating the website

- Monitor `/ready` from outside the host, and track queue age, worker exits, timeout counts, and database usage. `/health` checks the gateway process. `/ready` also checks the scheduler, database, and worker.
- Guest results expire about an hour after completion. Account job inputs and results expire after about 24 hours. The scheduler sweeps every five minutes. Saved workflows persist until their owner deletes them.
- Back up PostgreSQL on a schedule appropriate for the deployment and test restoring a backup. Keep backup retention aligned with the data policy for your host.
- The starter profile uses one instance of each service. An execution deadline or a temporary worker failure is reflected in job status. Requests may retry after a dead worker or an unavailable service, so an execution can run more than once.
- Publish performance figures from an identified deployment and workload, with sample count and measurement window. The demo shows job measurements from actual executions. The smoke test measures behavior and checks isolation.

## Public example sources

- Language detection runs an excerpt from Jules Verne's *Le tour du monde en quatre-vingts jours*. [Project Gutenberg edition](https://www.gutenberg.org/cache/epub/800/pg800-images.html)
- Sentiment analysis runs an excerpt of a Yelp review from Dimitrios Kotzias's *Sentiment Labelled Sentences* dataset, distributed by UCI under CC BY 4.0. [Dataset and attribution](https://archive.ics.uci.edu/dataset/331/sentiment+labelled+sentences)
- CSV analysis parses three state rows from the U.S. Census Bureau's comparison of the 2020 and 2010 resident populations. [Table E](https://www2.census.gov/programs-surveys/decennial/2020/data/apportionment/apportionment-2020-tableE.pdf)
