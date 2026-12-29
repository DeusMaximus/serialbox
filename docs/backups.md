# Backing up and restoring

Everything Serialbox stores is in the Postgres database inside the stack. The alpha
keeps nothing anywhere else, and it does not back itself up: scheduled backups arrive
in a later release. Until then the backup is yours to take and to schedule, with the
commands below. Each was run against a packaged stack before this page was written,
and a restore is run again before every release.

Run every command from the folder that holds `docker-compose.yml` and `.env`.

## What a backup is

Two files, kept together:

- **a dump of the database**, which holds everything you have entered, the sign-in, the
  browser sessions and the access tokens;
- **your `.env`**, which holds the settings the instance runs with. In OIDC mode it
  also holds `MCP_OAUTH_SIGNING_KEY`, and without that key every linked MCP client has
  to be linked again.

The `.env` contains the database password. Keep both files as private as the
instance itself.

A dump that sits on the same disk as the database is lost with that disk. Copy each
backup to another machine.

## Taking a dump

```bash
docker compose exec -T db sh -c \
  'exec pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' \
  > serialbox-$(date +%F).dump
cp .env serialbox-$(date +%F).env
```

The quoted variables are read inside the database container, so the command follows
the `POSTGRES_USER` and `POSTGRES_DB` in your `.env`. The instance can stay running:
the dump is one consistent snapshot, taken when the command starts.

## Scheduling it

Save this as `serialbox-backup.sh` and change its two paths:

```sh
#!/bin/sh
# One dated dump of the Serialbox database, with the .env beside it.
set -eu
umask 077
cd /srv/serialbox              # the folder holding docker-compose.yml and .env
out=/srv/backups/serialbox     # where the backups are kept

day=$(date +%F)
docker compose exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' \
  > "$out/serialbox-$day.dump.part"
mv "$out/serialbox-$day.dump.part" "$out/serialbox-$day.dump"
cp .env "$out/serialbox-$day.env"
```

Make it executable (`chmod +x serialbox-backup.sh`) and run it once by hand. Then
have cron run it every night, from the crontab of a user who can run Docker
(`crontab -e`):

```
15 3 * * * /srv/serialbox/serialbox-backup.sh
```

A dump that fails leaves a `.dump.part` file and no `.dump`, and the script exits
with an error. Nothing tells you when that happens unless your host sends cron's
mail, so look in the folder now and then: a missing date means a night without a
backup. The script never deletes an old backup. Pruning them, and copying them off
the machine, are yours to add.

## Restoring

A restore goes into an empty database. It replaces everything the instance holds
with what the dump held, so anything entered after the dump was taken is gone.

1. Put the `.env` from the backup in the folder, unless the one there is the same.
2. Remove the stack and its database volume:

   ```bash
   docker compose down -v
   ```

   `-v` deletes the database. It is the only command here that destroys anything.
   Without `-v`, `down` stops the stack and keeps the data.
3. Start the database alone and wait for it:

   ```bash
   docker compose up -d db --wait
   ```

4. Load the dump:

   ```bash
   docker compose exec -T db sh -c \
     'exec pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' \
     < serialbox-2026-12-30.dump
   ```

5. Start everything:

   ```bash
   docker compose up -d --wait
   ```

   `docker compose ps -a` then shows `db`, `api` and `web` running and `migrate` as
   `Exited (0)`. A dump taken on an older release is brought up to the running
   release's schema by `migrate` at this step.

## What comes back

Measured on the alpha, by restoring a dump of an instance that held a system, a part
installed in it, a receipt and its history, after more had been entered:

| Restored with | Records and history | Browser sessions | Access tokens |
| --- | --- | --- | --- |
| the `.env` from the backup | as the dump held them, row for row | still signed in | still work |
| a new `.env` with another database password | as the dump held them, row for row | still signed in | still work |

A new database password works because the password is set when the volume is
created, which the restore does. Sessions and tokens come back because the database
stores them as digests.

An MCP client linked through OIDC is the one thing that depends on the `.env`: it
stays linked only when `MCP_OAUTH_SIGNING_KEY` is the one it was linked under.
