#!/bin/bash
# Runs once, when the database is made. Imports read files from strangers, so their user cannot reach the accounts.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v web="$DUKAAN_WEB_DATABASE_PASSWORD" -v imports="$DUKAAN_IMPORTS_PASSWORD" <<'SQL'
create role dukaan_web login password :'web';
create role dukaan_imports login createdb nosuperuser password :'imports';
create database dukaan_web owner dukaan_web;
revoke connect on database dukaan_web from public;
SQL
