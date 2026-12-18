# LeadFlow backend

Django REST API for the LeadFlow CRM (Python 3.14, uv).

**Frontend repository:** [lead_flow_frontend](https://github.com/Shantanu700/lead_flow_frontend) (Next.js). The app needs both; the steps below run them together.

## Run LeadFlow locally

### Prerequisites

- [Git](https://git-scm.com)
- [Docker](https://docs.docker.com/get-docker/) with Docker Compose (runs the backend and Postgres)
- [Bun](https://bun.sh) (the frontend's package manager)
- [mkcert](https://github.com/FiloSottile/mkcert) (local HTTPS certificates that browsers trust)

### Steps

1. **Clone both repositories side by side:**
   ```bash
   mkdir leadflow && cd leadflow
   git clone https://github.com/Shantanu700/lead_flow_backend.git backend
   git clone https://github.com/Shantanu700/lead_flow_frontend.git frontend
   ```
2. **Trust local HTTPS certificates** (once per machine; it may ask for your password):
   ```bash
   mkcert -install
   ```
3. **Start the backend:**
   ```bash
   cd backend
   cp .env.example .env
   # Set DJANGO_SECRET_KEY in .env, e.g. to the output of:
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"
   mkdir -p certs
   mkcert -cert-file certs/localhost.pem -key-file certs/localhost-key.pem localhost 127.0.0.1 ::1
   docker compose -f docker/dev/docker-compose.yml up -d --build
   docker logs -f leadflow_dev_web   # wait for "Starting development server", then Ctrl+C
   ```
   The first start creates the database, runs the migrations, loads sample data and prints the demo login (`demo@example.com` and its password; set `DEMO_PASSWORD` in `.env` beforehand to choose it). The API is at https://localhost:8011, with docs at https://localhost:8011/api/schema/swagger-ui/.
4. **Start the frontend** (in a second terminal, from the `leadflow` folder):
   ```bash
   cd frontend
   bun install
   mkdir -p certificates
   mkcert -cert-file certificates/localhost.pem -key-file certificates/localhost-key.pem localhost 127.0.0.1 ::1
   bun dev
   ```
5. **Open https://localhost:3000** and sign in as `demo@example.com` with the password from step 3, or register a new account.

### Stopping and resetting

```bash
cd backend
docker compose -f docker/dev/docker-compose.yml down      # stop; the data is kept
docker compose -f docker/dev/docker-compose.yml down -v   # stop and delete the database
docker exec leadflow_dev_web python manage.py seed_fixtures --reset   # fresh sample data
```

In development the `web` container runs `docker/dev/start.sh`: `create_database`, migrations, `seed_fixtures --if-empty`, then the HTTPS dev server. Restarts keep the data in the `pgdata` volume; Postgres is also reachable from the host on port 5433.

### Useful commands

Run them in the web container (`docker exec -it leadflow_dev_web zsh`):

```bash
python manage.py create_database           # create the role and database if missing
python manage.py seed_fixtures --reset     # replace all leads with fresh sample data
python manage.py freshen_dates             # move existing data's dates up to today
python -m pytest                           # tests
```

## Hosted: Render + Supabase (standby)

Render suspended the free workspace on 17 December 2026, so the live API moved to our server (below). The Render service is kept as it is: it shares the database and secret key, and comes back when the free hours reset. If it resumes on an older commit, deploy the latest once: `render deploys create srv-dc7iqe97lnhs73abh6tg`. Repointing the clients back to it is all a switch takes.

`render.yaml` is a Render Blueprint: a free web service in Singapore, built from `docker/prod/Dockerfile`. Postgres is the `leadflow` database on Supabase.

1. In Render: **New > Blueprint**, pick this repo. When asked, fill in:
   - `DATABASE_URL`: the Supabase **session pooler** URI with the database set to `leadflow` and `?sslmode=require`. Render can't reach Supabase's direct (IPv6-only) host.
   - `CSRF_TRUSTED_ORIGINS` and `CORS_ALLOWED_ORIGINS`: the frontend Worker's origin, e.g. `https://leadflow.playernotk.me` (comma-separate several, no trailing slash).
2. Each start runs `docker/prod/render-start.sh`: `makemigrations`, `migrate`, then uvicorn. Render's own `*.onrender.com` host is added to `ALLOWED_HOSTS` automatically.
3. The frontend Worker proxies `/api/` and `/core/` to this service, so the browser sees one site and the `SameSite=Lax` session cookie works without a custom domain.

The free instance sleeps after 15 minutes idle; the first request after that takes 30 to 60 seconds. Migrations are generated on each deploy because they're gitignored: commit them once models start changing, or a changed model won't migrate.

## Production (our server)

The live API runs on our own server at https://leadflow-api.playernotk.me, next to munim and KhataFlow. The stack in `docker/prod/` is one slim container (`leadflow_prod_web`, no dev dependencies) on the external Docker network `db_network`. The server's Cloudflare tunnel (the `cloudflared` container in munim's stack) reaches it there and provides HTTPS, so no port is opened to the internet. The database stays on Supabase.

Each start runs `docker/prod/render-start.sh`: `makemigrations`, `migrate`, then uvicorn with 2 workers, the same script Render runs. Static files are collected at build time and served by WhiteNoise.

### First deploy

1. **Code:** clone this repo on the server.
2. **Settings:**
   ```bash
   cp docker/prod/.env.example docker/prod/.env
   ```
   Fill in `DJANGO_SECRET_KEY` and `DATABASE_URL` with the values Render had (its Environment tab), so sessions survive the move. Add `FCM_SERVICE_ACCOUNT` and `CRON_SECRET` for push notifications.
3. **Start:**
   ```bash
   docker compose -f docker/prod/docker-compose.yml up -d --build
   docker compose -f docker/prod/docker-compose.yml ps    # leadflow-web should become "healthy"
   curl -s http://127.0.0.1:8020/api/health/
   ```
4. **Tunnel:** add the hostname to the tunnel's `config.yml`, above the final catch-all rule, then restart `cloudflared`:
   ```yaml
     - hostname: leadflow-api.playernotk.me
       service: http://leadflow_prod_web:8000
   ```
   In Cloudflare DNS for `playernotk.me`, add a proxied CNAME `leadflow-api` pointing to `<tunnel id>.cfargotunnel.com`.

### Keeping the data current

Sample data is dated relative to the day it was loaded, so after a while today's follow-ups and this month's figures go empty. `freshen_dates` moves every lead and note date forward so the newest note lands today; only dates change. It works out the shift itself (`--days N` overrides it, and a negative number undoes a shift), and `--dry-run` reports without changing anything.

For production, run it from your machine against the Supabase database:

```bash
docker/prod/freshen.sh   # asks for the production DATABASE_URL, shows a dry run, then asks before applying
```

The URL can also come from `PROD_DATABASE_URL`. The script uses the dev image, so build that first.

### Updating, logs and stopping

```bash
git pull
docker compose -f docker/prod/docker-compose.yml up -d --build  # rebuild; migrations run on start

docker compose -f docker/prod/docker-compose.yml logs -f leadflow-web
docker compose -f docker/prod/docker-compose.yml down           # stop; the data is in Supabase
```

After editing `docker/prod/.env`, run the same `up -d` again; compose recreates the affected containers. `leadflow-web` reports its health at `/api/health/`, which checks the database.

See `CLAUDE.md` for conventions and the env and migration workflow.
