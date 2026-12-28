# Compute Frontier dev container

Runs Compute Frontier (the engine + Osiris with the atlas page) in Docker so nothing but Docker
Desktop touches the Mac.

## Open it

In VS Code: **Reopen in Container**. Or from a terminal:

```bash
.devcontainer/compose up -d
```

Then open **http://localhost:3020/atlas** (http://localhost:3020 redirects there). The engine
API and its docs are at http://localhost:8098/docs.

Osiris runs as a production build: `run-app.sh` builds it on start (skipped when no source
changed) and serves it with `next start`, so pages load in well under a second. After editing
files in `integrations/osiris/`, run `.devcontainer/compose up -d app` (copies the overlay) and
`.devcontainer/compose restart app` (rebuilds). For instant reloads while editing, set
`OSIRIS_MODE=dev` in `.env` (slower first loads; use `localhost`, not `127.0.0.1`). If the
build fails, the app falls back to the dev server and says so in the logs.

## What runs where

| Where | What |
|---|---|
| `app` container | Engine (`:8088`, published as `:8098`) + Osiris UI with `/atlas` (`:3000`, published as `:3020`) |
| `deps` container (one-shot) | `uv sync`, clones Osiris into `vendor/osiris`, applies the overlay, `npm ci` |

Ports are bound to `127.0.0.1`, so the app isn't reachable from your network.

## The Osiris overlay

The atlas UI is an overlay for [Osiris](https://github.com/simplifaisoul/osiris): one page
(`integrations/osiris/atlas-page.tsx`, served at `/atlas`) and the `/api/engine` proxy.
`apply-overlay.sh` resets `vendor/osiris` to `OSIRIS_REF` (reverting edits and removing
untracked files under `src/`), copies the overlay in, then applies `osiris-overlay.patch`:

- a tile-proxy fix (Carto rejects Osiris's old custom User-Agent)
- Osiris's analytics middleware removed (it posted page views and visitor IPs to its author's
  server); the middleware now only redirects `/` to `/atlas`

Osiris is pinned to `OSIRIS_REF` (in `.env`). Because the checkout is reset on every open, edits
made only in `vendor/osiris` are lost. To change the patch, edit files in `vendor/osiris`, then:

```bash
git -C vendor/osiris diff -- src/app/api/proxy-tiles/route.ts src/middleware.ts > .devcontainer/osiris-overlay.patch
```

Add any other Osiris file you edit to that list.

## Security

The engine API has no authentication, so it is fenced in instead:

- Ports are published on the Mac's loopback only, and Next.js telemetry is off.
- The engine only answers to known Host names (`ENGINE_ALLOWED_HOSTS`) and refuses
  cross-origin browser requests (`ENGINE_CORS_ORIGINS`, empty by default). The UI's
  `/api/engine` proxy applies the same checks. Together these stop a web page in your
  browser from driving the engine, directly or via DNS rebinding.
- `~/.ssh` is not mounted. Agents in the dev container read text from public sources (site
  names, filings, web pages), so they must not be able to read keys. VS Code forwards your SSH
  agent for git; from a terminal, push from the Mac.

## Settings

`.devcontainer/.env` (created from `.env.example` on first open) sets the ports, `OSIRIS_REF`,
`OSIRIS_MODE` and the atlas's optional tokens (`EARTHDATA_TOKEN`, `ATLAS_CONTACT`). After
changing it:

```bash
.devcontainer/compose up -d app
```

Logs: `.devcontainer/compose logs -f app`.
