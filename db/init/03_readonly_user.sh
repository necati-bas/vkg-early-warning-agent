#!/bin/sh
# Ontop (and therefore the agent) gets a read-only database user.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v pw="$ONTOP_DB_PASSWORD" <<'EOSQL'
CREATE ROLE ontop_reader LOGIN PASSWORD :'pw';
GRANT USAGE ON SCHEMA public TO ontop_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ontop_reader;
EOSQL
