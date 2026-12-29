# Osiris overlay

The atlas UI is a page added to the [Osiris](https://github.com/simplifaisoul/osiris) Next.js
app, plus a proxy route to the engine. Osiris itself is upstream: `.devcontainer/install-deps.sh`
clones it into `vendor/osiris` at `OSIRIS_REF`, and `.devcontainer/apply-overlay.sh` resets that
checkout, copies these files over it and applies `.devcontainer/osiris-overlay.patch`.

## Files copied into Osiris

| File here | Goes to |
|---|---|
| `atlas-page.tsx` | `src/app/atlas/page.tsx` — the atlas at `/atlas`: the map, layers, filters, dossiers and the scalers panel |
| `atlas-layout.tsx` | `src/app/atlas/layout.tsx` — the page title and description for `/atlas` |
| `No2.tsx` | `src/components/No2.tsx` — the NO₂ change layer, panel and campus section; `site/src/No2.tsx` is a copy |
| `routes/engine-proxy-route.ts` | `src/app/api/engine/[...path]/route.ts` — same-origin proxy to the engine |

`apply-overlay.sh` reads each route's destination from this table; a route without a row goes
to `src/app/api/<name>/route.ts`. A file `<name>-page.tsx`
becomes the page `/<name>`.

The atlas page imports only React and `maplibre-gl` (already an Osiris dependency). It talks to
the engine only through `/api/engine/*`, which forwards to `ENGINE_URL` (default
`http://localhost:8088`), and loads basemap tiles through Osiris's own `/api/proxy-tiles`.

The proxy refuses unknown Host headers (localhost names, plus any in `UI_ALLOWED_HOSTS`),
cross-origin requests and cross-site fetches, because the engine has no auth and trusts it.

## Edits to Osiris's own files (`osiris-overlay.patch`)

- `src/app/api/proxy-tiles/route.ts`: no custom User-Agent (Carto rejects Osiris's).
- `src/middleware.ts`: upstream posted every page view, with the visitor's IP, to its author's
  analytics host; that is removed. The middleware now only redirects `/` to `/atlas`.
