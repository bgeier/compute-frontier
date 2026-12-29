// Runs after `vite build` (npm run build): a static page per site with a dossier (issue #43).
//
//   dist/site/<source>/<slug>/index.html   dist/index.html with the campus's title, description,
//                                          canonical and og/twitter tags, and its main facts as
//                                          HTML inside #root (the app replaces them when it starts)
//   dist/sitemap.xml, dist/robots.txt
//   dist/pulse/index.html                 a copy of the newest dated issue in site/public/pulse/<date>/
//   dist/404.html                          the app, so a deep link without a page still opens
//   dist/og/default.png, dist/og/<source>/<slug>.png   link preview images (scripts/cards.mjs, #44)
//
// <source> is the id's prefix ('epoch:x' -> site/epoch/x/, 'planned:y' -> site/planned/y/), the
// rule campusPath in src/Atlas.tsx follows. Reads the data vite copied into dist/data/.
// Env: ATLAS_BASE (as vite.config.ts), ATLAS_SITE_URL (the public URL of the base).
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderCards } from './cards.mjs';

const DIST = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
const slash = (s) => (s.endsWith('/') ? s : s + '/');
export const BASE = slash(process.env.ATLAS_BASE || '/compute-frontier/');
export const SITE_URL = slash(process.env.ATLAS_SITE_URL || 'https://bgeier.github.io/compute-frontier/');
if (!BASE.startsWith('/')) throw new Error(`ATLAS_BASE must be absolute for the nested campus pages, got ${BASE}`);

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const readJSON = (p) => { try { return JSON.parse(readFileSync(p, 'utf8')); } catch { return null; } };
export const num = (v, d = 0) => (v == null ? '—' : Number(v).toLocaleString('en-US', { maximumFractionDigits: d }));
export const compact = (v) => (v == null ? '—' : v >= 1e6 ? `${(v / 1e6).toFixed(2)}M` : v >= 1e3 ? `${Math.round(v / 1e3)}k` : num(v));
const names = (xs) => (xs?.length ? xs.map((x) => x.name + (x.confidence && x.confidence !== 'confident' ? ` (${x.confidence})` : '')).join(', ') : '');
const plain = (t) => String(t ?? '').replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '$1');   // Epoch's markdown links, as text
const clip = (t, n) => (t.length > n ? t.slice(0, n - 1).replace(/\s+\S*$/, '') + '…' : t);
const isUrl = (u) => /^https?:\/\//.test(u || '');

/** 'epoch:a/b' -> { dir: 'epoch', slug: 'a_b' } (same as engine/export.py site_path). */
export function parts(id) {
  const i = id.indexOf(':');
  return { dir: id.slice(0, i), slug: id.slice(i + 1).replaceAll('/', '_') };
}
export const pagePath = (id) => { const { dir, slug } = parts(id); return `site/${encodeURIComponent(dir)}/${encodeURIComponent(slug)}/`; };

/** "Anthropic-Amazon New Carlisle: 1,037 MW, operational · Compute Frontier" (pageTitle in Atlas.tsx). */
export const title = (s) => `${s.name}: ${s.power_mw > 0 ? `${num(s.source === 'underwater' ? s.power_mw : Math.round(s.power_mw), s.source === 'underwater' ? 2 : 0)} MW${s.source === 'pipeline' ? ' announced' : ''}, ` : ''}`
  + `${s.status || 'status unknown'} · Compute Frontier`;
const inCountry = (c) => (c ? ` in ${/^(United |Netherlands|Philippines|Czech|Dominican|Bahamas)/.test(c) ? 'the ' : ''}${c}` : '');

function description(s) {
  if (s.source === 'underwater') {
    return clip(`${s.name}: ${s.status === 'retrieved' ? 'a retrieved underwater research pilot' : 'an underwater data center'}`
      + `${inCountry(s.country)}. ${plain(s.note || '')}`, 220);
  }
  if (s.source === 'pipeline') {
    return clip(`${s.name}: a planned AI data center (${s.stage || s.status}) by ${s.operator || s.developer || 'an unnamed developer'}`
      + `${inCountry(s.country)}${s.power_mw ? `, ${num(s.power_mw)} MW announced` : ''}.`
      + ` Researched by Compute Frontier from public sources${s.as_of ? ` as of ${s.as_of}` : ''}. ${plain(s.note || '')}`, 220);
  }
  const own = names(s.owners) || s.operator;
  const facts = [s.power_mw > 0 ? `${num(s.power_mw)} MW` : null, s.h100e > 0 ? `${compact(s.h100e)} H100 equivalents` : null,
                 s.capex_usd_bn ? `$${num(s.capex_usd_bn, 1)}B capital cost` : null].filter(Boolean);
  return clip(`${s.name}: an AI data center campus${inCountry(s.country)}${own ? `, owned by ${own}` : ''}`
    + `${s.users?.length ? `, used by ${names(s.users)}` : ''}. ${s.status ? s.status[0].toUpperCase() + s.status.slice(1) : 'Status unknown'}`
    + `${facts.length ? `; ${facts.join(', ')} (Epoch AI estimates)` : ''}. Timeline, sources, water, air permits and power nearby.`, 220);
}

/** The dossier's main facts as plain HTML, for crawlers and for anyone without JavaScript. */
function factsHtml(s, desc) {
  const row = (k, v) => (v == null || v === '' ? '' : `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`);
  const today = new Date().toISOString().slice(0, 10);
  const rows = s.source === 'underwater'
    ? [row('Status', s.status), row('Operator', s.operator), row('Country', s.country), row('Site', s.address),
       row('Location', s.location_note), row('Reported capacity', s.power_mw != null ? `${num(s.power_mw, 2)} MW` : ''),
       row('Planned capacity', s.planned_power_mw != null ? `${num(s.planned_power_mw, 2)} MW` : '')]
    : s.source === 'pipeline'
    ? [row('Developer', s.operator || s.developer), row('Users', names(s.users)), row('Country', s.country),
       row('Stage', `${s.stage || s.status || '—'}${s.stage_date ? ` (${s.stage_date})` : ''}`),
       row('Power announced', s.power_mw ? `${num(s.power_mw)} MW` : ''), row('Location', s.location_note), row('Researched', s.as_of)]
    : [row('Status', s.status), row('Owner', names(s.owners) || s.operator), row('Users', names(s.users)), row('Country', s.country),
       row('Address', s.address), row('Power', s.power_mw > 0 ? `${num(s.power_mw)} MW (Epoch estimate)` : ''),
       row('H100 equivalents', s.h100e > 0 ? `${num(s.h100e)} (Epoch estimate)` : ''),
       row('Capital cost', s.capex_usd_bn ? `$${num(s.capex_usd_bn, 1)}B, 2025 USD (Epoch estimate)` : ''),
       row('Chips', (s.chips || []).join(', ')), row('Project', (s.project || '').replace(/\s*#\w+/g, '')), row('Investors', names(s.investors)),
       row('Builders', names(s.builders)), row('Energy', names(s.energy))];
  const tl = (s.timeline || []).filter((t) => t.date && t.date <= today).slice(-6).reverse();
  const researchLinks = (entry) => (entry.links || []).filter((link) => /^https?:\/\//.test(link.url))
    .map((link) => ` <a href="${esc(link.url)}">${esc(link.title)}</a>`).join('');
  const sources = (s.sources || []).filter((x) => isUrl(x.url));
  return `<article class="prerendered" style="max-width:720px;margin:0 auto;padding:24px 16px;color:#e6e9ef">
<p><a href="${esc(BASE)}">Compute Frontier</a>: every known AI data center on one map</p>
<h1>${esc(s.name)}</h1>
<p>${esc(desc)}</p>
<dl>${rows.join('')}</dl>
${s.note && s.source !== 'epoch' ? `<p>${esc(plain(s.note))}</p>` : ''}
${s.status_override ? `<p>Compute Frontier research (${esc(s.status_override.date)}): ${esc(s.status_override.status)}. Epoch status: ${esc(s.upstream_status)}.${researchLinks(s.status_override)}</p>` : ''}
${tl.length ? `<h2>Latest timeline entries</h2><ul>${tl.map((t) => `<li>${esc(t.date)}: ${esc(clip(plain(t.status || t.notes || ''), 240))}${t.power_mw ? ` (${num(t.power_mw)} MW)` : ''}${t.origin === 'compute-frontier' ? ` (Compute Frontier research)${researchLinks(t)}` : ' (Epoch AI)'}</li>`).join('')}</ul>` : ''}
${sources.length ? `<h2>Sources</h2><ul>${sources.map((x) => `<li><a href="${esc(x.url)}" rel="nofollow noopener noreferrer">${esc(x.title || x.url)}</a></li>`).join('')}</ul>` : ''}
<p>${s.source !== 'epoch' ? 'Researched by Compute Frontier from the sources linked.' : 'Data: <a href="https://epoch.ai/data/ai-data-centers" rel="noopener">Epoch AI, AI data centers</a> (CC BY 4.0).'}
<a href="${esc(BASE + pagePath(s.id))}">Open it on the map</a>.</p>
</article>`;
}

/** The <head> tags a page gets; any copies in the template are removed first. */
export function headTags({ title: t, desc, url, image, imageAlt }) {
  return [
    `<title>${esc(t)}</title>`,
    `<meta name="description" content="${esc(desc)}" />`,
    `<link rel="canonical" href="${esc(url)}" />`,
    `<meta property="og:type" content="website" />`,
    `<meta property="og:site_name" content="Compute Frontier" />`,
    `<meta property="og:title" content="${esc(t)}" />`,
    `<meta property="og:description" content="${esc(desc)}" />`,
    `<meta property="og:url" content="${esc(url)}" />`,
    ...(image ? [`<meta property="og:image" content="${esc(image)}" />`, `<meta property="og:image:width" content="1200" />`,
      `<meta property="og:image:height" content="630" />`, `<meta property="og:image:alt" content="${esc(imageAlt || t)}" />`] : []),
    `<meta name="twitter:card" content="${image ? 'summary_large_image' : 'summary'}" />`,
    `<meta name="twitter:title" content="${esc(t)}" />`,
    `<meta name="twitter:description" content="${esc(desc)}" />`,
    ...(image ? [`<meta name="twitter:image" content="${esc(image)}" />`] : []),
  ].map((x) => `    ${x}\n`).join('');
}

export function withHead(html, tags) {
  const out = html
    .replace(/[ \t]*<title>[\s\S]*?<\/title>[ \t]*\n?/, '')
    .replace(/[ \t]*<meta\s+(?:name="description"|property="og:[^"]+"|name="twitter:[^"]+")[^>]*>[ \t]*\n?/g, '')
    .replace(/[ \t]*<link\s+rel="canonical"[^>]*>[ \t]*\n?/g, '');
  if (!out.includes('</head>')) throw new Error('no </head> in dist/index.html');
  return out.replace(/[ \t]*<\/head>/, `${tags}  </head>`);
}

export function withRoot(html, inner) {
  if (!html.includes('<div id="root"></div>')) throw new Error('no empty <div id="root"></div> in dist/index.html');
  return html.replace('<div id="root"></div>', `<div id="root">${inner}</div>`);
}

/** Every published site with a dossier. */
export function publishedSites() {
  const features = ['campuses.json', 'underwater.json']
    .flatMap((name) => readJSON(join(DIST, 'data', name))?.features || []);
  return features.filter((f) => ['epoch', 'pipeline', 'underwater'].includes(f.properties?.source) && /^[a-z]+:./.test(f.properties.id || ''))
    .map((f) => {
      const { dir, slug } = parts(f.properties.id);
      const d = readJSON(join(DIST, 'data', 'sites', dir, `${slug}.json`)) || {};
      const [lon, lat] = f.geometry?.coordinates || [];
      return { lat, lon, ...f.properties, ...d, id: f.properties.id, source: f.properties.source };
    });
}

/** Fills the site's address into each pulse issue, and serves the newest at pulse/. Returns the dates. */
function pulseIssues() {
  const dir = join(DIST, 'pulse');
  const dates = existsSync(dir) ? readdirSync(dir).filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d)).sort() : [];
  for (const d of dates) {
    const file = join(dir, d, 'index.html');
    const html = readFileSync(file, 'utf8').replaceAll('__ATLAS_SITE_URL__', SITE_URL).replaceAll('__ATLAS_BASE__', BASE);
    if (html.includes('__ATLAS_')) throw new Error(`pulse/${d}: unfilled placeholder`);
    writeFileSync(file, html);
    if (d === dates.at(-1)) writeFileSync(join(dir, 'index.html'), html);
  }
  return dates;
}

async function main() {
  const t0 = Date.now();
  const template = readFileSync(join(DIST, 'index.html'), 'utf8');
  writeFileSync(join(DIST, '404.html'), template);
  const sites = publishedSites();
  if (!sites.length) console.warn('prerender: no dist/data/campuses.json; writing no campus pages');
  const status = readJSON(join(DIST, 'data', 'status.json'));
  const lastmod = (status?.exported_at || new Date().toISOString()).slice(0, 10);
  const images = renderCards(DIST, sites, (s) => { const { dir, slug } = parts(s.id); return `og/${dir}/${slug}.png`; }, SITE_URL);
  const imageUrl = (rel) => SITE_URL + rel.split('/').map(encodeURIComponent).join('/');

  for (const s of sites) {
    const desc = description(s);
    const url = SITE_URL + pagePath(s.id);
    const { dir, slug } = parts(s.id);
    const html = withRoot(withHead(template, headTags({ title: title(s), desc, url, image: imageUrl(images[s.id] ?? images.default),
      imageAlt: `${s.name}: power, status, owner and location` })), factsHtml(s, desc));
    mkdirSync(join(DIST, 'site', dir, slug), { recursive: true });
    writeFileSync(join(DIST, 'site', dir, slug, 'index.html'), html);
  }

  const pulse = pulseIssues();
  // The home page links every campus page, so crawlers find them without the sitemap too.
  if (sites.length) {
    const list = [...sites].sort((a, b) => a.name.localeCompare(b.name))
      .map((s) => `<li><a href="${esc(BASE + pagePath(s.id))}">${esc(s.name)}</a>${s.status ? `: ${esc(s.status)}` : ''}</li>`).join('');
    writeFileSync(join(DIST, 'index.html'), withRoot(template, `<article class="prerendered" style="max-width:720px;margin:0 auto;padding:24px 16px;color:#e6e9ef">
<h1>Compute Frontier</h1><p>Every known AI data center on one map, with a dossier per campus and how fast the scalers build.</p>
${pulse.length ? `<p><a href="${esc(BASE)}pulse/">Pulse report, ${esc(pulse.at(-1))}: what moved the build-out</a></p>\n` : ''}<h2>Data centers</h2><ul>${list}</ul></article>`));
  }

  const urls = [SITE_URL, ...pulse.map((d) => `${SITE_URL}pulse/${d}/`), ...sites.map((s) => SITE_URL + pagePath(s.id))];
  writeFileSync(join(DIST, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n`
    + urls.map((u) => `  <url><loc>${esc(u)}</loc><lastmod>${lastmod}</lastmod></url>\n`).join('') + '</urlset>\n');
  writeFileSync(join(DIST, 'robots.txt'), `User-agent: *\nAllow: /\n\nSitemap: ${SITE_URL}sitemap.xml\n`);
  console.log(`prerender: ${sites.length} campus pages, ${pulse.length} pulse issues, ${Object.keys(images).length} preview images, sitemap with ${urls.length} URLs (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await main();
