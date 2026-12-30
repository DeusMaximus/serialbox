# Backing up and restoring

Everything Serialbox stores is in the Postgres database inside the stack. The alpha
keeps nothing anywhere else, and it does not back itself up: scheduled backups arrive
in a later release. Until then the backup is yours to take and to schedule, with the
script and commands below. Each was run against a packaged stack before this page was written,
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

## Taking a backup

Save this as `serialbox-backup.sh` and change its two paths:

```sh
#!/bin/sh
# One backup of Serialbox: a folder holding the database dump and the .env.
set -eu
umask 077
cd /srv/serialbox              # the folder holding docker-compose.yml and .env
out=/srv/backups/serialbox     # where the backups are kept

mkdir -p "$out"
part=$(mktemp -d "$out/part.XXXXXX")
docker compose exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' \
  > "$part/serialbox.dump"
docker compose exec -T db pg_restore -f /dev/null < "$part/serialbox.dump"
cp .env "$part/env"
mv "$part" "$out/serialbox-$(date +%F-%H%M%S)-${part##*.}"
```

Make it executable (`chmod +x serialbox-backup.sh`) and run it. Each run adds one
folder, named for the date, the time and six characters that keep two runs in one
second apart, holding `serialbox.dump` and `env`. The folder
gets its name only after the dump has been written, read back and joined by the
`.env`, so a folder called `serialbox-…` is a whole backup. A run that fails exits
with an error and leaves a `part.…` folder, which is not a backup and can be deleted.

The quoted variables are read inside the database container, so the dump follows
the `POSTGRES_USER` and `POSTGRES_DB` in your `.env`. The instance can stay running:
the dump is one consistent snapshot, taken when the command starts.

## Scheduling it

Have cron run the script every night, from the crontab of a user who can run Docker
(`crontab -e`):

```
15 3 * * * /srv/serialbox/serialbox-backup.sh
```

Nothing tells you when a night fails unless your host sends cron's mail, so look in
the folder now and then: a missing date means a night without a backup. The script
never deletes an old backup. Pruning them, and copying them off the machine, are
yours to add.

## Restoring

A restore goes into an empty database. It replaces everything the instance holds
with what the dump held, so anything entered after the dump was taken is gone.

1. **Check the backup first, while the database it replaces still exists.** If the
   instance is running, take one more backup of it as it is now. Then check that the
   backup you mean to restore has its `env`, and that its dump can be read from
   end to end:

   ```bash
   test -s /srv/backups/serialbox/serialbox-2026-12-30-031500-k3Xq9a/env \
     && docker compose --env-file /srv/backups/serialbox/serialbox-2026-12-30-031500-k3Xq9a/env \
       run --rm --no-deps -T db pg_restore -f /dev/null \
       < /srv/backups/serialbox/serialbox-2026-12-30-031500-k3Xq9a/serialbox.dump \
     && echo readable
   ```

   It reads the whole dump, unpacks every table's rows and writes nothing. Go on only
   if it says `readable`. That shows the dump is whole, not that it will load: the
   backup you have just taken is what you go back to if it does not (step 5). The
   check starts a container of its own and takes its settings from the backup's
   `env`, so it needs neither the stack running nor a `.env` in the folder. It does
   need `docker-compose.yml` there, and the database image, which Docker downloads
   if the machine does not have it.
2. Put the backup's `env` in the folder as `.env`, unless the one there is the same.
3. Remove the stack and its database volume:

   ```bash
   docker compose down -v
   ```

   `-v` deletes the database. It is the only command here that destroys anything.
   Without `-v`, `down` stops the stack and keeps the data.
4. Start the database alone and wait for it:

   ```bash
   docker compose up -d db --wait
   ```

5. Load the dump:

   ```bash
   docker compose exec -T db sh -c \
     'exec pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --single-transaction' \
     < /srv/backups/serialbox/serialbox-2026-12-30-031500-k3Xq9a/serialbox.dump \
     && echo restored
   ```

   It loads everything or nothing. If it does not say `restored`, the database is
   still empty: do not start the stack. Read the error. To get back what the
   instance held before you began, start again from step 2 with the backup you took
   in step 1.
6. Start everything:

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
