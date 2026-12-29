import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

// Served from a subpath on GitHub Pages; set ATLAS_BASE=/ to serve from a domain root.
const slash = (s: string) => (s.endsWith('/') ? s : s + '/');
const base = slash(process.env.ATLAS_BASE || '/compute-frontier/');
// The public URL of the base, for canonical and og: links (scripts/prerender.mjs reads it too).
const siteUrl = slash(process.env.ATLAS_SITE_URL || 'https://bgeier.github.io/compute-frontier/');

// Analytics are off unless ATLAS_GOATCOUNTER names a GoatCounter site code (issue #47): cookieless,
// no consent banner needed. The deploy passes the repository variable of the same name.
const goatcounter = (process.env.ATLAS_GOATCOUNTER || '').trim();
if (goatcounter && !/^[a-z0-9][a-z0-9-]*$/i.test(goatcounter)) throw new Error(`ATLAS_GOATCOUNTER is not a GoatCounter site code: ${goatcounter}`);
const goatcounterTag = goatcounter
  ? `    <script data-goatcounter="https://${goatcounter}.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>\n` : '';

// The Subscribe button is off unless ATLAS_BUTTONDOWN names a Buttondown newsletter (README, "Monday email").
const buttondown = (process.env.ATLAS_BUTTONDOWN || '').trim();
if (buttondown && !/^[a-z0-9][a-z0-9_-]*$/i.test(buttondown)) throw new Error(`ATLAS_BUTTONDOWN is not a Buttondown username: ${buttondown}`);

/** Fills __ATLAS_SITE_URL__ and __ATLAS_BASE__ in index.html, and adds GoatCounter when it's on. */
const atlasHtml = (): Plugin => ({
  name: 'atlas-html',
  transformIndexHtml: (html) => {
    const out = html.replaceAll('__ATLAS_SITE_URL__', siteUrl).replaceAll('__ATLAS_BASE__', base);
    return goatcounterTag ? out.replace(/[ \t]*<\/head>/, `${goatcounterTag}  </head>`) : out;
  },
});

export default defineConfig({
  base,
  define: { __BUTTONDOWN__: JSON.stringify(buttondown) },
  plugins: [react(), atlasHtml()],
  // MapLibre alone is ~1 MB minified; it loads after the panel, in its own chunk.
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 1200 },
});
