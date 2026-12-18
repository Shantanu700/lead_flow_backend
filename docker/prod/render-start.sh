#!/bin/sh
# Start command on Render (render.yaml) and on our server (docker-compose.yml).
# There's no separate pre-deploy step, so migrations run here on every start.
set -e
# ponytail: migrations are gitignored, so each deploy generates them afresh.
# Fine for new tables, but a changed model yields a fresh 0001 that migrate
# treats as already applied. Commit migrations once the schema starts changing.
python manage.py makemigrations --noinput
python manage.py migrate --noinput
# Two workers by default: they fit a free Render instance's 512 MB.
exec uvicorn config.asgi:application --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" --proxy-headers --forwarded-allow-ips "*"
