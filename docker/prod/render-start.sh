#!/bin/sh
# Render start command (render.yaml). Free instances have no pre-deploy step,
# so migrations run here on every start.
set -e
# ponytail: migrations are gitignored, so each deploy generates them afresh.
# Fine for new tables, but a changed model yields a fresh 0001 that migrate
# treats as already applied. Commit migrations once the schema starts changing.
python manage.py makemigrations --noinput
python manage.py migrate --noinput
# Two workers fit the free instance's 512 MB.
exec uvicorn config.asgi:application --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers 2 --proxy-headers --forwarded-allow-ips "*"
