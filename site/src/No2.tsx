'use client';

/**
 * Two-week satellite NO2 change (engine/no2.py): the map layer, the side panel and the campus section.
 *
 * Used by the local app (integrations/osiris/atlas-page.tsx) and the public site. site/src/No2.tsx is
 * a copy: run `cp integrations/osiris/No2.tsx site/src/No2.tsx` after editing (the QA gate compares them).
 *
 * Names, notes and links come from public sources: render them as text, never as HTML.
 */
import { useEffect, useMemo, useState } from 'react';

const INK = '#e6e9ef', INK2 = '#9aa4b2', INK3 = '#8b93a1', GRID = '#262b36', LINK = '#4fb3ff';
const UP = '#e76624', DOWN = '#338ced', FLAT = '#5b6472';        // above, below and near the "before" level

type Kind = { label: string; color: string; icon: string; line: string };
export const NO2_STATUS: Record<string, Kind> = {
  sustained: { label: 'Sustained rise', color: '#ff4d6d', icon: '▲', line: 'NO₂ downwind of this site rose well above its earlier level, and stayed up for at least a month.' },
  small: { label: 'Small rise', color: '#f5b83d', icon: '△', line: 'NO₂ passed the score for an alert, but the rise is small. This can happen where the air was very steady before.' },
  past: { label: 'Past rise', color: '#9aa4b2', icon: '▽', line: 'NO₂ passed the alert level in the past, then dropped back below it.' },
  single: { label: 'One high reading', color: '#c9a45c', icon: '◇', line: 'One two-week reading was high and the next was not, so this isn’t an alert.' },
  none: { label: 'No alert', color: '#7f8a99', icon: '○', line: 'No rise big enough to stand out. A smaller or well-controlled source could still be here.' },
  short: { label: 'Too few clear readings', color: '#5b6472', icon: '–', line: 'Too many cloudy or calm weeks to judge this site.' },
  pending: { label: 'Not measured yet', color: '#5b6472', icon: '…', line: 'The satellite record for this site is still being fetched.' },
  review: { label: 'Awaiting review', color: '#5b6472', icon: '…', line: 'There is a change here that a person has to check before it is shown.' },
  uncovered: { label: 'Not covered', color: '#5b6472', icon: '–', line: 'NASA’s TEMPO satellite only watches North America.' },
  approximate: { label: 'Not measured', color: '#5b6472', icon: '–', line: 'This site’s position is only known roughly (its city, county or area), which is too rough for this test.' },
};
const ORDER = ['sustained', 'small', 'past', 'single', 'none', 'short', 'pending', 'review'];
const TIER: Record<string, { label: string; color: string }> = {
  confirmed: { label: 'Confirmed signal', color: '#ff4d6d' }, elevated: { label: 'Elevated', color: '#ff7a59' },
  watch: { label: 'Watch', color: '#f5b83d' }, track: { label: 'Track', color: '#9aa4b2' },
};
const kind = (s?: string) => NO2_STATUS[s || ''] || NO2_STATUS.pending;
/** What to call a result: an alert that has eased is a past rise, whatever its size was. */
const shown = (x: any): string => (['sustained', 'small'].includes(x.status) && !x.ongoing ? 'past' : x.status);
const signed = (v: number | null | undefined, d = 2) => (v == null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}`);
const month = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
const dayBefore = (iso: string) => new Date(Date.parse(iso + 'T00:00:00Z') - 864e5).toISOString().slice(0, 10);
/** Windows are [start, end): show the last day they hold. */
const span = (a: string, b: string) => {
  const f = (iso: string, y: boolean) => new Date(iso + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(y ? { year: 'numeric' } : {}), timeZone: 'UTC' });
  return `${f(a, false)} – ${f(dayBefore(b), true)}`;
};
/** An alert judged against almost no earlier readings from the same season is weak evidence. */
const thinSeason = (x: any) => ['sustained', 'small'].includes(x.status) && x.season_n != null && x.season_n < 4;
const riseColor = (v: number | null | undefined) => (v == null ? FLAT : v >= 0.5 ? UP : v <= -0.5 ? DOWN : FLAT);

// ── map layer ─────────────────────────────────────────────────────────────────

/** Rings around the covered campuses: the overall result, or one window's reading. */
export function no2Features(data: any, win: number | null) {
  return { type: 'FeatureCollection', features: (data?.sites || []).map((s: any) => {
    const rise = win == null ? null : s.rise[win];
    const st = shown(s), k = kind(st);
    const r = win == null ? ({ sustained: 24, small: 18, past: 14, single: 14 } as any)[st] || 11
      : rise == null ? 8 : 9 + Math.min(24, Math.abs(rise) * 8);
    return { type: 'Feature', geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      properties: { id: s.id, r, color: win == null ? k.color : riseColor(rise),
        fill: win == null ? (st === 'sustained' ? 0.22 : st === 'small' ? 0.12 : 0) : rise == null ? 0 : 0.25,
        width: win == null && !['sustained', 'small', 'past', 'single'].includes(st) ? 1 : 2,
        opacity: win != null && rise == null ? 0.3 : 0.95,
        label: win == null ? `${s.name}: ${k.label}${s.onset ? `, from ${month(s.onset)}${s.ongoing ? '' : ', since eased'}` : ''}`
          : `${s.name}: ${rise == null ? 'no usable reading' : `${signed(rise)} vs before (score ${signed(s.z[win], 1)})`}` } };
  }) };
}

/** Add before the site dots, so the dots stay clickable on top of the rings. */
export function addNo2Layer(m: any) {
  m.addSource('no2', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  m.addLayer({ id: 'no2', type: 'circle', source: 'no2', layout: { visibility: 'none' },
    paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 2, ['*', 0.7, ['get', 'r']], 9, ['*', 1.6, ['get', 'r']]],
             'circle-color': ['get', 'color'], 'circle-opacity': ['get', 'fill'], 'circle-stroke-color': ['get', 'color'],
             'circle-stroke-width': ['get', 'width'], 'circle-stroke-opacity': ['get', 'opacity'] } });
}

/** Bring the covered area into view beside the panel, unless the map is already close up inside it. */
export function showNo2Area(m: any) {
  if (!m) return;
  const { lng, lat } = m.getCenter(), wide = window.innerWidth >= 980;
  if (m.getZoom() > 4 && lng > -135 && lng < -60 && lat > 18 && lat < 58) return;
  m.fitBounds([[-125, 25], [-67, 50]], { padding: { left: wide ? 420 : 20, right: 20, top: 20, bottom: 20 }, duration: 800 });
}

// ── charts ────────────────────────────────────────────────────────────────────

function Spark({ v, status }: { v: (number | null)[]; status: string }) {
  const W = 92, H = 22, hi = Math.max(2, ...v.map((x) => x ?? 0)), lo = Math.min(-1, ...v.map((x) => x ?? 0));
  const Y = (x: number) => H - 1 - ((x - lo) / (hi - lo)) * (H - 2);
  const w = W / (v.length || 1);
  return (
    <svg width={W} height={H} aria-hidden="true" style={{ flex: 'none' }}>
      <line x1={0} x2={W} y1={Y(0)} y2={Y(0)} stroke={GRID} />
      {v.map((x, i) => x == null ? null : <rect key={i} x={i * w} width={Math.max(0.8, w - 0.3)} y={Math.min(Y(x), Y(0))}
        height={Math.max(0.8, Math.abs(Y(x) - Y(0)))} fill={x >= 0.5 && status === 'sustained' ? NO2_STATUS.sustained.color : x >= 0.5 ? UP : FLAT} />)}
    </svg>);
}

/** Each window's change from the campus's own "before" level. Arrow keys move the reading. */
function ChangeChart({ d }: { d: any }) {
  const [at, setAt] = useState<number | null>(null);
  const rows = d.windows as any[];
  const W = 388, H = 150, L = 26, B = 18, T = 8;
  const vals = rows.map((r) => r.rise).filter((v) => v != null) as number[];
  if (vals.length < 2) return null;
  const hi = Math.max(1.5, ...vals), lo = Math.min(-1, ...vals);
  const w = (W - L) / rows.length;
  const X = (i: number) => L + i * w;
  const Y = (v: number) => T + ((hi - v) / (hi - lo)) * (H - B - T);
  const nBase = rows.filter((r) => r.end <= d.baseline_end).length;
  const alerts = new Set(d.alerts);
  const line = d.sd ? Math.max(d.rule.z * d.sd, d.rule.rise) : null;
  const r = at == null ? null : rows[at];
  const ticks = [Math.ceil(lo), 0, Math.floor(hi)].filter((v, i, a) => a.indexOf(v) === i);
  return (
    <figure style={{ margin: '8px 0 0' }}>
      <figcaption style={{ fontSize: 11, color: INK2, minHeight: 32 }} aria-live="polite">
        {r ? <><b style={{ color: INK }}>{span(r.start, r.end)}</b><br />
          {r.rise == null ? `No usable reading: ${r.n} clear scene${r.n === 1 ? '' : 's'}, ${d.rule.min_scenes} needed`
            : <>{signed(r.rise)} vs before · score {signed(r.z, 1)} · {r.n} clear scenes{alerts.has(r.start) ? ' · part of the alert' : ''}</>}</>
          : <>Change from this site’s own earlier level, 10¹⁵ molecules/cm².<br />Hover or tap a bar for its dates.</>}
      </figcaption>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} tabIndex={0} role="img" style={{ display: 'block', touchAction: 'pan-y' }}
           aria-label={`NO2 change every two weeks, ${rows[0].start} to ${rows[rows.length - 1].end}. ${kind(shown(d)).label}.`}
           onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
           onKeyDown={(e) => {
             const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
             if (step) { e.preventDefault(); setAt((i) => Math.max(0, Math.min(rows.length - 1, (i ?? rows.length - 1 - step) + step))); }
           }}
           onPointerMove={(e) => {
             const b = e.currentTarget.getBoundingClientRect();
             setAt(Math.max(0, Math.min(rows.length - 1, Math.floor((((e.clientX - b.left) / b.width) * W - L) / w))));
           }}>
        <rect x={L} width={nBase * w} y={T} height={H - B - T} fill="#ffffff" fillOpacity={0.05} />
        <text x={L + 4} y={T + 10} fontSize={10} fill={INK3}>before</text>
        {ticks.map((v) => (<g key={v}><line x1={L} x2={W} y1={Y(v)} y2={Y(v)} stroke={v === 0 ? '#4a5261' : GRID} />
          <text x={L - 4} y={Y(v) + 3} fontSize={10} fill={INK2} textAnchor="end">{v > 0 ? `+${v}` : v < 0 ? `−${-v}` : 0}</text></g>))}
        {line != null && line <= hi && (<g><line x1={X(nBase)} x2={W} y1={Y(line)} y2={Y(line)} stroke={INK2} strokeDasharray="3 3" />
          <text x={W} y={Y(line) - 3} fontSize={10} fill={INK2} textAnchor="end">alert level</text></g>)}
        {rows.map((x, i) => x.rise == null ? <line key={i} x1={X(i) + w / 2} x2={X(i) + w / 2} y1={Y(0) - 1.5} y2={Y(0) + 1.5} stroke={INK3} />
          : <rect key={i} x={X(i) + 0.5} width={Math.max(1, w - 1)} y={Math.min(Y(x.rise), Y(0))} height={Math.max(1, Math.abs(Y(x.rise) - Y(0)))}
              fill={alerts.has(x.start) ? kind(d.status).color : FLAT} fillOpacity={at == null || at === i ? 1 : 0.65} />)}
        {at != null && <rect x={X(at)} width={w} y={T} height={H - B - T} fill="#fff" fillOpacity={0.1} />}
        {rows.map((x, i) => x.start.endsWith('-01-01') ? <text key={x.start} x={X(i)} y={H - 4} fontSize={10} fill={INK2}>{x.start.slice(0, 4)}</text> : null)}
      </svg>
    </figure>);
}

// One hue, light = more. The scale is the same for every campus, so noise looks like noise.
const RAMP = ['#151b26', '#0e3d7e', '#1757ac', '#2370cd', '#338ced', '#6aabf1', '#9dc8f7', '#cce3fd'];
const TOP = 4;
function Field({ f, title }: { f: (number | null)[][]; title: string }) {
  const n = f.length, S = 184, c = S / n;
  return (
    <figure style={{ margin: 0, flex: 1, minWidth: 0 }}>
      <svg width="100%" viewBox={`0 0 ${S} ${S}`} role="img" aria-label={title} style={{ display: 'block', borderRadius: 4 }}>
        {f.map((row, j) => row.map((v, i) => (
          <rect key={`${j}-${i}`} x={i * c} y={S - (j + 1) * c} width={c + 0.3} height={c + 0.3}
            fill={v == null ? '#0c0e14' : RAMP[Math.max(0, Math.min(RAMP.length - 1, Math.floor((v / TOP) * RAMP.length)))]}>
            <title>{v == null ? 'no data' : `${signed(v, 1)}`}</title></rect>)))}
        <circle cx={S / 2} cy={S / 2} r={4} fill="none" stroke="#ff4d6d" strokeWidth={2} />
      </svg>
      <figcaption style={{ fontSize: 11, color: INK2, marginTop: 2 }}>{title}</figcaption>
    </figure>);
}

function Plume({ m }: { m: any }) {
  return (<>
    <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
      <Field f={m.before} title="Before" />
      <Field f={m.after} title={`${m.during_alert ? 'During the alert' : 'Latest'}: ${month(m.after_from)} – ${month(dayBefore(m.after_to))}`} />
    </div>
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: INK2, marginTop: 4 }}>
      <span>wind →</span>
      <span style={{ marginLeft: 'auto' }}>0</span>
      <span style={{ display: 'flex' }} aria-hidden="true">{RAMP.map((x) => <span key={x} style={{ width: 14, height: 8, background: x }} />)}</span>
      <span>{TOP}+ above upwind air</span>
    </div>
    <p style={{ fontSize: 11, color: INK3, marginTop: 4 }}>
      Not a north-up map. Every scene is turned so the wind blows left to right, then averaged, so a source at the site (red circle)
      shows as a streak to its right. Each picture is {2 * m.half_km} km across.
    </p>
  </>);
}

// ── campus section ────────────────────────────────────────────────────────────

function Badge({ text, color }: { text: string; color: string }) {
  return <span style={{ fontSize: 11, fontWeight: 600, color, border: `1px solid ${color}`, borderRadius: 4, padding: '1px 6px', whiteSpace: 'nowrap' }}>{text}</span>;
}

function WatchBox({ w }: { w: any }) {
  const t = TIER[w.tier] || TIER.track;
  return (
    <details style={{ marginTop: 10, border: `1px solid ${GRID}`, borderRadius: 6, padding: '6px 8px', fontSize: 12 }}>
      <summary style={{ cursor: 'pointer' }}>On-site gas watch list <Badge text={t.label} color={t.color} /></summary>
      {!w.reviewed && <p style={{ fontSize: 11, color: '#f5b83d', marginTop: 6 }}>Draft research, not reviewed yet: shown only in the local app.</p>}
      <p style={{ marginTop: 6, color: '#c3c9d4' }}>{w.why}</p>
      <ul style={{ fontSize: 11, paddingLeft: 16, listStyle: 'disc', marginTop: 6 }}>
        {w.plants.map((p: any, i: number) => <li key={i}>{p.name}
          <span style={{ color: INK2 }}>{p.mw ? ` · ${p.mw.toLocaleString()} MW` : ''} · {p.state}{p.mobile ? ', mobile' : ''} · permit: {p.permit} · NOx controls: {p.controls}</span></li>)}
      </ul>
      <p style={{ marginTop: 6 }}><span style={{ color: INK2 }}>Check next:</span> {w.next}</p>
      <ul style={{ fontSize: 11, paddingLeft: 16, listStyle: 'disc', marginTop: 6 }}>
        {(w.sources || []).map((x: any, i: number) => /^https?:\/\//.test(x.url) &&
          <li key={i}><a href={x.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: LINK }}>{x.title}</a></li>)}
      </ul>
      <p style={{ fontSize: 11, color: INK3, marginTop: 6 }}>A tier says what to check next. It is not a finding that anyone broke a rule.</p>
    </details>);
}

const VERDICT: Record<string, string> = { campus: 'likely this campus', 'other-source': 'likely another source', unclear: 'source unclear' };

/** One line near the top of a campus panel, with a jump to the section. */
export function No2Line({ d }: { d: any }) {
  if (!d || d.status === 'uncovered') return null;
  const k = kind(shown(d));
  return (<div style={{ display: 'flex', gap: 8, fontSize: 12, padding: '2px 0' }}>
    <span style={{ color: INK2, minWidth: 110 }}>NO₂ change</span>
    <button onClick={() => document.getElementById('no2-change')?.scrollIntoView({ behavior: 'smooth' })} style={{ textAlign: 'left' }}>
      <span style={{ color: k.color }}>{k.icon} {k.label}</span>{d.onset ? ` from ${month(d.onset)}${d.ongoing ? '' : ', since eased'}` : ''} <span style={{ color: LINK }}>details ↓</span></button></div>);
}

export function No2Section({ d, open }: { d: any; open?: (id: string) => void }) {
  const [table, setTable] = useState(false);
  if (!d || (d.status === 'uncovered' && !d.watch)) return null;
  const k = kind(shown(d));
  const measured = !!d.peak;
  const share = d.compare && d.would_alert > 0 ? Math.round((100 * d.would_alert) / d.compare) : null;
  return (
    <section id="no2-change">
      <h3 style={{ fontSize: 13, fontWeight: 600, margin: '14px 0 6px' }}>NO₂ change, every two weeks</h3>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
        <Badge text={`${k.icon} ${k.label}`} color={k.color} />
        {d.onset && <span style={{ fontSize: 12 }}>from {month(d.onset)}{d.ongoing ? ', still up' : ', since eased'}</span>}
      </div>
      <p style={{ fontSize: 12, color: '#c3c9d4', margin: '6px 0 0' }}>{k.line}</p>
      {d.review && <p style={{ fontSize: 12, margin: '6px 0 0' }}><b>Reviewed {d.review.date}, {VERDICT[d.review.verdict] || 'source unclear'}:</b> {d.review.note}
        {(d.review.sources || []).map((x: any, i: number) => /^https?:\/\//.test(x.url) &&
          <span key={i}> <a href={x.url} target="_blank" rel="noopener noreferrer nofollow" style={{ color: LINK }}>{x.title}</a></span>)}</p>}
      {['sustained', 'small'].includes(d.status) && !d.review && <p style={{ fontSize: 11, color: '#f5b83d', margin: '6px 0 0' }}>
        Automatic result, not reviewed yet. The satellite shows a change near here, not what caused it.</p>}
      {thinSeason(d) && <p style={{ fontSize: 12, color: '#f5b83d', margin: '6px 0 0' }}>
        <b>Weak evidence:</b> the “before” period has {d.season_n === 0 ? 'no' : `only ${d.season_n}`} usable {d.season} reading{d.season_n === 1 ? '' : 's'} to compare with, and
        NO₂ is often higher in winter. This may just be the season.</p>}
      {measured && (<>
        <ChangeChart d={d} />
        {d.running_before && <p style={{ fontSize: 11, color: INK2, marginTop: 4 }}>
          This campus already had power early in the satellite record (it starts August 2023), so “before” may include its own emissions. Only later increases would show.</p>}
        {d.maps && <Plume m={d.maps} />}
        <h4 style={{ fontSize: 12, fontWeight: 600, margin: '10px 0 2px' }}>What else could explain it, or hide it</h4>
        <ul style={{ fontSize: 12, paddingLeft: 16, listStyle: 'disc', color: '#c3c9d4' }}>
          {!['sustained', 'small'].includes(d.status) && d.would_alert > 0 && <li>
            A new steady source would have to add about {d.would_alert.toFixed(1)} here to set off an alert{share ? `, roughly ${share}% of the recent rise at Colossus 2` : ''}. Anything smaller could be missed.</li>}
          {d.near?.length > 0 ? <li>Power plants within 15 km: {d.near.map((p: any) => `${p.name} (${p.fuel}, ${Math.round(p.mw).toLocaleString()} MW, ${p.km} km${p.first_year >= 2024 ? `, opened ${p.first_year}` : ''})`).join('; ')}.</li>
            : <li>No registered fossil-fuel power plant of 20 MW or more within 15 km (US plants only).</li>}
          {d.campuses?.length > 0 && <li>Other tracked campuses within 15 km:{' '}
            {d.campuses.map((c: any, i: number) => <span key={c.id}>{i > 0 && ', '}{open
              ? <button onClick={() => open(c.id)} style={{ color: LINK }}>{c.name}</button> : c.name} ({c.km} km)</span>)}. Their emissions can show up here too.</li>}
          <li>Highways, industry, wildfires and seasons also change NO₂.</li>
        </ul>
        <button onClick={() => setTable(!table)} style={{ marginTop: 6, fontSize: 12, color: LINK }}>{table ? 'Hide' : 'Show'} the numbers</button>
        {table && (
          <table style={{ width: '100%', fontSize: 11, marginTop: 4 }}>
            <thead><tr style={{ color: INK2, textAlign: 'right' }}><th style={{ textAlign: 'left' }}>Two weeks</th><th>Scenes</th><th>Change</th><th>Score</th></tr></thead>
            <tbody>{[...d.windows].reverse().map((r: any) => (
              <tr key={r.start} style={{ textAlign: 'right', color: d.alerts.includes(r.start) ? k.color : r.end <= d.baseline_end ? INK3 : INK }}>
                <td style={{ textAlign: 'left' }}>{span(r.start, r.end)}{r.end <= d.baseline_end ? ' (before)' : ''}</td><td>{r.n}</td><td>{signed(r.rise)}</td><td>{signed(r.z, 1)}</td></tr>))}
            </tbody>
          </table>)}
      </>)}
      {d.watch && <WatchBox w={d.watch} />}
      {measured && <p style={{ fontSize: 11, color: INK3, marginTop: 6 }}>
        NASA TEMPO, measured at {d.at ? `the power plant (${d.at})` : 'the campus point'}: NO₂ 2–15 km downwind minus the same distance upwind, compared with this site’s own
        level before {month(d.baseline_end)}. An alert needs a score of {d.rule.z} or more in two readings in a row; a sustained rise also needs +{d.rule.rise.toFixed(1)}. It is
        not an emission rate and can’t show that a permit was broken. Simplified from <a href="https://arxiv.org/abs/2608.22153" target="_blank" rel="noopener noreferrer" style={{ color: INK2 }}>Gauld
        et al., PNAS 2026</a>. Wind: ERA5 (modified Copernicus Climate Change Service information) via Open-Meteo.com.</p>}
    </section>);
}

// ── side panel ────────────────────────────────────────────────────────────────

/** One control for the map layer and the ranked list. `win` null = overall result, else a window's index. */
export function No2Panel({ data, err, win, setWin, open, onClose, sel }: {
  data: any; err?: string; win: number | null; setWin: (w: number | null) => void; open: (id: string) => void; onClose: () => void; sel?: string | null }) {
  const [play, setPlay] = useState(false);
  const [q, setQ] = useState('');
  const n = data?.windows?.length || 0;
  useEffect(() => {
    if (!play || win == null) return;
    if (win >= n - 1) { setPlay(false); return; }
    const t = window.setTimeout(() => setWin(win + 1), 450);
    return () => window.clearTimeout(t);
  }, [play, win, n]);
  const groups = useMemo(() => {
    const s = q.trim().toLowerCase();
    const hit = (data?.sites || []).filter((x: any) => !s || `${x.name} ${x.operator || ''}`.toLowerCase().includes(s));
    return ORDER.map((k) => [k, hit.filter((x: any) => shown(x) === k).sort((a: any, b: any) => (b.peak?.rise ?? -99) - (a.peak?.rise ?? -99))] as [string, any[]])
      .filter(([, v]) => v.length);
  }, [data, q]);
  const c = data?.controls;
  const chip = (on: boolean) => ({ padding: '3px 10px', borderRadius: 12, fontSize: 12, border: `1px solid ${GRID}`, background: on ? '#3987e5' : 'transparent', color: on ? '#fff' : INK }) as const;
  return (
    <aside aria-label="NO2 change" style={{ position: 'absolute', top: 0, left: 0, bottom: 0, width: 400, maxWidth: '100%', overflowY: 'auto', zIndex: 12,
                    background: 'rgba(12,14,20,0.98)', borderRight: `1px solid ${GRID}`, color: INK, padding: 16 }}>
      <button onClick={onClose} style={{ float: 'right', color: INK2 }} aria-label="Close">✕</button>
      <h2 style={{ fontSize: 18, fontWeight: 700 }}>NO₂ change at each campus</h2>
      <p style={{ fontSize: 12, color: INK2, margin: '4px 0 10px' }}>
        Burning gas makes NO₂. Every two weeks, NASA’s TEMPO satellite shows whether the air downwind of a campus holds more of it than before. A big, lasting
        rise is a reason to look closer. It isn’t proof of who caused it, or that a rule was broken.</p>
      {err && <p style={{ fontSize: 12, color: '#ff7a59' }}>{err}</p>}
      {!data && !err && <p style={{ color: INK2 }}>Loading…</p>}
      {data && !data.configured && <p style={{ fontSize: 12, color: INK2 }}>No data yet. In the local app this needs a free NASA Earthdata token (EARTHDATA_TOKEN).</p>}
      {data?.configured && (<>
        <div style={{ display: 'flex', gap: 6 }} role="group" aria-label="What the map shows">
          <button aria-pressed={win == null} onClick={() => { setPlay(false); setWin(null); }} style={chip(win == null)}>Overall result</button>
          <button aria-pressed={win != null} onClick={() => { if (win == null) setWin(n - 1); }} style={chip(win != null)}>Through time</button>
        </div>
        {win != null && data.windows[win] && (
          <div style={{ marginTop: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <button onClick={() => { if (!play && win >= n - 1) setWin(0); setPlay(!play); }} aria-label={play ? 'Pause' : 'Play'}
                style={{ width: 28, height: 24, borderRadius: 4, border: `1px solid ${GRID}`, background: '#151924' }}>{play ? '❚❚' : '▶'}</button>
              <input type="range" min={0} max={n - 1} value={win} aria-label="Two-week window" aria-valuetext={span(data.windows[win][0], data.windows[win][1])}
                onChange={(e) => { setPlay(false); setWin(Number(e.target.value)); }} style={{ flex: 1 }} />
            </div>
            <div style={{ fontSize: 12, marginTop: 2 }}>{span(data.windows[win][0], data.windows[win][1])}</div>
            <div style={{ fontSize: 11, color: INK2, marginTop: 4 }}>
              <span style={{ color: UP }}>●</span> above its earlier level · <span style={{ color: FLAT }}>●</span> about the same · <span style={{ color: DOWN }}>●</span> below.
              Bigger ring = bigger change; faint = too cloudy. Single readings jump around, so look for ones that last.</div>
          </div>)}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter campuses" aria-label="Filter campuses"
          style={{ width: '100%', marginTop: 12, padding: '6px 8px', borderRadius: 6, background: '#151924', border: `1px solid ${GRID}`, fontSize: 13 }} />
        {!groups.length && <p style={{ fontSize: 12, color: INK2, marginTop: 8 }}>No campus matches.</p>}
        {groups.map(([k, rows]) => (
          <details key={`${k}-${!!q}`} open={!!q || ['sustained', 'small'].includes(k)} style={{ marginTop: 10 }}>
            <summary style={{ cursor: 'pointer', fontSize: 13 }}><span style={{ color: kind(k).color }}>{kind(k).icon}</span> <b>{kind(k).label}</b> <span style={{ color: INK2 }}>{rows.length}</span></summary>
            <p style={{ fontSize: 11, color: INK3, margin: '2px 0 4px' }}>{kind(k).line}</p>
            {rows.map((s: any) => (
              <button key={s.id} onClick={() => open(s.id)} style={{ display: 'flex', width: '100%', alignItems: 'center', gap: 8, textAlign: 'left', padding: '5px 6px',
                borderTop: `1px solid #1c212c`, background: sel === s.id ? '#1e2533' : undefined }}>
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span style={{ display: 'block', fontSize: 12, fontWeight: 600 }}>{s.name}</span>
                  <span style={{ display: 'block', fontSize: 11, color: INK2 }}>
                    {win != null ? `${signed(s.rise[win])} in this window`
                      : s.onset ? `from ${month(s.onset)}, ${s.ongoing ? 'still up' : 'since eased'} · peak ${signed(s.peak?.rise, 1)}${thinSeason(s) ? ' · weak: may be seasonal' : ''}`
                      : s.peak ? `peak ${signed(s.peak.rise, 1)} (${month(s.peak.start)})` : s.operator || ''}
                    {s.tier && TIER[s.tier] && <> · <span style={{ color: TIER[s.tier].color }}>gas watch: {TIER[s.tier].label.toLowerCase()}</span></>}
                  </span>
                </span>
                {s.peak && <Spark v={s.rise} status={shown(s)} />}
              </button>))}
          </details>))}
        {c?.points > 0 && <p style={{ fontSize: 12, color: '#c3c9d4', marginTop: 12 }}>
          <b>How often is it a false alarm?</b> We ran the same test at {c.points} places with no campus or fossil power plant within 15 km. {c.sustained} showed a
          sustained rise and {c.small} a small one; {c.single} had one high reading. Those places are mostly open country. Many campuses sit near cities, roads or
          power plants, so expect more false alarms there than this suggests.</p>}
        <p style={{ fontSize: 11, color: INK3, marginTop: 8 }}>
          Numbers are changes in NO₂ downwind minus upwind, in 10¹⁵ molecules/cm², from each campus’s own level before February 2025 (or before it had power, if
          that was earlier). North America only. Campuses close together share one measurement. NASA TEMPO L3 V04; ERA5 wind via Open-Meteo.com.</p>
      </>)}
    </aside>);
}
