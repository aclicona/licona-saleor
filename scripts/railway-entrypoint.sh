#!/bin/sh
set -e

# Esperar a que la DB esté lista (override WAIT_FOR_DB solo para tests)
sh "${WAIT_FOR_DB:-/app/scripts/wait-for-db.sh}"

# Este entrypoint YA NO migra (B-386). Migra únicamente el preDeployCommand de
# saleor-api (`python manage.py migrate --noinput`); worker y beat esperan con
# scripts/wait-for-migrations.sh. Ver UPGRADE_NOTES.md (2026-10-05).

# Crear superusuario si no existe (CREATE_SUPERUSER=true). Corre en cada arranque.
# El comando lee DJANGO_SUPERUSER_EMAIL y DJANGO_SUPERUSER_PASSWORD del entorno: nunca
# interpolar esos valores en código ni pasarlos como argumentos (B-2662).
if [ "$CREATE_SUPERUSER" = "true" ]; then
  python manage.py createsuperuser --noinput --skip-if-exists
fi

# Iniciar el proceso según el rol del servicio
exec "$@"
