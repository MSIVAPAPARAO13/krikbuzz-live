# Backup & Restore Runbook

PostgreSQL 17 (`postgres` service, volume `krikbuzz_pg_data`) holds all authoritative Krikbuzz Live state. Redis is ephemeral Pub/Sub and rate-limit state and does not require snapshot backups.

## Taking a Logical Backup (`pg_dump`)

Using Docker Compose against a running PostgreSQL container:

```powershell
# PowerShell example creating a timestamped custom-format dump
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
docker exec krikbuzz-postgres pg_dump -U postgres -Fc -Z 6 krikbuzz > "krikbuzz-$ts.dump"
```

Linux/CI shell equivalent:

```bash
ts=$(date +%Y%m%d-%H%M%S)
docker exec krikbuzz-postgres pg_dump -U postgres -Fc -Z 6 krikbuzz > "krikbuzz-${ts}.dump"
```

Custom format (`-Fc`) includes compressed tables, constraints, stored generated columns, sequences, identity counters, and integrity triggers while allowing `pg_restore` verification. Store backups encrypted at rest outside the database host.

## Verifying a Backup Using a Disposable Database

Never test restore directly against the live production or development database. Always restore into an isolated disposable database first:

```bash
# 1. Create an empty disposable database
docker exec krikbuzz-postgres psql -U postgres -c "CREATE DATABASE krikbuzz_restore_verify;"

# 2. Restore the dump into the disposable database
cat krikbuzz-20261223.dump | docker exec -i krikbuzz-postgres pg_restore -U postgres -d krikbuzz_restore_verify --no-owner --no-privileges --exit-on-error

# 3. Verify critical table row counts match expectations
docker exec krikbuzz-postgres psql -U postgres -d krikbuzz_restore_verify -c "SELECT (SELECT COUNT(*) FROM matches) AS matches, (SELECT COUNT(*) FROM users) AS users, (SELECT COUNT(*) FROM balls) AS balls, (SELECT COUNT(*) FROM predictions) AS predictions, (SELECT COUNT(*) FROM chat_messages) AS chat_messages;"

# 4. Drop only the disposable verification database when finished
docker exec krikbuzz-postgres psql -U postgres -c "DROP DATABASE krikbuzz_restore_verify;"
```

## Disaster Recovery Notes

- Because `balls` has `GENERATED ALWAYS AS (...) STORED` columns and `matches` carries identity columns and triggers, using matching **PostgreSQL 17** `pg_dump` / `pg_restore` guarantees exact schema, trigger, and sequence restoration.
- Never mount or copy raw Docker volume files while Postgres is running; always stop writes cleanly or use `pg_dump` / WAL archiving.
