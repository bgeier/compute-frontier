'use client';

/**
 * Compute Frontier — /atlas
 * Every known data center on one map (Epoch AI campuses, OpenStreetMap, PeeringDB), and a dossier
 * per site with yearly Sentinel-2 cloudless imagery to watch construction. Data comes from the
 * engine (engine/datacenters.py) through the /api/engine proxy. See docs/SPEC-poc.md.
 *
 * Site names, tags and links come from public sources: render them as text, never as HTML.
 */
import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import 'maplibre-gl/dist/maplibre-gl.css';
import { addNo2Layer, no2Features, No2Line, No2Panel, No2Section, showNo2Area } from '@/components/No2';

const E = (p: string) => `/api/engine${p}`;
const YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];
const S2 = (y: number) => `https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-${y}_3857/default/g/{z}/{y}/{x}.jpg`;
const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
const DARK_STYLE = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json';

const SOURCES = [
  { key: 'epoch', label: 'AI campuses (Epoch AI)', color: '#f5b83d' },
  { key: 'osm', label: 'OpenStreetMap', color: '#4fb3ff' },
  { key: 'peeringdb', label: 'Colocation (PeeringDB)', color: '#9b8cff' },
  { key: 'pipeline', label: 'Pipeline not in Epoch (researched)', color: '#ff7a59' },
  { key: 'underwater', label: 'Underwater data centers', color: '#5eead4' },
] as const;
const STATUS_COLOR: Record<string, string> = {
  operational: '#3ddc84', 'under construction': '#f5b83d', planned: '#ff7a59', stalled: '#f87171', cancelled: '#9aa4b2', retrieved: '#9aa4b2', unknown: '#9aa4b2',
};

type Feature = { geometry: { coordinates: [number, number] }; properties: any };

// ── imagery: a tile mosaic centered on a point ────────────────────────────────
function tileXY(lat: number, lon: number, z: number) {
  const n = 2 ** z;
  const x = ((lon + 180) / 360) * n * 256;
  const r = (lat * Math.PI) / 180;
  const y = ((1 - Math.asinh(Math.tan(r)) / Math.PI) / 2) * n * 256;
  return { x, y };
}

function Mosaic({ lat, lon, url, z, size, span }: { lat: number; lon: number; url: string; z: number; size: number; span: number }) {
  // `span` world pixels at zoom z are shown in a `size` px box.
  const { x, y } = tileXY(lat, lon, z);
  const scale = size / span;
  const tiles = [];
  const x0 = Math.floor((x - span / 2) / 256), x1 = Math.floor((x + span / 2) / 256);
  const y0 = Math.floor((y - span / 2) / 256), y1 = Math.floor((y + span / 2) / 256);
  for (let tx = x0; tx <= x1; tx++) for (let ty = y0; ty <= y1; ty++) {
    tiles.push(
      <img key={`${tx}-${ty}`} alt="" loading="lazy" draggable={false}
        src={url.replace('{z}', String(z)).replace('{x}', String(tx)).replace('{y}', String(ty))}
        style={{ position: 'absolute', width: 256 * scale, height: 256 * scale,
                 left: (tx * 256 - (x - span / 2)) * scale, top: (ty * 256 - (y - span / 2)) * scale }} />);
  }
  return (
    <div style={{ position: 'relative', width: size, height: size, overflow: 'hidden', background: '#111' }}>
      {tiles}
      <div style={{ position: 'absolute', left: size / 2 - 5, top: size / 2 - 5, width: 10, height: 10,
                    border: '2px solid #ff4d6d', borderRadius: 10 }} />
    </div>
  );
}

function PowerChart({ timeline }: { timeline: any[] }) {
  const pts = timeline.filter((t) => t.date && t.power_mw != null);
  if (pts.length < 2) return null;
  const t0 = Date.parse(pts[0].date), t1 = Date.parse(pts[pts.length - 1].date);
  const max = Math.max(...pts.map((p) => p.power_mw));
  const W = 360, H = 90;
  const today = Date.now();
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${((Date.parse(p.date) - t0) / (t1 - t0 || 1)) * W},${H - (p.power_mw / (max || 1)) * (H - 10)}`).join(' ');
  const tx = ((today - t0) / (t1 - t0 || 1)) * W;
  return (
    <svg width={W} height={H + 16} style={{ display: 'block' }}>
      <path d={d} fill="none" stroke="#f5b83d" strokeWidth={2} />
      {tx > 0 && tx < W && <line x1={tx} x2={tx} y1={0} y2={H} stroke="#9aa4b2" strokeDasharray="3 3" />}
      <text x={0} y={H + 13} fill="#9aa4b2" fontSize={10}>{pts[0].date.slice(0, 7)}</text>
      <text x={W} y={H + 13} fill="#9aa4b2" fontSize={10} textAnchor="end">{pts[pts.length - 1].date.slice(0, 7)}</text>
      <text x={2} y={10} fill="#9aa4b2" fontSize={10}>{Math.round(max)} MW</text>
    </svg>
  );
}

function No2Chart({ years }: { years: any[] }) {
  if (years.length < 2) return null;
  const W = 360, H = 90;
  const max = Math.max(...years.flatMap((y) => [y.site, y.background]));
  const min = Math.min(...years.flatMap((y) => [y.site, y.background]));
  const X = (i: number) => (i / (years.length - 1)) * (W - 8) + 4;
  const Y = (v: number) => H - ((v - min) / (max - min || 1)) * (H - 14) - 4;
  const line = (k: string) => years.map((y, i) => `${i ? 'L' : 'M'}${X(i)},${Y(y[k])}`).join(' ');
  return (
    <svg width={W} height={H + 16} style={{ display: 'block' }} role="img"
         aria-label="NO2 at the campus and in the surrounding ring, by year">
      <path d={line('background')} fill="none" stroke="#9aa4b2" strokeWidth={1.5} strokeDasharray="4 3" />
      <path d={line('site')} fill="none" stroke="#ff7a59" strokeWidth={2} />
      {years.map((y, i) => <text key={y.year} x={X(i)} y={H + 13} fill="#9aa4b2" fontSize={10}
        textAnchor={i === 0 ? 'start' : i === years.length - 1 ? 'end' : 'middle'}>{y.year}</text>)}
    </svg>
  );
}

const STRESS_COLOR = (label?: string) => !label ? '#9aa4b2' : /extremely/i.test(label) ? '#ff4d6d'
  : /^high/i.test(label) ? '#ff7a59' : /medium/i.test(label) ? '#f5b83d' : '#3ddc84';

function Surroundings({ s }: { s: any }) {
  const sur = s.surroundings || {};
  const h3 = (t: string) => <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>{t}</h3>;
  const note = (t: any) => <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>{t}</p>;
  const row = (k: string, v: any) => (<div style={{ display: 'flex', gap: 8, fontSize: 12, padding: '2px 0' }}>
    <span style={{ color: '#9aa4b2', minWidth: 110 }}>{k}</span><span>{v}</span></div>);
  const past = (s.timeline || []).filter((t: any) => t.date && t.date <= new Date().toISOString().slice(0, 10) && t.water_mgd != null);
  const water = past.length ? past[past.length - 1].water_mgd : null;
  const w = sur.water, air = sur.air, no2 = sur.no2 || {};
  const yrs = no2.years || [];
  return (<>
    {h3('Water')}
    {row('Campus water use', water == null ? '—' : `${fmt(water, 2)} million gal/day (Epoch estimate)`)}
    {w ? (<>
      {row('Basin stress (1979–2019)', <span style={{ color: STRESS_COLOR(w.stress) }}>{w.stress || 'no data'}</span>)}
      {row('Depletion', w.depletion || '—')}
      {row('Drought risk', w.drought_risk || '—')}
      {note('The basin the campus sits in, not the campus’s effect on it: the share of the basin’s renewable supply that farms, cities and industry withdrew each year, 1979–2019, mostly before this campus was built. WRI Aqueduct 4.0 (CC-BY 4.0).')}
    </>) : row('Basin stress (1979–2019)', 'not looked up yet')}

    {s.country === 'United States' && (<>
      {h3(`Air permits within ${air?.radius_mi ?? 3} miles`)}
      {!air && <p style={{ fontSize: 12, color: '#9aa4b2' }}>Not looked up yet.</p>}
      {air && air.facilities?.length === 0 && <p style={{ fontSize: 12, color: '#9aa4b2' }}>No air-permitted facilities on record nearby.</p>}
      {air?.facilities?.length > 0 && (
        <div style={{ fontSize: 11 }}>
          {air.facilities.map((f: any, i: number) => (
            <div key={i} style={{ padding: '4px 0', borderBottom: '1px solid #1c2029' }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'baseline' }}>
                {f.flag && <span style={{ fontSize: 10, padding: '0 5px', borderRadius: 3, color: '#000',
                  background: f.flag === 'data center' ? '#f5b83d' : '#ff7a59' }}>{f.flag}</span>}
                {/^\d+$/.test(f.registry_id || '')
                  ? <a href={`https://echo.epa.gov/detailed-facility-report?fid=${f.registry_id}`} target="_blank"
                       rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>{f.name}</a>
                  : <span>{f.name}</span>}
                <span style={{ color: '#9aa4b2', marginLeft: 'auto', whiteSpace: 'nowrap' }}>{f.km} km</span>
              </div>
              <div style={{ color: '#9aa4b2' }}>{[f.class, f.status, f.compliance].filter(Boolean).join(' · ')}</div>
            </div>))}
          {air.total > air.facilities.length && note(`${air.total - air.facilities.length} more not shown.`)}
        </div>)}
      {note('EPA ECHO. On-site turbines and backup generators are usually permitted under the campus’s or a power company’s name; “Synthetic minor” means the operator accepted limits to stay under major-source thresholds.')}
    </>)}

    {h3('NO₂ from orbit, yearly average')}
    {no2.configured === false && <p style={{ fontSize: 12, color: '#9aa4b2' }}>
      Off: add a free NASA Earthdata token as <code>EARTHDATA_TOKEN</code> in <code>.devcontainer/.env</code> and restart the app.</p>}
    {no2.error && <p style={{ fontSize: 12, color: '#ff7a59' }}>{no2.error}</p>}
    {no2.configured && !no2.error && yrs.length === 0 && <p style={{ fontSize: 12, color: '#9aa4b2' }}>
      {s.country === 'United States' ? 'Loading, or outside the product’s coverage.' : 'Only available for the continental US.'}</p>}
    {yrs.length > 0 && (<>
      <No2Chart years={yrs} />
      <div style={{ fontSize: 10, color: '#9aa4b2', display: 'flex', gap: 12 }}>
        <span><span style={{ color: '#ff7a59' }}>━</span> within 3 km</span>
        <span><span style={{ color: '#9aa4b2' }}>╌</span> 15–30 km ring</span>
      </div>
      <table style={{ width: '100%', fontSize: 11, marginTop: 6 }}>
        <thead><tr style={{ color: '#9aa4b2', textAlign: 'left' }}><th>Year</th><th>Campus</th><th>Ring</th><th>Excess</th></tr></thead>
        <tbody>{yrs.map((y: any) => (
          <tr key={y.year}><td>{y.year}</td><td>{(y.site / 1e15).toFixed(2)}</td><td>{(y.background / 1e15).toFixed(2)}</td>
            <td style={{ color: (y.excess_pct ?? 0) > 10 ? '#ff7a59' : undefined }}>{y.excess_pct == null ? '—' : `${y.excess_pct > 0 ? '+' : ''}${y.excess_pct}%`}</td></tr>))}
        </tbody>
      </table>
      {note(`Tropospheric NO₂ column in 10¹⁵ molecules/cm², yearly mean. NASA HAQAST oversampled Sentinel-5P TROPOMI, ~1 km. A rising excess over the ring points to a local source such as on-site turbines; roads and industry nearby also count. Copernicus Sentinel data processed by ESA; Goldberg (GWU), 2024: HAQAST Sentinel-5P TROPOMI NO2 CONUS Annual L3 0.01° V2.4. NASA GES DISC, doi:10.5067/ACADNS5UBWPQ.`)}
    </>)}
  </>);
}

const fmt = (v: any, digits = 0) => (v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits }));
// Epoch writes markdown links in its notes: render them as links (http(s) only), the rest as text.
function Linked({ text }: { text: string }) {
  const parts: any[] = [];
  let last = 0;
  for (const m of text.matchAll(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g)) {
    parts.push(text.slice(last, m.index));
    parts.push(<a key={m.index} href={m[2]} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>{m[1]}</a>);
    last = (m.index || 0) + m[0].length;
  }
  parts.push(text.slice(last));
  return <>{parts}</>;
}

// Owner/user links (engine/connections.py): color by role, dash by strength of evidence. Parent
// lines (company HQ -> parent HQ, from Wikidata) are thin and grey.
const ROLE_COLOR: Record<string, string> = { owner: '#22d3ee', user: '#f472b6', parent: '#9aa4b2' };
const STRENGTHS = [
  { key: 'strong', label: 'Strong', dash: null, help: 'Epoch "confident", or confirmed by the operator, user or a filing' },
  { key: 'medium', label: 'Medium', dash: [3, 2], help: 'Epoch "likely", or reported by press or a tracker, unconfirmed' },
  { key: 'weak', label: 'Weak', dash: [0.6, 2.2], help: 'Epoch "speculative" or unrated' },
];
const EVIDENCE_COLOR: Record<string, string> = { confirmed: '#3ddc84', reported: '#f5b83d', speculative: '#ff7a59' };

// Power plants (engine/power.py, EIA-860M): color = the plant's main fuel. Gas is kept apart from
// the rest because new gas next to campuses is the story to see.
const FUELS: { key: string; label: string; color: string }[] = [
  { key: 'gas', label: 'Gas', color: '#f97316' }, { key: 'coal', label: 'Coal', color: '#a8a29e' },
  { key: 'nuclear', label: 'Nuclear', color: '#a855f7' }, { key: 'hydro', label: 'Hydro', color: '#3b82f6' },
  { key: 'wind', label: 'Wind', color: '#22d3ee' }, { key: 'solar', label: 'Solar', color: '#facc15' },
  { key: 'battery', label: 'Battery', color: '#10b981' }, { key: 'other', label: 'Other', color: '#94a3b8' },
];
const FUEL_COLOR = (f: string) => (FUELS.find((x) => x.key === f) || FUELS[FUELS.length - 1]).color;
const FUEL_LABEL = (f: string) => (FUELS.find((x) => x.key === f) || { label: f.charAt(0).toUpperCase() + f.slice(1) }).label;

// How each timeline entry is supported (engine/datacenters.py _basis).
const MARK: Record<string, string> = { inferred: '**', observed: '†', cited: '' };

const names = (xs?: any[]) => (xs && xs.length ? xs.map((x) => x.name + (x.confidence && x.confidence !== 'confident' ? ` (${x.confidence})` : '')).join(', ') : '—');

function FuelMix({ mix: raw }: { mix: Record<string, number> }) {
  // Fuels without their own color (oil, geothermal, biomass) fold into Other.
  const mix: Record<string, number> = {};
  for (const [f, mw] of Object.entries(raw)) {
    const k = FUELS.some((x) => x.key === f) ? f : 'other';
    mix[k] = (mix[k] || 0) + mw;
  }
  const total = Object.values(mix).reduce((a, b) => a + b, 0);
  if (!total) return <span style={{ color: '#6b7280' }}>none</span>;
  return (<span>{Object.entries(mix).filter(([, mw]) => mw >= 1).map(([f, mw], i) => (
    <span key={f}>{i > 0 && ' · '}<span style={{ color: FUEL_COLOR(f) }}>●</span> {FUEL_LABEL(f)} {fmt(mw)} MW</span>))}</span>);
}

// Candidate utilities for the campus's county, from EIA-861 (engine/utility.py).
function UtilityBlock({ u }: { u: any }) {
  if (!u) return null;
  const sub = { fontSize: 12, color: '#9aa4b2', marginTop: 8 } as const;
  if (!u.configured) return <div style={sub}>Utility: EIA-861 data not loaded yet.</div>;
  const c = (v: any) => (v == null ? '—' : `${fmt(v, 1)}¢`);
  const price = (x: any) => (!x ? '—' : x.price != null
    ? <>{c(x.price)}{x.delivery_price != null && <span style={{ color: '#9aa4b2' }}> · delivery only {c(x.delivery_price)}</span>}</>
    : x.delivery_price != null ? <span>delivery only {c(x.delivery_price)}</span> : '—');
  return (<>
    <div style={sub}>Utility · {u.county || 'county unknown'}{u.state ? `, ${u.state}` : ''}
      {u.candidates?.length > 1 ? ` · ${u.candidates.length} utilities serve the county` : ''}</div>
    {u.candidates?.length ? (
      <table style={{ width: '100%', fontSize: 11, marginTop: 4 }}>
        <thead><tr style={{ color: '#9aa4b2', textAlign: 'left' }}><th>Utility</th><th>Commercial</th><th>Industrial</th></tr></thead>
        <tbody>{u.candidates.map((x: any) => (<tr key={x.id}>
          <td>{x.name}<span style={{ color: '#6b7280' }}> · {x.ownership || '—'}</span></td>
          {x.short_form && x.total_price != null
            ? <td colSpan={2} style={{ color: '#9aa4b2' }}>{c(x.total_price)} all customers (short form)</td>
            : <><td>{price(x.commercial)}</td><td>{price(x.industrial)}</td></>}
        </tr>))}
        <tr style={{ color: '#9aa4b2' }}><td>{u.state} average</td><td>{c(u.state_avg?.commercial)}</td><td>{c(u.state_avg?.industrial)}</td></tr>
        </tbody>
      </table>) : <div style={{ fontSize: 12 }}>No utility listed for this county.</div>}
    {u.retail_choice && <div style={{ fontSize: 11, color: '#f5b83d', marginTop: 4 }}>{u.retail_choice}</div>}
    <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
      US Energy Information Administration, EIA-861 ({u.year}): average retail price (revenue ÷ sales) in ¢/kWh, each utility's statewide
      average, ranked by industrial sales. {u.note} A campus this size usually has its own contract. Delivery only is the wires charge paid
      by customers who buy energy from a competitive supplier. County from the FCC Census Area API.
    </p>
  </>);
}

function PowerNearby({ p, u }: { p: any; u?: any }) {
  const h3 = { fontSize: 13, fontWeight: 600, margin: '14px 0 6px' } as const;
  if (!p.configured) return (<><h3 style={h3}>Power nearby</h3><p style={{ fontSize: 12, color: '#9aa4b2' }}>EIA data not loaded yet.</p><UtilityBlock u={u} /></>);
  const row = (k: string, v: any) => (<div style={{ display: 'flex', gap: 8, fontSize: 12, padding: '2px 0' }}>
    <span style={{ color: '#9aa4b2', minWidth: 110 }}>{k}</span><span>{v}</span></div>);
  return (<>
    <h3 style={h3}>Power nearby</h3>
    {row('Within 10 km', <FuelMix mix={p.within_10km} />)}
    {row('Within 50 km', <FuelMix mix={p.within_50km} />)}
    {row('Planned, 50 km', p.planned_mw_50km ? `${fmt(p.planned_mw_50km)} MW` : 'none')}
    {p.adjacent?.length > 0 && (<>
      <div style={{ fontSize: 12, color: '#9aa4b2', marginTop: 6 }}>
        Adjacent (within 3 km){p.campus_start ? `; campus work began ${p.campus_start}` : ''}
      </div>
      <ul style={{ fontSize: 12, paddingLeft: 16, listStyle: 'disc' }}>
        {p.adjacent.map((x: any) => <li key={x.id}><span style={{ color: FUEL_COLOR(x.fuel) }}>●</span> {x.name}
          <span style={{ color: '#9aa4b2' }}> · {x.operator} · {x.km} km · {fmt(x.operating_mw)} MW operating
            {x.first_year ? ` (online ${x.first_year}${x.last_year && x.last_year !== x.first_year ? `–${x.last_year}` : ''})` : ''}
            {x.planned_mw ? `, ${fmt(x.planned_mw)} MW planned` : ''}</span>
          {x.dedicated
            ? <div style={{ fontSize: 11, color: '#f5b83d' }}>Possibly built for the campus: {x.reason}</div>
            : <div style={{ fontSize: 11, color: '#6b7280' }}>Predates the campus; likely sells into the regional grid</div>}
        </li>)}
      </ul></>)}
    {p.plants_10km?.length > 0 && (<details style={{ fontSize: 12, marginTop: 4 }}>
      <summary style={{ cursor: 'pointer', color: '#9aa4b2' }}>{p.plants_10km.length} plant{p.plants_10km.length > 1 ? 's' : ''} within 10 km</summary>
      <table style={{ width: '100%', fontSize: 11, marginTop: 4 }}>
        <thead><tr style={{ color: '#9aa4b2', textAlign: 'left' }}><th>Plant</th><th>Fuel</th><th>km</th><th>MW</th><th>Online</th><th>Planned</th></tr></thead>
        <tbody>{p.plants_10km.map((x: any) => (<tr key={x.id}><td>{x.name}</td><td>{FUEL_LABEL(x.fuel)}</td><td>{x.km}</td><td>{fmt(x.operating_mw)}</td>
          <td>{x.first_year ? (x.last_year && x.last_year !== x.first_year ? `${x.first_year}–${x.last_year}` : x.first_year) : '—'}</td><td>{x.planned_mw ? fmt(x.planned_mw) : '—'}</td></tr>))}</tbody>
      </table></details>)}
    {p.planned?.length > 0 && (<details style={{ fontSize: 12, marginTop: 4 }}>
      <summary style={{ cursor: 'pointer', color: '#9aa4b2' }}>Planned generators within 50 km</summary>
      <table style={{ width: '100%', fontSize: 11, marginTop: 4 }}>
        <thead><tr style={{ color: '#9aa4b2', textAlign: 'left' }}><th>Plant</th><th>Fuel</th><th>km</th><th>MW</th><th>Year</th></tr></thead>
        <tbody>{p.planned.map((x: any, i: number) => (<tr key={i} title={x.status}><td>{x.plant}</td><td>{FUEL_LABEL(x.fuel)}</td><td>{x.km}</td><td>{fmt(x.mw)}</td><td>{x.year}</td></tr>))}</tbody>
      </table></details>)}
    <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
      US Energy Information Administration, EIA-860M ({p.file?.replace(/_generator(\d{4})\.xlsx$/, ' $1').replace(/^./, (c: string) => c.toUpperCase())}): generators of 1 MW or more.
      Distance from the campus point. A large campus draws from the regional grid, so generation nearby is context, not its supply;
      adjacent plants mostly predate the campus. "Possibly built for the campus" is a timing and name match, not a contract. On-site turbines that aren't registered with EIA don't appear.
    </p>
    <UtilityBlock u={u} />
  </>);
}

function Dossier({ id, open, onClose }: { id: string; open: (id: string) => void; onClose: () => void }) {
  const [s, setS] = useState<any>(null);
  const [err, setErr] = useState('');
  const [big, setBig] = useState<number | 'esri' | null>(null);
  useEffect(() => {
    setS(null); setErr('');
    fetch(E('/datacenters/site/' + id.split('/').map(encodeURIComponent).join('/')))
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then(setS).catch(() => setErr('Could not load this site.'));
  }, [id]);
  const row = (k: string, v: any) => (<div style={{ display: 'flex', gap: 8, fontSize: 12, padding: '2px 0' }}>
    <span style={{ color: '#9aa4b2', minWidth: 110 }}>{k}</span><span>{v}</span></div>);
  return (
    <aside style={{ position: 'absolute', top: 0, right: 0, bottom: 0, width: 420, maxWidth: '100%', overflowY: 'auto', overflowX: 'hidden',
                    background: 'rgba(12,14,20,0.97)', borderLeft: '1px solid #262b36', color: '#e6e9ef', padding: 16, zIndex: 10 }}>
      <button onClick={onClose} style={{ float: 'right', color: '#9aa4b2' }} aria-label="Close">✕</button>
      {err && <p>{err}</p>}
      {!s && !err && <p style={{ color: '#9aa4b2' }}>Loading…</p>}
      {s && (<>
        <h2 style={{ fontSize: 18, fontWeight: 700, marginRight: 24 }}>{s.name}</h2>
        <div style={{ fontSize: 12, color: '#9aa4b2', margin: '4px 0 10px' }}>
          {SOURCES.find((x) => x.key === s.source)?.label} ·{' '}
          <span style={{ color: STATUS_COLOR[s.status] || '#9aa4b2' }}>{s.status}</span>
        </div>
        {row(s.source === 'epoch' ? 'Owner' : 'Operator', s.source === 'epoch' && s.owners?.length ? names(s.owners) : s.operator || '—')}
        {s.users && row('Users', names(s.users))}
        {row('Country', s.country || '—')}
        <No2Line d={s.no2} />
        {row('Address', s.address || '—')}
        {s.source === 'epoch' && row('Location', s.geocode_quality === 'epoch' ? "Epoch AI's map"
          : s.geocode_quality === 'exact' ? 'geocoded from address'
          : s.geocode_quality === 'approximate' ? 'approximate (city level)' : 'not found')}
        {s.source === 'epoch' && (<>
          {row('Power', `${fmt(s.power_mw)} MW (Epoch estimate)`)}
          {row('H100 equivalents', `${fmt(s.h100e)} (Epoch estimate)`)}
          {row('Capital cost', s.capex_usd_bn == null ? '—' : `$${fmt(s.capex_usd_bn, 1)}B, 2025 USD (Epoch estimate)`)}
          {row('Chips', (s.chips || []).join(', ') || '—')}
          {row('Project', s.project || '—')}
          {row('Investors', names(s.investors))}
          {row('Builders', names(s.builders))}
          {row('Energy', names(s.energy))}
        </>)}
        {s.osm_parts?.length > 0 && (<details style={{ fontSize: 12, margin: '8px 0 0' }}>
          <summary style={{ cursor: 'pointer', color: '#9aa4b2' }}>
            Mapped in OpenStreetMap as {s.osm_parts.length} site{s.osm_parts.length > 1 ? 's' : ''} (counted once, as this campus)
          </summary>
          <ul style={{ fontSize: 11, paddingLeft: 16, listStyle: 'disc', marginTop: 4 }}>
            {s.osm_parts.map((x: any) => (<li key={x.id}>
              <a href={`https://www.openstreetmap.org/${x.id.replace(/^osm:/, '')}`} target="_blank" rel="noopener noreferrer" style={{ color: '#4fb3ff' }}>{x.name}</a>
              <span style={{ color: '#6b7280' }}>{x.operator ? ` · ${x.operator}` : ''} · {x.km} km</span></li>))}
          </ul>
        </details>)}
        {s.source === 'underwater' && (<>
          {row('Location', s.location_note || '—')}
          {row('Reported capacity', s.power_mw == null ? '—' : `${s.power_mw} MW`)}
          {s.planned_power_mw != null && row('Planned capacity', `${s.planned_power_mw} MW`)}
          {s.note && <p style={{ fontSize: 12, color: '#c3c9d4', margin: '6px 0 0' }}>{s.note}</p>}
        </>)}
        {s.source === 'pipeline' && (<>
          {row('Stage', `${s.stage || '—'}${s.stage_date ? ` (${s.stage_date})` : ''}`)}
          {row('Power announced', s.power_mw ? `${fmt(s.power_mw)} MW` : '—')}
          {row('Location', s.location_note || '—')}
          {row('Researched', s.as_of || '—')}
          {s.note && <p style={{ fontSize: 12, color: '#c3c9d4', margin: '6px 0 0' }}>{s.note}</p>}
        </>)}
        {s.part_of && row('Part of', s.part_of.replace(/^epoch:/, '') + ' (Epoch AI campus)')}
        {s.reported_users?.length > 0 && (<>
          <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 2px' }}>Reported users</h3>
          <div style={{ fontSize: 10, color: '#6b7280', marginBottom: 6 }}>Not in Epoch's data: researched by Compute Frontier from the sources linked.</div>
          {s.reported_users.map((r: any, i: number) => (
            <div key={i} style={{ fontSize: 12, padding: '6px 0', borderTop: '1px solid #1c212c' }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'baseline', flexWrap: 'wrap' }}>
                <span style={{ fontWeight: 600 }}>{r.company}</span>
                <span style={{ fontSize: 10, color: EVIDENCE_COLOR[r.evidence] || '#9aa4b2', border: '1px solid currentColor', borderRadius: 3, padding: '0 4px' }}>{r.evidence}</span>
                {r.disputed && <span style={{ fontSize: 10, color: '#ff7a59', border: '1px solid currentColor', borderRadius: 3, padding: '0 4px' }}>denied by the operator</span>}
                <span style={{ fontSize: 10, color: '#6b7280', marginLeft: 'auto' }}>{r.role}{r.as_of ? `, as of ${r.as_of}` : ''}</span>
              </div>
              <div style={{ color: '#c3c9d4', fontSize: 11, margin: '2px 0' }}>{r.note}</div>
              <ul style={{ fontSize: 11, paddingLeft: 16, listStyle: 'disc' }}>
                {(r.sources || []).map((x: any, k: number) => /^https?:\/\//.test(x.url) &&
                  <li key={k}><a href={x.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>{x.title}</a></li>)}
              </ul>
            </div>))}
        </>)}
        {s.source !== 'underwater' && s.lat != null && (<>
          <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>From orbit, year by year</h3>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6 }}>
            {YEARS.map((y) => (
              <button key={y} onClick={() => setBig(y)} style={{ textAlign: 'left' }}>
                <Mosaic lat={s.lat} lon={s.lon} url={S2(y)} z={15} size={124} span={512} />
                <div style={{ fontSize: 11, color: '#9aa4b2' }}>{y}</div>
              </button>))}
          </div>
          <button onClick={() => setBig('esri')} style={{ marginTop: 6, textAlign: 'left' }}>
            <Mosaic lat={s.lat} lon={s.lon} url={ESRI} z={17} size={388} span={2048} />
            <div style={{ fontSize: 11, color: '#9aa4b2' }}>Current high-resolution view (Esri, date not shown)</div>
          </button>
          <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
            Sentinel-2 cloudless by EOX IT Services GmbH (contains modified Copernicus Sentinel data), 10 m. Area ≈ 2 km across.
          </p>
        </>)}
        {s.status_override && <p style={{ fontSize: 11, color: '#9aa4b2' }}>
          Compute Frontier research, {s.status_override.date}: {s.status_override.status}{' '}
          {s.status_override.links.map((link: any, i: number) => /^https?:\/\//.test(link.url) &&
            <a key={i} href={link.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}> [{i + 1}]</a>)}
          {' '}Epoch status: {s.upstream_status}.
        </p>}
        {s.timeline?.length > 0 && (<>
          <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>Timeline{s.timeline.some((t: any) => t.origin === 'compute-frontier') ? ' (Epoch AI and Compute Frontier)' : ' (Epoch AI)'}</h3>
          <div style={{ fontSize: 11, color: '#9aa4b2', marginBottom: 6 }}>
            {s.timeline.length} entries: {['cited', 'inferred', 'observed'].map((b) => `${s.timeline.filter((t: any) => t.basis === b).length} ${b}`).join(', ')}
            {s.timeline.some((t: any) => t.projected) ? `; ${s.timeline.filter((t: any) => t.projected).length} projected` : ''}.
          </div>
          <PowerChart timeline={s.timeline} />
          <table style={{ width: '100%', fontSize: 11, marginTop: 6 }}>
            <thead><tr style={{ color: '#9aa4b2', textAlign: 'left' }}><th>Date</th><th>Status</th><th>MW</th><th>H100e</th><th>$B</th><th>Water</th></tr></thead>
            <tbody>{s.timeline.map((t: any, i: number) => {
              // Epoch's status is sometimes a sentence (often the same as the note): show it under the row.
              const long = (t.status || '').length > 30;
              const extra = [long ? t.status : null, t.notes && t.notes !== t.status ? t.notes : null].filter(Boolean) as string[];
              const mark = MARK[t.basis] || '';
              return (<Fragment key={i}>
                <tr style={{ verticalAlign: 'top', fontStyle: t.projected ? 'italic' : undefined }}>
                  <td style={{ whiteSpace: 'nowrap' }} title={t.projected ? 'Projected: dated after today' : undefined}>
                    {t.date}{mark && <span style={{ color: '#f5b83d' }} title={t.basis === 'inferred' ? "Inferred: Epoch's judgment" : 'No source linked for this entry'}> {mark}</span>}
                  </td>
                  <td>{long ? '—' : <Linked text={t.status || ''} />}</td><td>{fmt(t.power_mw)}</td><td>{fmt(t.h100e)}</td><td>{fmt(t.capex_usd_bn, 1)}</td><td>{fmt(t.water_mgd, 2)}</td></tr>
                {t.superseded_by && <tr><td colSpan={6} style={{ color: '#9aa4b2' }}>
                  Epoch estimate retained for reference. See the revised schedule in Compute Frontier research.
                </td></tr>}
                {t.origin === 'compute-frontier' && <tr><td colSpan={6} style={{ color: '#9aa4b2' }}>
                  Compute Frontier research{' '}
                  {t.links.map((link: any, k: number) => /^https?:\/\//.test(link.url) &&
                    <a key={k} href={link.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}> [{k + 1}]</a>)}
                </td></tr>}
                {extra.map((x, k) => <tr key={k}><td colSpan={6} style={{ color: '#9aa4b2', paddingBottom: 4 }}><Linked text={x} /></td></tr>)}
              </Fragment>); })}
            </tbody>
          </table>
          <div style={{ fontSize: 10, color: '#6b7280', marginTop: 6, lineHeight: 1.5 }}>
            <div><span style={{ color: '#f5b83d' }}>**</span> Inferred: Epoch's judgment from several signals (imagery, filings, posts), not a reported fact. Any links are what it rests on.</div>
            <div><span style={{ color: '#f5b83d' }}>†</span> No source linked for this entry: Epoch's own observation, usually from satellite imagery on that date.</div>
            <div>Unmarked entries state what the linked source says. <i>Italic</i> entries are projected (dated after today).</div>
            <div>MW, H100e and $B are Epoch's estimates for each date{s.calc_sheet && /^https?:\/\//.test(s.calc_sheet)
              ? <>, worked out in its <a href={s.calc_sheet} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>calculations sheet</a></> : ''}.</div>
            <div>Source: <a href="https://epoch.ai/data/ai-data-centers" target="_blank" rel="noopener noreferrer" style={{ color: '#4fb3ff' }}>Epoch AI, AI data centers</a> (CC BY 4.0){s.retrieved ? `, retrieved ${s.retrieved}` : ''}.</div>
          </div>
        </>)}
        <No2Section key={s.id} d={s.no2} open={open} />
        {s.source === 'epoch' && <Surroundings s={s} />}
        {s.power && <PowerNearby p={s.power} u={s.utility} />}
        {s.sources?.length > 0 && (<>
          <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>Sources</h3>
          <ul style={{ fontSize: 12, paddingLeft: 16, listStyle: 'disc' }}>
            {s.sources.map((x: any, i: number) => (/^https?:\/\//.test(x.url) &&
              <li key={i}><a href={x.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>{x.title}</a></li>))}
            {s.calc_sheet && /^https?:\/\//.test(s.calc_sheet) && <li><a href={s.calc_sheet} target="_blank" rel="noopener noreferrer nofollow" style={{ color: '#4fb3ff' }}>Epoch calculations sheet</a></li>}
          </ul>
        </>)}
        {s.tags && Object.keys(s.tags).length > 0 && (<>
          <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>Source tags</h3>
          <div style={{ fontSize: 11, fontFamily: 'monospace', color: '#c3c9d4' }}>
            {Object.entries(s.tags).map(([k, v]) => <div key={k}>{k} = {String(v)}</div>)}
          </div>
        </>)}
      </>)}
      {s && big != null && (
        <div onClick={() => setBig(null)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.85)', zIndex: 20,
                                                   display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
          <div onClick={(e) => e.stopPropagation()}>
            <Mosaic lat={s.lat} lon={s.lon} url={big === 'esri' ? ESRI : S2(big)} z={big === 'esri' ? 17 : 15}
                    size={Math.min(640, typeof window !== 'undefined' ? window.innerWidth - 32 : 640)} span={big === 'esri' ? 2048 : 512} />
            <div style={{ display: 'flex', gap: 8, justifyContent: 'center', marginTop: 8, flexWrap: 'wrap' }}>
              {YEARS.map((y) => <button key={y} onClick={() => setBig(y)} style={{ padding: '2px 8px', borderRadius: 4,
                background: big === y ? '#f5b83d' : '#262b36', color: big === y ? '#000' : '#e6e9ef' }}>{y}</button>)}
              <button onClick={() => setBig('esri')} style={{ padding: '2px 8px', borderRadius: 4,
                background: big === 'esri' ? '#f5b83d' : '#262b36', color: big === 'esri' ? '#000' : '#e6e9ef' }}>Now (hi-res)</button>
            </div>
          </div>
        </div>)}
    </aside>
  );
}


// ── scaler growth panel ───────────────────────────────────────────────────────
const SERIES = '#3987e5';                 // one series per chart: the selected scaler
const INK = '#e6e9ef', INK2 = '#9aa4b2', GRID = '#262b36';

/** One measure over quarters. Lines get a crosshair; bars are their own hit targets. */
function QChart({ rows, k, kind, unit, digits = 1, title }: {
  rows: any[]; k: string; kind: 'line' | 'bar'; unit: string; digits?: number; title: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 520, H = 120, L = 40, B = 18;
  const vals = rows.map((r) => r[k]);
  const have = vals.filter((v) => v != null) as number[];
  if (have.length < 2) return null;
  const lo = Math.min(0, ...have), hi = Math.max(...have);
  const X = (i: number) => L + (i + 0.5) * ((W - L) / rows.length);
  const Y = (v: number) => H - B - ((v - lo) / (hi - lo || 1)) * (H - B - 8);
  const bw = Math.max(2, (W - L) / rows.length - 3);
  const solid: string[] = [], proj: string[] = [];
  rows.forEach((r, i) => {
    if (vals[i] == null) return;
    const pt = `${X(i)},${Y(vals[i])}`;
    (r.projected ? proj : solid).push(pt);
    if (r.projected && proj.length === 1 && solid.length) proj.unshift(solid[solid.length - 1]);
  });
  const show = (v: number | null) => (v == null ? '—' : `${v.toLocaleString(undefined, { maximumFractionDigits: digits })} ${unit}`);
  const h = hover != null ? rows[hover] : null;
  const ticks = rows.map((r, i) => (r.q.endsWith('Q1') ? i : -1)).filter((i) => i >= 0);
  return (
    <figure style={{ margin: '10px 0 0' }}>
      <figcaption style={{ fontSize: 12, color: INK, display: 'flex', gap: 8 }}>
        <span>{title}</span>
        <span style={{ marginLeft: 'auto', color: INK2 }}>{h ? <><b style={{ color: INK }}>{show(h[k])}</b> · {h.q}{h.projected ? ' (projected)' : ''}</> : ''}</span>
      </figcaption>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} style={{ display: 'block', touchAction: 'none' }}
           onPointerLeave={() => setHover(null)}
           onPointerMove={(e) => {
             const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
             const x = ((e.clientX - r.left) / r.width) * W;
             setHover(Math.max(0, Math.min(rows.length - 1, Math.floor((x - L) / ((W - L) / rows.length)))));
           }}>
        {[lo, hi].map((v, i) => (<g key={i}>
          <line x1={L} x2={W} y1={Y(v)} y2={Y(v)} stroke={GRID} />
          <text x={L - 4} y={Y(v) + 3} fill={INK2} fontSize={10} textAnchor="end">{v.toLocaleString(undefined, { maximumFractionDigits: 0 })}</text>
        </g>))}
        {ticks.map((i) => <text key={i} x={X(i)} y={H - 4} fill={INK2} fontSize={10} textAnchor="middle">{rows[i].q.slice(0, 4)}</text>)}
        {kind === 'bar' && rows.map((r, i) => vals[i] == null ? null : (
          <rect key={i} x={X(i) - bw / 2} width={bw} y={Math.min(Y(vals[i]), Y(0))} height={Math.max(1, Math.abs(Y(0) - Y(vals[i])))} rx={2}
                fill={SERIES} fillOpacity={r.projected ? 0.35 : hover === i ? 1 : 0.85} />))}
        {kind === 'line' && (<>
          <polyline points={solid.join(' ')} fill="none" stroke={SERIES} strokeWidth={2} />
          {proj.length > 1 && <polyline points={proj.join(' ')} fill="none" stroke={SERIES} strokeWidth={2} strokeDasharray="4 4" />}
        </>)}
        {hover != null && <line x1={X(hover)} x2={X(hover)} y1={4} y2={H - B} stroke={INK2} strokeWidth={1} />}
        {kind === 'line' && hover != null && vals[hover] != null &&
          <circle cx={X(hover)} cy={Y(vals[hover])} r={4} fill={SERIES} stroke="#0c0e14" strokeWidth={2} />}
      </svg>
    </figure>
  );
}

function Tile({ label, value, delta }: { label: string; value: string; delta?: string }) {
  return (
    <div style={{ background: '#151924', border: `1px solid ${GRID}`, borderRadius: 6, padding: '6px 8px', minWidth: 0 }}>
      <div style={{ fontSize: 11, color: INK2 }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 700, color: INK }}>{value}</div>
      {delta && <div style={{ fontSize: 11, color: INK2 }}>{delta}</div>}
    </div>
  );
}

const SHORT: Record<string, string> = { 'Funding strain': 'Funding', 'Siting risk': 'Siting' };

function Scorecard({ card }: { card: any }) {
  const [open, setOpen] = useState(false);
  const fams = card.families as any[];
  const n = card.n || 6;
  // Top third green, bottom third red, on the 1..n rank scale.
  const shade = (score: number | null) => score == null ? INK2 : score <= 1 + (n - 1) / 3 ? '#3ddc84' : score >= 1 + 2 * (n - 1) / 3 ? '#ff7a59' : INK;
  const val = (r: any, key: string) => {
    if ((r.no_cash_flow || []).includes(key)) return 'no cash flow';
    const v = r.metrics[key];
    return v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: 1 });
  };
  const head = { color: INK2 } as const;
  return (
    <section style={{ marginTop: 10 }}>
      <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
        <thead><tr style={{ color: INK2, textAlign: 'right' }}>
          <th style={{ textAlign: 'left' }}>#</th><th style={{ textAlign: 'left' }}>Scaler</th><th>Score</th>
          {fams.map((f) => <th key={f.name} title={f.name} style={{ fontWeight: 400 }}>{SHORT[f.name] || f.name}</th>)}
          <th style={{ fontWeight: 400 }}>Range</th><th style={{ fontWeight: 400 }} title="Families scored">Fam.</th>
        </tr></thead>
        <tbody>{card.rows.map((r: any) => (
          <tr key={r.scaler} style={{ textAlign: 'right', borderTop: `1px solid ${GRID}` }}>
            <td style={{ textAlign: 'left' }}>{r.position}</td><td style={{ textAlign: 'left', fontWeight: 600 }}>{r.scaler}</td>
            <td style={{ fontWeight: 700 }}>{r.overall?.toFixed(2)}</td>
            {fams.map((f) => <td key={f.name} style={{ color: shade(r.families[f.name]) }}>{r.families[f.name]?.toFixed(1) ?? '—'}</td>)}
            <td style={{ color: INK2 }}>{r.position_range[0] === r.position_range[1] ? r.position_range[0] : `${r.position_range[0]}–${r.position_range[1]}`}</td>
            <td style={{ color: r.families_scored < fams.length ? '#f5b83d' : INK2 }}>{r.families_scored}/{fams.length}</td>
          </tr>))}
        </tbody>
      </table>
      </div>
      <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
        Families: Build (MW added in the last 4 quarters, MW due in the next 4), Funding strain (new debt + leases as a share of capex,
        debt ÷ operating cash flow, interest ÷ operating cash flow) and Siting risk (share of MW in high water-stress basins). Rank product:
        each metric ranks the scalers that report it (1 = best), stretched to 1–{n} when fewer report it; a family’s score is the geometric
        mean of its ranks and the score is the geometric mean of the families scored, so each counts equally. Green: top third, red: bottom
        third. Range: the position when any one family is left out. Trailing four quarters to the last completed quarter.
        OpenAI and Anthropic don’t file with the SEC, and SpaceX doesn’t yet have a year of filings, so they have no funding score and
        their scores aren’t directly comparable with the rest. AI labs are credited with the campuses Epoch says they use (confident or
        likely), so a shared campus counts for both its owner and its user.
      </p>
      <button onClick={() => setOpen(!open)} style={{ fontSize: 12, color: '#4fb3ff' }}>{open ? 'Hide' : 'Show'} the metrics behind it</button>
      {open && (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', fontSize: 11, marginTop: 6, borderCollapse: 'collapse' }}>
            <thead><tr style={head}><th style={{ textAlign: 'left' }}>Metric</th>
              {card.rows.map((r: any) => <th key={r.scaler} style={{ textAlign: 'right' }}>{r.scaler}</th>)}</tr></thead>
            <tbody>
              {fams.flatMap((f) => [
                <tr key={f.name}><td colSpan={card.rows.length + 1} style={{ color: INK2, paddingTop: 6 }}>{f.name}</td></tr>,
                ...f.metrics.map((m: any) => (
                  <tr key={m.key} style={{ textAlign: 'right' }}>
                    <td style={{ textAlign: 'left' }}>{m.label} <span style={{ color: INK2 }}>({m.better === 'high' ? 'higher' : 'lower'} is better)</span></td>
                    {card.rows.map((r: any) => (
                      <td key={r.scaler}>{val(r, m.key)}{r.ranks[m.key] != null && <span style={{ color: INK2 }}> #{r.ranks[m.key]}</span>}</td>))}
                  </tr>))])}
              <tr><td colSpan={card.rows.length + 1} style={{ color: INK2, paddingTop: 6 }}>Context (not scored)</td></tr>
              <tr style={{ textAlign: 'right' }}>
                <td style={{ textAlign: 'left' }}>Market cap ($B)</td>
                {card.rows.map((r: any) => <td key={r.scaler}>{val(r, 'market_cap_bn')}</td>)}
              </tr>
              {(card.context || []).map((m: any) => (
                <tr key={m.key} style={{ textAlign: 'right' }}>
                  <td style={{ textAlign: 'left' }}>{m.label}</td>
                  {card.rows.map((r: any) => <td key={r.scaler}>{val(r, m.key)}</td>)}
                </tr>))}
            </tbody>
          </table>
          <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
            Why these aren’t scored: market cap moves with sentiment, so debt looks smallest exactly when risk is building. Epoch tracks about
            100 frontier campuses, not whole fleets, so MW per capex penalises whoever builds most outside them. NO₂ at ~1 km mixes in roads
            and industry and can’t show a campus caused a change. Market cap: latest price (Yahoo, as Osiris uses) × diluted shares from the
            latest filing. Build and siting cover only Epoch’s campuses; money is company-wide. “No cash flow”: operating cash flow not
            positive over the year, ranked worst.
          </p>
        </div>)}
    </section>
  );
}

function GrowthPanel({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState('');
  const [who, setWho] = useState('Scorecard');
  const [table, setTable] = useState(false);
  useEffect(() => {
    fetch(E('/datacenters/scalers')).then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setData).catch(() => setErr('Could not load scaler data.'));
  }, []);
  const sc = data?.scalers?.[who];
  const rows = (sc?.quarters || []).filter((r: any) => r.q >= '2023Q1');
  const actual = rows.filter((r: any) => !r.projected);
  const money = [...actual].reverse().find((r: any) => r.capex_bn != null || r.borrowed_bn != null);
  const last = actual[actual.length - 1];
  const sign = (v: number | null | undefined, d = 1) => v == null ? '—' : `${v > 0 ? '+' : ''}${v.toLocaleString(undefined, { maximumFractionDigits: d })}`;
  const pct = (v: number | null | undefined) => v == null ? '' : ` (${sign(v)}%)`;
  return (
    <aside style={{ position: 'absolute', top: 0, left: 0, bottom: 0, width: 600, maxWidth: '100%', overflowY: 'auto', overflowX: 'hidden', zIndex: 12,
                    background: 'rgba(12,14,20,0.98)', borderRight: `1px solid ${GRID}`, color: INK, padding: 16 }}>
      <button onClick={onClose} style={{ float: 'right', color: INK2 }} aria-label="Close">✕</button>
      <h2 style={{ fontSize: 18, fontWeight: 700 }}>How fast they build, and what they borrow</h2>
      <p style={{ fontSize: 12, color: INK2, margin: '4px 0 10px' }}>
        Power online at the AI campuses Epoch AI tracks, by owner, against capex, debt and finance leases from SEC filings.
      </p>
      {err && <p>{err}</p>}
      {!data && !err && <p style={{ color: INK2 }}>Loading…</p>}
      {data && (<>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }} role="tablist">
          {['Scorecard', ...Object.keys(data.scalers)].map((n) => (
            <button key={n} role="tab" aria-selected={who === n} onClick={() => setWho(n)}
              style={{ padding: '3px 10px', borderRadius: 12, fontSize: 12, border: `1px solid ${GRID}`,
                       background: who === n ? SERIES : 'transparent', color: who === n ? '#fff' : INK }}>{n}</button>))}
        </div>
        {who === 'Scorecard' && data.scorecard && <Scorecard card={data.scorecard} />}
        {sc && last && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: 6, marginTop: 10 }}>
            <Tile label={`Power online, ${last.q}`} value={`${(last.power_mw / 1000).toFixed(2)} GW`}
                  delta={`${sign(last.power_mw_qoq, 0)} MW q/q${pct(last.power_mw_qoq_pct)}`} />
            <Tile label="Campuses with power" value={String(last.campuses_online)} delta={`${sign(last.campuses_online_qoq, 0)} q/q · ${sc.campuses} tracked`} />
            {money?.capex_bn != null && <Tile label={`Capex, ${money.q}`} value={`$${money.capex_bn.toFixed(1)}B`} delta={`${sign(money.capex_bn_qoq)}B q/q${pct(money.capex_bn_qoq_pct)}`} />}
            {money?.borrowed_bn != null && <Tile label={`Debt + finance leases, ${money.q}`} value={`$${money.borrowed_bn.toFixed(0)}B`}
                  delta={`${sign(money.borrowed_bn_qoq)}B q/q${pct(money.borrowed_bn_qoq_pct)}`} />}
            {money?.mw_per_10bn_borrowed_ttm != null && <Tile label="MW added per $10B borrowed (4 qtrs)" value={money.mw_per_10bn_borrowed_ttm.toFixed(0)}
                  delta={`${sign(money.mw_added_ttm, 0)} MW vs ${sign(money.borrowed_ttm_bn)}B`} />}
          </div>)}

        {sc && (<>
        <QChart rows={rows} k="power_mw" kind="line" unit="MW" digits={0} title="Power online (MW; dashed = Epoch's projection)" />
        <QChart rows={rows} k="power_mw_qoq" kind="bar" unit="MW" digits={0} title="Power added per quarter (MW)" />
        {sc.sec ? (<>
          <QChart rows={rows} k="capex_bn" kind="bar" unit="$B" title="Capex per quarter ($B, whole company)" />
          <QChart rows={rows} k="borrowed_bn" kind="line" unit="$B" digits={0} title="Debt + finance leases ($B, end of quarter)" />
          <QChart rows={rows} k="interest_bn" kind="bar" unit="$B" digits={2} title="Interest expense per quarter ($B)" />
          <QChart rows={rows} k="mw_per_10bn_capex_ttm" kind="line" unit="MW" digits={0} title="MW added per $10B of capex (trailing 4 quarters)" />
          <QChart rows={rows} k="mw_per_10bn_borrowed_ttm" kind="line" unit="MW" digits={0} title="MW added per $10B of new borrowing (trailing 4 quarters)" />
        </>) : (
          <p style={{ fontSize: 12, color: INK2, marginTop: 10 }}>
            {who === 'All' ? 'Pick a company for spending and borrowing.' : `${who} doesn’t file quarterly with the SEC, so only its build-out is shown.`}
          </p>)}

        <button onClick={() => setTable(!table)} style={{ marginTop: 12, fontSize: 12, color: '#4fb3ff' }}>{table ? 'Hide' : 'Show'} the numbers</button>
        {table && (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', fontSize: 11, marginTop: 6, borderCollapse: 'collapse' }}>
              <thead><tr style={{ color: INK2, textAlign: 'right' }}>
                <th style={{ textAlign: 'left' }}>Qtr</th><th>MW</th><th>Δ MW</th><th>Δ %</th><th>Online</th>
                {sc.sec && <><th>Capex $B</th><th>Debt+lease $B</th><th>Δ $B</th><th>Interest $B</th></>}
              </tr></thead>
              <tbody>{rows.map((r: any) => (
                <tr key={r.q} style={{ textAlign: 'right', color: r.projected ? INK2 : INK }}>
                  <td style={{ textAlign: 'left' }}>{r.q}{r.projected ? '*' : ''}</td><td>{fmt(r.power_mw)}</td><td>{sign(r.power_mw_qoq, 0)}</td>
                  <td>{r.power_mw_qoq_pct == null ? '—' : `${sign(r.power_mw_qoq_pct)}%`}</td><td>{r.campuses_online}</td>
                  {sc.sec && <><td>{fmt(r.capex_bn, 1)}</td><td title={r.debt_concept || ''}>{fmt(r.borrowed_bn, 1)}{r.leases_carried ? '†' : ''}</td>
                    <td>{sign(r.borrowed_bn_qoq)}</td><td>{fmt(r.interest_bn, 2)}</td></>}
                </tr>))}
              </tbody>
            </table>
            <p style={{ fontSize: 10, color: INK2 }}>* Epoch projection. † Finance leases carried from the last annual report.</p>
          </div>)}

        <h3 style={{ fontSize: 13, fontWeight: 600, margin: '16px 0 6px' }}>Environment against growth, by year</h3>
        <table style={{ width: '100%', fontSize: 11, borderCollapse: 'collapse' }}>
          <thead><tr style={{ color: INK2, textAlign: 'right' }}>
            <th style={{ textAlign: 'left' }}>Year</th><th>GW online</th><th>GW sited in high-stress basins</th><th>NO₂ excess (mean)</th><th>Campuses with NO₂</th></tr></thead>
          <tbody>{sc.environment.map((e: any) => (
            <tr key={e.year} style={{ textAlign: 'right' }}>
              <td style={{ textAlign: 'left' }}>{e.year}</td><td>{e.gw_online.toFixed(2)}</td>
              <td>{e.gw_high_water_stress.toFixed(2)}{e.gw_online ? ` (${Math.round(100 * e.gw_high_water_stress / e.gw_online)}%)` : ''}</td>
              <td>{e.no2_excess_pct_mean == null ? '—' : `${sign(e.no2_excess_pct_mean)}%`}</td><td>{e.no2_campuses}</td>
            </tr>))}
          </tbody>
        </table>
        <p style={{ fontSize: 10, color: '#6b7280', marginTop: 4 }}>
          High-stress basins: Aqueduct’s high or extremely high baseline water stress (1979–2019). It shows where the build-out is
          sited, not stress the campuses caused. NO₂ excess: each campus’s yearly NO₂ within 3 km over a 15–30 km ring, averaged over the campuses measured (continental US).
          It changes as campuses are added, so read it next to GW online, not alone.
        </p>
        </>)}

        <p style={{ fontSize: 10, color: '#6b7280', marginTop: 10 }}>
          Build-out: Epoch AI “AI data centers” (CC-BY 4.0), only the frontier campuses it tracks, credited to their owners (a campus with two
          owners counts for both). Money: SEC EDGAR company filings, whole company, fiscal quarters mapped to the calendar quarter they end in.
          Joint ventures and lease-backed vehicles kept off the balance sheet (such as Meta’s Hyperion financing) are not in debt;
          operating leases are not included. Ratios set Epoch-tracked megawatts against company-wide money, so read them as a trend, not a unit cost.
        </p>
      </>)}
    </aside>
  );
}

const gw = (mw: number) => (mw >= 1000 ? `${(mw / 1000).toFixed(1)} GW` : `${Math.round(mw)} MW`);

/** Power online, on the way and planned for the tracked companies (engine/scalers.py power_totals). */
function PowerTotals({ t }: { t: any }) {
  const cells = [['Operational', 'operational', STATUS_COLOR.operational],
    ['Building', 'building', STATUS_COLOR['under construction']], ['Planned', 'planned', STATUS_COLOR.planned]];
  return (
    <section aria-label="Hyperscaler power" style={{ marginBottom: 8, padding: '6px 8px', borderRadius: 6, background: '#151924', border: '1px solid #262b36' }}>
      <dl style={{ display: 'flex', gap: 8, margin: 0 }}>
        {cells.map(([label, key, color]) => (
          <div key={key} style={{ flex: 1, minWidth: 0 }}>
            <dt style={{ fontSize: 11, color: INK2 }}><span style={{ color }}>●</span> {label}</dt>
            <dd style={{ margin: 0, fontSize: 17, fontWeight: 700, whiteSpace: 'nowrap' }}>{gw(t.mw[key])}</dd>
          </div>))}
      </dl>
      <details style={{ fontSize: 11, color: '#6b7280', marginTop: 2 }}>
        <summary style={{ cursor: 'pointer' }}>AI campuses of {t.companies.length} hyperscalers and AI labs</summary>
        <p style={{ marginTop: 4 }}>{t.companies.join(', ')}. Shared campuses count once.</p>
        <p style={{ marginTop: 4 }}><b>Operational</b>: online now, by Epoch AI's estimates. <b>Building</b>: still to come at campuses
          already under way, as Epoch projects through {t.through}, plus researched projects under construction. <b>Planned</b>:
          announced or in permitting{t.mw.paused > 0 && `; another ${gw(t.mw.paused)} is stalled and not counted`}.</p>
        <p style={{ marginTop: 4 }}>Epoch's figures are total site power, cooling included; other projects are as announced. Covers the AI
          campuses tracked here, not these companies' whole fleets. Not changed by the filters below. <a href="https://bgeier.github.io/compute-frontier/methodology/#power-totals" target="_blank" rel="noopener noreferrer" style={{ color: '#9aa4b2' }}>How it's counted</a></p>
      </details>
    </section>
  );
}

export default function AtlasPage() {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<any>(null);
  const [features, setFeatures] = useState<Feature[]>([]);
  const [on, setOn] = useState<Record<string, boolean>>({ epoch: true, osm: true, peeringdb: false, pipeline: true, underwater: true });
  const [sel, setSel] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [satellite, setSatellite] = useState(false);
  const [status, setStatus] = useState<any>(null);
  const [growth, setGrowth] = useState(false);
  // Water filter: off, or only sites whose basin is high/extremely high (cat >= 3) on Aqueduct's
  // baseline water stress ('ws') or overall water risk ('wr').
  const [water, setWater] = useState<'' | 'ws' | 'wr'>('');
  // Optional overlay: lines from each AI campus to its owners' and users' headquarters.
  const [links, setLinks] = useState(false);
  const [linkData, setLinkData] = useState<any>(null);
  const [strengths, setStrengths] = useState<Record<string, boolean>>({ strong: true, medium: true, weak: true });
  // OSM sites that are buildings of an Epoch campus, or mapped twice (engine/dedup.py): hidden by default.
  const [showParts, setShowParts] = useState(false);
  const [plants, setPlants] = useState(false);
  const [plantData, setPlantData] = useState<any>(null);
  const [no2, setNo2] = useState(false);              // two-week NO2 rings (engine/no2.py)
  const [no2Data, setNo2Data] = useState<any>(null);
  const [no2Err, setNo2Err] = useState('');
  const [no2Win, setNo2Win] = useState<number | null>(null);   // null = overall result, else one window
  const [no2Panel, setNo2Panel] = useState(false);
  const no2Early = useRef(false);                    // turned on before the map loaded: move there once it has
  const openNo2 = () => { if (!no2) { no2Early.current = !map.current; showNo2Area(map.current); } setNo2(true); setNo2Panel(true); setGrowth(false); };

  // data
  useEffect(() => {
    const load = () => {
      fetch(E('/datacenters')).then((r) => r.json()).then((g) => setFeatures(g.features || [])).catch(() => {});
      fetch(E('/datacenters/status')).then((r) => r.json()).then(setStatus).catch(() => {});
    };
    load();
    const iv = setInterval(load, 20000);   // campuses and OSM regions fill in while the engine fetches them
    return () => clearInterval(iv);
  }, []);

  // map
  useEffect(() => {
    let dead = false;
    (async () => {
      const maplibregl = (await import('maplibre-gl')).default;
      if (dead || !el.current) return;
      const m = new maplibregl.Map({
        container: el.current,
        style: DARK_STYLE,
        center: [-40, 30], zoom: 1.6, attributionControl: { compact: true },
        // Carto serves its basemap only through Osiris's same-origin tile proxy.
        transformRequest: (url: string) => url.includes('cartocdn.com')
          ? { url: `${window.location.origin}/api/proxy-tiles?url=${encodeURIComponent(url)}` } : { url },
      });
      m.on('style.load', () => m.setProjection({ type: 'globe' }));
      m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
      m.on('load', () => {
        const first = m.getStyle().layers.find((l: any) => l.type === 'symbol')?.id;   // keep labels above imagery
        m.addSource('sat', { type: 'raster', tiles: [ESRI], tileSize: 256, attribution: 'Esri, Maxar, Earthstar Geographics' });
        m.addLayer({ id: 'sat', type: 'raster', source: 'sat', layout: { visibility: 'none' } }, first);
        m.addSource('plants', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
        m.addLayer({ id: 'plants', type: 'circle', source: 'plants', layout: { visibility: 'none' },
          paint: {
            // Small at world zoom (thousands of plants), sized by MW as you zoom in.
            'circle-radius': ['interpolate', ['linear'], ['zoom'],
              3, ['interpolate', ['linear'], ['sqrt', ['+', ['get', 'operating_mw'], ['get', 'planned_mw']]], 4, 0.6, 60, 3],
              8, ['interpolate', ['linear'], ['sqrt', ['+', ['get', 'operating_mw'], ['get', 'planned_mw']]], 4, 2, 60, 14]],
            'circle-color': ['match', ['get', 'fuel'], ...FUELS.slice(0, -1).flatMap((f) => [f.key, f.color]), FUELS[FUELS.length - 1].color],
            'circle-opacity': ['case', ['get', 'planned_only'], 0, 0.55],
            'circle-stroke-color': ['match', ['get', 'fuel'], ...FUELS.slice(0, -1).flatMap((f) => [f.key, f.color]), FUELS[FUELS.length - 1].color],
            'circle-stroke-width': ['case', ['get', 'planned_only'], 1.5, 0],
          } });
        m.addSource('links', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
        for (const st of STRENGTHS) {
          m.addLayer({ id: `links-${st.key}`, type: 'line', source: 'links', layout: { visibility: 'none', 'line-cap': 'round' },
            filter: ['all', ['==', ['geometry-type'], 'LineString'], ['==', ['get', 'strength'], st.key]],
            paint: { 'line-color': ['match', ['get', 'role'], 'owner', ROLE_COLOR.owner, 'parent', ROLE_COLOR.parent, ROLE_COLOR.user],
                     'line-width': ['case', ['==', ['get', 'role'], 'parent'], 0.8, st.key === 'strong' ? 1.6 : 1.4], 'line-opacity': 0.8,
                     ...(st.dash ? { 'line-dasharray': st.dash } : {}) } });
        }
        // Invisible wide copy of the lines: a hover target bigger than the 1.5px mark.
        m.addLayer({ id: 'links-hit', type: 'line', source: 'links', layout: { visibility: 'none' },
          filter: ['==', ['geometry-type'], 'LineString'], paint: { 'line-width': 12, 'line-opacity': 0 } });
        m.addLayer({ id: 'links-hq', type: 'circle', source: 'links', layout: { visibility: 'none' },
          filter: ['==', ['get', 'kind'], 'hq'],
          paint: { 'circle-radius': 4, 'circle-color': '#e6e9ef', 'circle-stroke-color': '#000', 'circle-stroke-width': 1 } });
        addNo2Layer(m);
        m.addSource('dc', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
        m.addLayer({ id: 'peeringdb', type: 'circle', source: 'dc', filter: ['==', ['get', 'source'], 'peeringdb'],
          paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 2, 1.5, 10, 4], 'circle-color': '#9b8cff', 'circle-opacity': 0.7 } });
        m.addLayer({ id: 'osm', type: 'circle', source: 'dc', filter: ['==', ['get', 'source'], 'osm'],
          paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 2, 1.8, 10, 5], 'circle-color': '#4fb3ff', 'circle-opacity': 0.8 } });
        m.addLayer({ id: 'pipeline', type: 'circle', source: 'dc', filter: ['==', ['get', 'source'], 'pipeline'],
          paint: { 'circle-radius': ['interpolate', ['linear'], ['sqrt', ['coalesce', ['get', 'power_mw'], 20]], 0, 4, 45, 18],
                   'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#ff7a59', 'circle-stroke-width': 2 } });
        m.addLayer({ id: 'epoch', type: 'circle', source: 'dc', filter: ['==', ['get', 'source'], 'epoch'],
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['sqrt', ['coalesce', ['get', 'power_mw'], 20]], 0, 4, 45, 18],
            'circle-color': ['match', ['get', 'status'], 'operational', '#3ddc84', 'under construction', '#f5b83d', 'planned', '#ff7a59', 'stalled', '#f87171', '#9aa4b2'],
            'circle-opacity': 0.85, 'circle-stroke-color': '#000', 'circle-stroke-width': 1,
          } });
        m.addLayer({ id: 'underwater', type: 'circle', source: 'dc', filter: ['==', ['get', 'source'], 'underwater'],
          paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 2, 4, 10, 7],
                   'circle-color': ['case', ['==', ['get', 'status'], 'operational'], '#5eead4', 'rgba(0,0,0,0)'],
                   'circle-stroke-color': '#5eead4', 'circle-stroke-width': 1.5 } });
        for (const { key: id } of SOURCES) {
          m.on('click', id, (e: any) => { e.preventDefault(); setSel(e.features[0].properties.id); });
          m.on('mouseenter', id, () => (m.getCanvas().style.cursor = 'pointer'));
          m.on('mouseleave', id, () => (m.getCanvas().style.cursor = ''));
        }
        const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 });
        for (const layer of ['epoch', 'underwater']) {
          m.on('mousemove', layer, (e: any) => {
            const p = e.features[0].properties;
            const div = document.createElement('div');
            div.style.cssText = 'color:#111;font-size:12px;background:#fff;padding:3px 6px;border-radius:4px;max-width:280px';
            div.textContent = layer === 'underwater' ? `${p.name} · ${p.status}` : `${p.name} — ${p.operator || ''} ${p.power_mw ? `(${Math.round(p.power_mw)} MW)` : ''}`;
            popup.setLngLat(e.lngLat).setDOMContent(div).addTo(m);
          });
          m.on('mouseleave', layer, () => popup.remove());
        }
        m.on('mousemove', 'no2', (e: any) => {
          const div = document.createElement('div');
          div.style.cssText = 'color:#111;font-size:12px;background:#fff;padding:3px 6px;border-radius:4px;max-width:280px';
          div.textContent = `NO₂ · ${e.features[0].properties.label}`;
          popup.setLngLat(e.lngLat).setDOMContent(div).addTo(m);
          m.getCanvas().style.cursor = 'pointer';
        });
        m.on('mouseleave', 'no2', () => { popup.remove(); m.getCanvas().style.cursor = ''; });
        m.on('click', 'no2', (e: any) => { if (!e.defaultPrevented) setSel(e.features[0].properties.id); });
        const linkLabel = (p: any) => p.kind === 'hq' ? `${p.company} headquarters, ${p.hq}`
          : p.role === 'parent' ? `${p.company} → parent ${p.parent} (${p.origin === 'override' ? 'Compute Frontier' : 'Wikidata'})`
          : `${p.company} → ${p.site}: ${p.role}, ${p.evidence}${p.origin === 'reported' ? ' (Compute Frontier research)' : ' (Epoch AI)'}${p.disputed === true || p.disputed === 'true' ? ', denied by the operator' : ''}`;
        m.on('mousemove', 'plants', (e: any) => {
          const p = e.features[0].properties;
          const div = document.createElement('div');
          div.style.cssText = 'color:#111;font-size:12px;background:#fff;padding:3px 6px;border-radius:4px;max-width:280px';
          div.textContent = `${p.name} (${p.operator}): ${FUEL_LABEL(p.fuel)}, ${Math.round(p.operating_mw)} MW operating`
            + (p.planned_mw > 0 ? `, ${Math.round(p.planned_mw)} MW planned` : '') + ' · EIA-860M';
          popup.setLngLat(e.lngLat).setDOMContent(div).addTo(m);
        });
        m.on('mouseleave', 'plants', () => popup.remove());
        for (const id of ['links-hit', 'links-hq']) {
          m.on('mousemove', id, (e: any) => {
            const div = document.createElement('div');
            div.style.cssText = 'color:#111;font-size:12px;background:#fff;padding:3px 6px;border-radius:4px;max-width:280px';
            div.textContent = linkLabel(e.features[0].properties);
            popup.setLngLat(e.lngLat).setDOMContent(div).addTo(m);
            m.getCanvas().style.cursor = 'pointer';
          });
          m.on('mouseleave', id, () => { popup.remove(); m.getCanvas().style.cursor = ''; });
          m.on('click', id, (e: any) => { const p = e.features[0].properties; if (p.site_id) { e.preventDefault(); setSel(p.site_id); } });
        }
        map.current = m;
        if (no2Early.current) showNo2Area(m);
        setFeatures((f) => [...f]);   // trigger the data effect now that the source exists
      });
    })();
    return () => { dead = true; map.current?.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const src = map.current?.getSource('dc');
    if (src) src.setData({ type: 'FeatureCollection', features });
  }, [features]);
  useEffect(() => {
    const m = map.current; if (!m) return;
    for (const { key: k } of SOURCES) if (m.getLayer(k)) m.setLayoutProperty(k, 'visibility', on[k] ? 'visible' : 'none');
  }, [on, features]);
  useEffect(() => {
    const m = map.current; if (!m) return;
    for (const { key: k } of SOURCES) {
      if (!m.getLayer(k)) continue;
      const f: any[] = ['all', ['==', ['get', 'source'], k]];
      if (water) f.push(['>=', ['coalesce', ['get', water], -9], 3]);
      if (!showParts) f.push(['!', ['has', 'part_of']], ['!', ['has', 'dup_of']]);
      m.setFilter(k, f);
    }
  }, [water, showParts, features]);
  useEffect(() => {
    if (plants && !plantData) fetch(E('/datacenters/power')).then((r) => r.json()).then(setPlantData).catch(() => {});
    const m = map.current; if (!m) return;
    const src = m.getSource('plants');
    if (src && plantData) src.setData(plantData);
    if (m.getLayer('plants')) m.setLayoutProperty('plants', 'visibility', plants ? 'visible' : 'none');
  }, [plants, plantData, features]);
  useEffect(() => {
    if (no2 && !no2Data) fetch(E('/datacenters/no2')).then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then((d) => { setNo2Data(d); setNo2Err(''); }).catch(() => setNo2Err('Could not load the NO₂ data.'));
  }, [no2, no2Data]);
  useEffect(() => {
    const m = map.current; if (!m?.getLayer('no2')) return;
    if (no2Data) m.getSource('no2').setData(no2Features(no2Data, no2Win));
    m.setLayoutProperty('no2', 'visibility', no2 ? 'visible' : 'none');
  }, [no2, no2Data, no2Win, features]);
  useEffect(() => {
    if (links && !linkData) fetch(E('/datacenters/connections')).then((r) => r.json()).then(setLinkData).catch(() => {});
  }, [links, linkData]);
  useEffect(() => {
    const m = map.current; if (!m) return;
    const src = m.getSource('links');
    if (src && linkData) src.setData(linkData);
    for (const st of STRENGTHS) if (m.getLayer(`links-${st.key}`))
      m.setLayoutProperty(`links-${st.key}`, 'visibility', links && strengths[st.key] ? 'visible' : 'none');
    if (m.getLayer('links-hq')) m.setLayoutProperty('links-hq', 'visibility', links ? 'visible' : 'none');
    if (m.getLayer('links-hit')) {
      m.setLayoutProperty('links-hit', 'visibility', links ? 'visible' : 'none');
      m.setFilter('links-hit', ['all', ['==', ['geometry-type'], 'LineString'],
        ['in', ['get', 'strength'], ['literal', STRENGTHS.filter((s) => strengths[s.key]).map((s) => s.key)]]]);
    }
  }, [links, linkData, strengths, features]);
  useEffect(() => {
    const m = map.current; if (!m?.getLayer('sat')) return;
    m.setLayoutProperty('sat', 'visibility', satellite ? 'visible' : 'none');
  }, [satellite]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const f of features) {
      if (water && !((f.properties[water] ?? -9) >= 3)) continue;
      if (!showParts && (f.properties.part_of || f.properties.dup_of)) continue;
      c[f.properties.source] = (c[f.properties.source] || 0) + 1;
    }
    return c;
  }, [features, water, showParts]);
  const matches = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (s.length < 2) return [];
    return features.filter((f) => on[f.properties.source] && (showParts || !(f.properties.part_of || f.properties.dup_of)) &&
      `${f.properties.name} ${f.properties.operator || ''} ${f.properties.country || ''}`.toLowerCase().includes(s))
      .sort((a, b) => (a.properties.source === 'epoch' ? -1 : 0) - (b.properties.source === 'epoch' ? -1 : 0))
      .slice(0, 10);
  }, [q, features, on, showParts]);
  const fly = (f: Feature) => {
    map.current?.flyTo({ center: f.geometry.coordinates, zoom: 13 });
    setSel(f.properties.id); setQ('');
  };

  // Open a campus from the NO2 list or a campus panel, without zooming past its surroundings.
  const openSite = (id: string) => {
    const f = features.find((x) => x.properties.id === id);
    if (f) map.current?.flyTo({ center: f.geometry.coordinates, zoom: 9 });
    if (window.innerWidth < 980) setNo2Panel(false);   // no room for both panels
    setSel(id);
  };

  return (
    <main style={{ position: 'fixed', inset: 0, background: '#0b0d12', color: '#e6e9ef', fontFamily: 'system-ui, sans-serif' }}>
      <div ref={el} style={{ position: 'absolute', inset: 0 }} />
      <div style={{ position: 'absolute', top: 12, left: 12, width: 300, maxWidth: 'calc(100% - 24px)', zIndex: 5,
                    maxHeight: 'calc(100% - 24px)', overflowY: 'auto',
                    background: 'rgba(12,14,20,0.92)', border: '1px solid #262b36', borderRadius: 8, padding: 12 }}>
        <div style={{ fontWeight: 700, letterSpacing: 1 }}>COMPUTE FRONTIER</div>
        <div style={{ fontSize: 11, color: '#9aa4b2', marginBottom: 8 }}>Known data centers, and how they grow</div>
        {status?.power_totals && <PowerTotals t={status.power_totals} />}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, operator, country"
          style={{ width: '100%', padding: '6px 8px', borderRadius: 6, background: '#151924', border: '1px solid #262b36', fontSize: 13 }} />
        {matches.length > 0 && (
          <div style={{ marginTop: 4, maxHeight: 240, overflowY: 'auto' }}>
            {matches.map((f) => (
              <button key={f.properties.id} onClick={() => fly(f)} style={{ display: 'block', width: '100%', textAlign: 'left', fontSize: 12, padding: '4px 2px' }}>
                <span style={{ color: SOURCES.find((s) => s.key === f.properties.source)?.color }}>●</span> {f.properties.name}
                <span style={{ color: '#9aa4b2' }}> · {f.properties.operator || f.properties.country || ''}</span>
              </button>))}
          </div>)}
        <div style={{ marginTop: 10 }}>
          {SOURCES.map((s) => (
            <label key={s.key} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '2px 0' }}>
              <input type="checkbox" checked={on[s.key]} onChange={() => setOn({ ...on, [s.key]: !on[s.key] })} />
              <span style={{ color: s.color }}>●</span> {s.label}
              <span style={{ marginLeft: 'auto', color: '#9aa4b2' }}>{(counts[s.key] || 0).toLocaleString()}</span>
            </label>))}
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '2px 0 0 20px', color: '#9aa4b2' }}
            title="OpenStreetMap often maps an AI campus building by building. Those buildings, and sites mapped twice, are hidden so each campus counts once.">
            <input type="checkbox" checked={showParts} onChange={() => setShowParts(!showParts)} />
            Show OSM buildings inside AI campuses{status?.dedup ? ` (${(status.dedup.osm_parts_of_campuses + status.dedup.osm_duplicates).toLocaleString()} hidden)` : ''}
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '6px 0 0' }}>
            <input type="checkbox" checked={satellite} onChange={() => setSatellite(!satellite)} /> Satellite basemap
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '6px 0 0' }}>
            <input type="checkbox" checked={plants} onChange={() => setPlants(!plants)} /> Power plants (US, 20 MW+)
          </label>
          {plants && (<div style={{ fontSize: 11, color: '#9aa4b2', margin: '2px 0 0 20px' }}>
            <div>{FUELS.map((f, i) => <span key={f.key}>{i > 0 && ' · '}<span style={{ color: f.color }}>●</span> {f.label}</span>)}</div>
            <div style={{ fontSize: 10, color: '#6b7280', marginTop: 2 }}>
              Size = MW; hollow = planned only. EIA-860M{plantData?.file ? `, ${plantData.file.replace(/_generator(\d{4})\.xlsx$/, ' $1')}` : ''}.
            </div></div>)}
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '6px 0 0' }}>
            <input type="checkbox" checked={links} onChange={() => setLinks(!links)} /> Owner &amp; user links
          </label>
          {links && (<div style={{ fontSize: 11, color: '#9aa4b2', margin: '2px 0 0 20px' }}>
            <div>
              <span style={{ color: ROLE_COLOR.owner }}>━</span> owner · <span style={{ color: ROLE_COLOR.user }}>━</span> user
              · <span style={{ color: '#e6e9ef' }}>●</span> headquarters
            </div>
            {STRENGTHS.map((st) => (
              <label key={st.key} title={st.help} style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '1px 0' }}>
                <input type="checkbox" checked={strengths[st.key]} onChange={() => setStrengths({ ...strengths, [st.key]: !strengths[st.key] })} />
                <svg width="28" height="6" aria-hidden="true"><line x1="1" y1="3" x2="27" y2="3" stroke="#e6e9ef" strokeWidth="1.6" strokeLinecap="round"
                  strokeDasharray={st.dash ? st.dash.map((d) => d * 1.6).join(' ') : undefined} /></svg>
                {st.label}
              </label>))}
            <div style={{ fontSize: 10, color: '#6b7280', marginTop: 2 }}>
              Lines run to company headquarters, not to where the compute is used. Epoch AI's owners and users, plus users
              Compute Frontier researched (open a campus for sources). Hover a line for its evidence.
              {linkData?.no_hq?.length > 0 && ` No headquarters set for: ${linkData.no_hq.join(', ')}.`}
            </div>
          </div>)}
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '6px 0 0' }}>
            Water
            <select value={water} onChange={(e) => setWater(e.target.value as any)}
              style={{ flex: 1, background: '#151924', border: '1px solid #262b36', borderRadius: 4, fontSize: 12, padding: '2px 4px' }}>
              <option value="">all sites</option>
              <option value="ws">only high water-stress basins</option>
              <option value="wr">only high overall water risk</option>
            </select>
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '6px 0 0' }}>
            <input type="checkbox" checked={no2} onChange={() => (no2 ? setNo2(false) : openNo2())} /> NO₂ change (satellite, North America)
            {no2 && !no2Panel && <button onClick={openNo2} style={{ marginLeft: 'auto', color: '#4fb3ff' }}>list</button>}
          </label>
          {water && <div style={{ fontSize: 10, color: '#6b7280', marginTop: 2 }}>
            High or extremely high in WRI Aqueduct 4.0 ({water === 'ws' ? 'baseline water stress, 1979–2019' : 'overall water risk: quantity, quality and regulatory risk'}).
            Where sites are, not their effect. Counts above are filtered.</div>}
        </div>
        <button onClick={() => { setGrowth(true); setNo2Panel(false); }} style={{ marginTop: 10, width: '100%', padding: '6px 8px', borderRadius: 6, fontSize: 12,
                  background: '#151924', border: '1px solid #262b36', textAlign: 'left' }}>
          📈 Scaler growth vs borrowing →
        </button>
        <div style={{ fontSize: 11, color: '#9aa4b2', marginTop: 8 }}>
          AI campus color: <span style={{ color: STATUS_COLOR.operational }}>operational</span> ·{' '}
          <span style={{ color: STATUS_COLOR['under construction'] }}>building</span> ·{' '}
          <span style={{ color: STATUS_COLOR.planned }}>planned</span> ·{' '}
          <span style={{ color: STATUS_COLOR.stalled }}>stalled</span>; size = power
        </div>
        {status?.osm_regions_missing?.length > 0 && (
          <div style={{ fontSize: 11, color: '#9aa4b2', marginTop: 6 }}>
            OpenStreetMap: {status.osm_regions_cached.length} of {status.osm_regions_cached.length + status.osm_regions_missing.length} regions
            loaded{status.refreshing ? ', fetching more…' : ''}
          </div>)}
        <div style={{ fontSize: 10, color: '#6b7280', marginTop: 8 }}>
          Data: Epoch AI “AI data centers” (CC-BY 4.0) · © OpenStreetMap contributors (ODbL) · PeeringDB · WRI Aqueduct 4.0 (CC-BY 4.0) · EPA ECHO · SEC EDGAR · NASA HAQAST / Copernicus Sentinel-5P
        </div>
      </div>
      {sel && <Dossier id={sel} open={openSite} onClose={() => setSel(null)} />}
      {no2Panel && no2 && <No2Panel data={no2Data} err={no2Err} win={no2Win} setWin={setNo2Win} sel={sel} onClose={() => setNo2Panel(false)}
        open={openSite} />}
      {growth && <GrowthPanel onClose={() => setGrowth(false)} />}
    </main>
  );
}
