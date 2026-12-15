#!/usr/bin/env bash
# Brings the production data's dates up to today (manage.py freshen_dates), from this machine: Render's free plan
# has no shell. Shows a dry run and asks before changing anything.
#
#   docker/prod/freshen.sh              # work out the shift from the newest note
#   docker/prod/freshen.sh --days -12   # or give it; a negative shift undoes one
#
# The production DATABASE_URL comes from $PROD_DATABASE_URL, or is asked for without echoing. It is passed to the
# container through the environment, never on a command line. Needs the dev image: build it with the dev compose.
set -euo pipefail
cd "$(dirname "$0")/../.."

export DATABASE_URL="${PROD_DATABASE_URL:-}"
if [ -z "$DATABASE_URL" ]; then
  read -rsp "Production DATABASE_URL: " DATABASE_URL
  echo
fi
[ -n "$DATABASE_URL" ] || { echo "No DATABASE_URL given." >&2; exit 1; }

# settings.py loads backend/.env over the environment, so mount an empty one in its place.
empty=$(mktemp)
trap 'rm -f "$empty"' EXIT
run() {
  docker run --rm -v "$PWD:/backend" -v "$empty:/backend/.env:ro" -e DATABASE_URL \
    -e DJANGO_SECRET_KEY=freshen-only -e DJANGO_DEBUG=0 leadflow:dev python manage.py freshen_dates "$@"
}

run --dry-run "$@"
read -rp "Apply this to production? [y/N] " ok
[ "$ok" = y ] || { echo "Nothing changed."; exit 0; }
run --yes "$@"
