#!/bin/sh
set -eu

# Compose waits for a healthy database, but a short retry loop keeps the
# container reliable when it is started with `docker run` or in CI as well.
attempt=1
while ! python -c "import django, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); django.setup(); from django.db import connection; connection.ensure_connection()" >/dev/null 2>&1; do
    if [ "$attempt" -ge 30 ]; then
        echo "База данных недоступна после 30 попыток." >&2
        exit 1
    fi
    echo "Ожидание PostgreSQL (попытка $attempt/30)..."
    attempt=$((attempt + 1))
    sleep 2
done

python manage.py migrate --noinput

exec "$@"
