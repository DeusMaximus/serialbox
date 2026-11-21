# deploy/

Reference configuration for running an instance behind TLS. These are the files the
deployment gate (`.agents/deployment-gate/`) runs against before a release; the
deployment guide that tells an operator to copy them arrives with the docs site.

- `caddy/Caddyfile` — the site block: Caddy in front of the bundled stack on
  `127.0.0.1:8080`, certificate via the DNS-01 challenge on Cloudflare.
- `caddy/caddy.service.d/cloudflare.conf` — the systemd drop-in that supplies the
  DNS token from a root-only file.

Nothing here is read by the application or the Compose stack. Copied from the source
project (`PROVENANCE.md`).
