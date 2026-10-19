#!/bin/sh
# The image invokes this only when initializing an empty PostgreSQL data volume.
set -eu

: "${APP_DB_NAME:?Set APP_DB_NAME}"
: "${APP_DB_USER:?Set APP_DB_USER}"
: "${APP_DB_PASSWORD:?Set APP_DB_PASSWORD}"

psql --username "$POSTGRES_USER" --dbname postgres --set ON_ERROR_STOP=1 \
    --set app_database="$APP_DB_NAME" \
    --set app_user="$APP_DB_USER" \
    --set app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE :"app_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE DATABASE :"app_database" OWNER :"app_user";
SQL
