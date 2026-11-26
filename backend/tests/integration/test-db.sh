#!/bin/sh
set -eu
# Fixtures and migrations run in a disposable database on the local cluster.
db="knn_test_$(date +%s)_$$"
createdb -U postgres "$db"
trap 'dropdb -U postgres "$db"' EXIT
sh /knn/migrations/apply.sh "$db"
sh /knn/migrations/apply.sh "$db"
psql -X -U postgres -d "$db" -v ON_ERROR_STOP=1 -f /knn/tests/database.sql
