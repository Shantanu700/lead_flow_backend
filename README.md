# LeadFlow backend

Django REST API for the LeadFlow CRM (Python 3.14, uv, Celery).

**Frontend repository:** [lead_flow_frontend](https://github.com/Shantanu700/lead_flow_frontend) (Next.js). The app needs both; the steps below run them together.

## Run LeadFlow locally

### Prerequisites

- [Git](https://git-scm.com)
- [Docker](https://docs.docker.com/get-docker/) with Docker Compose (runs the backend, Postgres and Redis)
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
python -m pytest                           # tests
```

## Hosted: Render + Supabase

`render.yaml` is a Render Blueprint: a free web service built from `docker/prod/Dockerfile`, plus a free Key Value (Redis) instance, both in Singapore. Postgres is the `leadflow` database on Supabase.

1. In Render: **New > Blueprint**, pick this repo. When asked, fill in:
   - `DATABASE_URL`: the Supabase **session pooler** URI with the database set to `leadflow` and `?sslmode=require`. Render can't reach Supabase's direct (IPv6-only) host.
   - `CSRF_TRUSTED_ORIGINS` and `CORS_ALLOWED_ORIGINS`: the frontend Worker's origin, e.g. `https://leadflow.<subdomain>.workers.dev`.
2. Each start runs `docker/prod/render-start.sh`: `makemigrations`, `migrate`, then uvicorn. Render's own `*.onrender.com` host is added to `ALLOWED_HOSTS` automatically.
3. The frontend Worker proxies `/api/` and `/core/` to this service, so the browser sees one site and the `SameSite=Lax` session cookie works without a custom domain.

The free instance sleeps after 15 minutes idle; the first request after that takes 30 to 60 seconds. Migrations are generated on each deploy because they're gitignored: commit them once models start changing, or a changed model won't migrate.

## Production

The prod stack (`docker/prod/`) runs a slim image with no dev dependencies: uvicorn (4 workers) on http://localhost:8020, a Celery `worker` and `beat`, and a one-shot `migrate` service that must succeed before the others start. Static files are collected at build time and served by WhiteNoise.

Unlike dev, it brings **no Postgres or Redis of its own**. It joins the external Docker network `dev_db_network` and expects a Postgres container named `postgres_db` and a Redis container named `redis` on it.

### First deploy

1. **Shared services:** make sure `postgres_db` and `redis` are running on `dev_db_network` (`docker network create dev_db_network` if the network doesn't exist yet).
2. **Role and database:** `create_database` is dev only, so create them once as a Postgres superuser:
   ```bash
   docker exec -it postgres_db psql -U postgres \
     -c "CREATE ROLE leadflow LOGIN PASSWORD '<strong password>'" \
     -c "CREATE DATABASE leadflow_prod OWNER leadflow"
   ```
3. **Settings:**
   ```bash
   cp docker/prod/.env.example docker/prod/.env
   ```
   Fill in `DJANGO_SECRET_KEY` (a fresh one, not the dev key) and the password in `DATABASE_URL`. Set `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` to the real API host and frontend origin. Redis uses index 3.
4. **Migration files:** `**/migrations/` is gitignored and the prod image only copies what is on disk, so generate them first. Starting the dev stack once does this (its `start.sh` runs `makemigrations`), or run `docker exec leadflow_dev_web python manage.py makemigrations`. Without them `migrate` succeeds but creates no app tables.
5. **Start:**
   ```bash
   docker compose -f docker/prod/docker-compose.yml up -d --build
   docker compose -f docker/prod/docker-compose.yml ps   # web should become "healthy"
   ```
6. **First user:** there is no sample data (`seed_fixtures` refuses when `DJANGO_DEBUG=0`). Register through the frontend, or create an admin:
   ```bash
   docker exec -it leadflow_prod_web python manage.py createsuperuser
   ```

### HTTPS

With `DJANGO_DEBUG=0` the session and CSRF cookies are `Secure`, so outside `localhost` the API must be reached over HTTPS. Put a TLS-terminating reverse proxy (Nginx, Caddy, Traefik) in front of port 8020; uvicorn already trusts its `X-Forwarded-*` headers. The frontend and API should share a registrable domain (e.g. `app.example.com` and `api.example.com`) so the default `SameSite=Lax` cookie is sent.

### Updating, logs and stopping

```bash
git pull
docker exec leadflow_dev_web python manage.py makemigrations   # if models changed
docker compose -f docker/prod/docker-compose.yml up -d --build  # rebuild; migrate runs again first

docker compose -f docker/prod/docker-compose.yml logs -f web worker beat
docker compose -f docker/prod/docker-compose.yml down           # stop; data lives in postgres_db
```

After editing `docker/prod/.env`, run the same `up -d` again; compose recreates the affected containers. `web` reports its health at `/api/health/`, which checks both Postgres and Redis.

See `CLAUDE.md` for conventions and the env and migration workflow.
