// The economics page: draws data.json (made by scripts/economics.py) with plain SVG, no libraries.
// Values from data.json go in with textContent only; links only when they start with https:// or http://.
// Hand-written: the KPI context strings below, the headings and notes in index.html, and the lead and lag wording
// in scripts/economics.py. Check them against the new figures whenever data.json is rebuilt.
(function () {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg';
  const C = ['--s1', '--s2', '--s3', '--s4', '--s5', '--s6', '--s7'].map((v) => `var(${v})`);
  const ORDER = ['capex', 'gw_added', 'users', 'price', 'energy', 'revenue', 'tokens'];
  const NAME = { capex: 'Capex (Big 5, per quarter)', gw_added: 'GW added (Epoch campuses, past 12 months)', users: 'Active users (ChatGPT weekly)',
    price: 'Price per token (GPT-4 level)', energy: 'Energy per median query', revenue: 'AI lab revenue (OpenAI + Anthropic)', tokens: 'Tokens served (Google, context)' };
  const SHORT = { capex: 'Capex', gw_added: 'GW added, 12 mo', users: 'ChatGPT users', price: 'Price, GPT-4 level', energy: 'Energy per query', revenue: 'AI lab revenue', tokens: 'Tokens served' };
  const UNIT = { capex: '$B/qtr', gw_added: 'GW/yr', users: 'M weekly', price: '$/M tokens', energy: 'Wh', revenue: '$B/yr', tokens: 'T/month' };
  const CASE = { low: 'Low', base: 'Middle', high: 'High', actual: 'Reported', labs: 'OpenAI + Anthropic', anthropic: 'Anthropic' };
  const color = (m) => C[ORDER.indexOf(m) % C.length];
  const day = (s) => new Date(s + 'T00:00:00Z');
  const $ = (id) => document.getElementById(id);

  // number formats
  const comma = (v, d = 0) => (+v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  const sig = (v) => { v = +v; return v >= 100 ? comma(v) : v >= 10 ? comma(v, 1) : v >= 1 ? comma(v, 2) : String(+v.toPrecision(3)); };
  const ymd = (d) => d.toISOString().slice(0, 10);
  const mon = (d) => d.toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });

  function h(tag, props, text) {
    const e = document.createElement(tag);
    if (props) for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    return e;
  }
  function s(tag, props, text) {
    const e = document.createElementNS(NS, tag);
    if (props) for (const [k, v] of Object.entries(props)) if (v != null) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    return e;
  }
  function link(text, url) {
    if (/^https?:\/\//.test(url || '')) { const a = h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, text); return a; }
    return document.createTextNode(text || '');
  }
  function linear(d0, d1, r0, r1) { const f = (v) => r0 + (v - d0) / (d1 - d0 || 1) * (r1 - r0); f.inv = (p) => d0 + (p - r0) / (r1 - r0) * (d1 - d0); return f; }
  function logScale(d0, d1, r0, r1) { const l = linear(Math.log(d0), Math.log(d1), r0, r1); const f = (v) => l(Math.log(v)); return f; }
  function niceMax(v) { const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p; return 10 * p; }
  function textWidth(svg, str) { const t = s('text', {}, str); svg.appendChild(t); const w = t.getComputedTextLength ? t.getComputedTextLength() : str.length * 7; t.remove(); return w || str.length * 7; }

  // A line chart on a time axis. series: [{key, label, color, pts: [{d, v, kind}], dash?}]
  function lineChart(box, o) {
    box.replaceChildren();
    const W = box.clientWidth || 720, H = o.h || (W < 560 ? 300 : 380);
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', 'aria-label': o.aria });
    box.appendChild(svg);
    const vals = o.series.flatMap((x) => x.pts.map((p) => p.v)).filter((v) => v > 0);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    let ticks;
    if (o.log) { lo /= 1.4; hi *= 1.4; ticks = [0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000, 3000, 10000, 30000].filter((t) => t >= lo && t <= hi); }
    else { lo = 0; hi = niceMax(hi * 1.1); ticks = [0, 1, 2, 3, 4].map((i) => hi * i / 4); }
    const yfmt = o.yfmt || ((t) => comma(t, t < 1 ? 1 : 0));
    const left = Math.ceil(Math.max(...ticks.map((t) => textWidth(svg, yfmt(t))))) + 10;
    const m = { t: o.top || 16, r: o.right || 16, b: 26, l: left };
    const [x0, x1] = o.x || [Math.min(...o.series.flatMap((x) => x.pts.map((p) => +p.d))), Math.max(...o.series.flatMap((x) => x.pts.map((p) => +p.d)))];
    const x = linear(+x0, +x1, m.l, W - m.r);
    const y = o.log ? logScale(lo, hi, H - m.b, m.t) : linear(lo, hi, H - m.b, m.t);
    ticks.forEach((t) => { svg.appendChild(s('line', { class: 'grid', x1: m.l, x2: W - m.r, y1: y(t), y2: y(t) })); svg.appendChild(s('text', { x: m.l - 6, y: y(t) + 4, 'text-anchor': 'end' }, yfmt(t))); });
    svg.appendChild(s('line', { class: 'axis', x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    for (let yr = new Date(x0).getUTCFullYear() + 1; yr <= new Date(x1).getUTCFullYear(); yr++) {
      const px = x(Date.UTC(yr, 0, 1)); svg.appendChild(s('line', { class: 'axis', x1: px, x2: px, y1: H - m.b, y2: H - m.b + 4 }));
      svg.appendChild(s('text', { x: px, y: H - 8, 'text-anchor': 'middle' }, String(yr)));
    }
    (o.refs || []).forEach((r) => { const px = x(+r.d); svg.appendChild(s('line', { class: 'ref', x1: px, x2: px, y1: m.t, y2: H - m.b })); svg.appendChild(s('text', { x: px + 4, y: m.t + 10 }, r.t)); });
    if (o.bracket) { const a = x(+o.bracket.a), b = x(+o.bracket.b), yb = m.t - 14; svg.appendChild(s('path', { class: 'ref', d: `M${a},${yb + 6}V${yb}H${b}V${yb + 6}` })); svg.appendChild(s('text', { x: (a + b) / 2, y: yb - 4, 'text-anchor': 'middle' }, o.bracket.t)); }
    if (o.band) { const [L, U] = o.band; const d = 'M' + U.map((p) => `${x(+p.d)},${y(p.v)}`).join('L') + 'L' + L.slice().reverse().map((p) => `${x(+p.d)},${y(p.v)}`).join('L') + 'Z'; svg.appendChild(s('path', { d, fill: o.bandColor, 'fill-opacity': 0.13 })); }
    o.series.forEach((sr) => {
      const pts = sr.pts.filter((p) => p.v > 0).sort((a, b) => a.d - b.d);
      for (let i = 0; i < pts.length - 1; i++) {
        const est = sr.dash || ['estimate', 'scope change'].includes(pts[i].kind) || ['estimate', 'scope change'].includes(pts[i + 1].kind);
        svg.appendChild(s('path', { class: `line m-${sr.key}`, style: `stroke:${sr.color}`, 'stroke-dasharray': est ? '2 4' : null, d: `M${x(+pts[i].d)},${y(pts[i].v)}L${x(+pts[i + 1].d)},${y(pts[i + 1].v)}` }));
      }
      (sr.dots || []).filter((p) => p.v > 0).forEach((p) => {
        const solid = p.kind === 'reported' || p.kind === 'to date' || p.kind === 'actual';
        svg.appendChild(s('circle', { class: `dot m-${sr.key}`, r: 4, cx: x(+p.d), cy: y(p.v), style: solid ? `fill:${sr.color}` : `fill:var(--bg);stroke:${sr.color}` }));
      });
      if (sr.end && pts.length) { const e = pts[pts.length - 1]; svg.appendChild(s('text', { class: 'ink', x: x(+e.d) + 6, y: y(e.v) + 4 }, sr.end(e))); }
    });
    if (o.tip) {
      const tip = h('div', { class: 'tip' }); tip.hidden = true; box.appendChild(tip);
      const cross = s('line', { class: 'ref', y1: m.t, y2: H - m.b, opacity: 0 }); svg.appendChild(cross);
      const hit = s('rect', { x: m.l, y: m.t, width: Math.max(0, W - m.l - m.r), height: H - m.t - m.b, fill: 'transparent' }); svg.appendChild(hit);
      const stops = o.tipStops;
      const move = (ev) => {
        const r = svg.getBoundingClientRect(); const px = (ev.clientX - r.left) * (W / (r.width || W)); const t = x.inv(px);
        const st = stops.reduce((b, c) => Math.abs(c - t) < Math.abs(b - t) ? c : b, stops[0]);
        cross.setAttribute('x1', x(st)); cross.setAttribute('x2', x(st)); cross.setAttribute('opacity', 1);
        tip.replaceChildren(); o.tip(st).forEach((row, i) => {
          if (i === 0) { tip.appendChild(h('div', { class: 'h' }, row)); return; }
          const d = h('div', { class: row[2] ? 'r k' : 'r' }); const a = h('span'); if (row[3]) { const dot = h('i'); dot.style.background = row[3]; a.appendChild(dot); }
          a.appendChild(document.createTextNode(row[0])); d.append(a, h('span', null, row[1])); tip.appendChild(d);
        });
        tip.hidden = false; const tw = tip.offsetWidth; let lx = x(st) / (W / (r.width || W)) + 12; if (lx + tw > r.width) lx = lx - tw - 24; tip.style.left = Math.max(0, lx) + 'px'; tip.style.top = '8px';
      };
      hit.addEventListener('pointermove', move); hit.addEventListener('pointerleave', () => { tip.hidden = true; cross.setAttribute('opacity', 0); });
    }
    return svg;
  }

  function barChart(box, o) {
    box.replaceChildren();
    const W = box.clientWidth || 720, H = o.h || 240, m = { t: 22, r: 10, b: o.xlabel ? 38 : 26, l: 36 };
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', 'aria-label': o.aria }); box.appendChild(svg);
    const hi = niceMax(Math.max(...o.groups.flatMap((g) => g.vals.map((v) => v.v))) * 1.12);
    const y = linear(0, hi, H - m.b, m.t);
    [0, 1, 2, 3, 4].forEach((i) => { const t = hi * i / 4; svg.appendChild(s('line', { class: 'grid', x1: m.l, x2: W - m.r, y1: y(t), y2: y(t) })); svg.appendChild(s('text', { x: m.l - 6, y: y(t) + 4, 'text-anchor': 'end' }, comma(t, t % 1 ? 1 : 0))); });
    const gw = (W - m.l - m.r) / o.groups.length, pad = gw * (o.gap ?? 0.25), n = o.groups[0].vals.length, bw = (gw - pad) / n;
    o.groups.forEach((g, i) => {
      g.vals.forEach((v, j) => {
        const bx = m.l + i * gw + pad / 2 + j * bw + 1, w = bw - 2, y0 = y(0), y1 = y(v.v), r = Math.min(4, w / 2, y0 - y1);
        if (v.v > 0) svg.appendChild(s('path', { style: `fill:${v.color}`, d: `M${bx},${y0}V${y1 + r}Q${bx},${y1} ${bx + r},${y1}H${bx + w - r}Q${bx + w},${y1} ${bx + w},${y1 + r}V${y0}Z` }));
        if (o.valueLabels && v.v > 0) svg.appendChild(s('text', { class: 'ink', x: bx + w / 2, y: y1 - 4, 'text-anchor': 'middle' }, o.valueLabels(v.v)));
      });
      svg.appendChild(s('text', { x: m.l + i * gw + gw / 2, y: H - (o.xlabel ? 22 : 8), 'text-anchor': 'middle' }, g.label));
    });
    if (o.xlabel) svg.appendChild(s('text', { x: (m.l + W - m.r) / 2, y: H - 4, 'text-anchor': 'middle' }, o.xlabel));
    if (o.legend) { let off = m.l + 4; o.legend.forEach(([label, c]) => { svg.appendChild(s('rect', { x: off, y: 4, width: 10, height: 10, rx: 2, style: `fill:${c}` })); const t = s('text', { class: 'ink', x: off + 14, y: 13 }, label); svg.appendChild(t); off += 14 + textWidth(svg, label) + 16; }); }
    if (o.ref) { const px = m.l + (o.ref.v / o.ref.max) * (W - m.l - m.r); svg.appendChild(s('line', { class: 'ref', x1: px, x2: px, y1: m.t, y2: H - m.b })); svg.appendChild(s('text', { class: 'ink', x: px + 4, y: m.t + 4 }, o.ref.t)); }
  }

  function table(body, rows, cols) {
    body.replaceChildren();
    rows.forEach((r) => {
      const tr = h('tr');
      cols.forEach(([k, f, cls]) => {
        const td = h('td', cls ? { class: cls } : null);
        if (k === 'source') td.appendChild(link(r.source, r.url)); else td.textContent = f ? f(r[k], r) : (r[k] ?? '');
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
  }
  function cards(box, items) {
    box.replaceChildren();
    items.forEach(([lab, num, ctx]) => { const c = h('div', { class: 'card' }); c.append(h('div', { class: 'lab' }, lab), h('div', { class: 'num' }, num), h('div', { class: 'ctx' }, ctx)); box.appendChild(c); });
  }

  function draw(D) {
    const obs = D.observations;
    const ob = (m, d) => obs.find((r) => r.measure === m && r.date === d);
    const num = (r) => (r ? +r.value : NaN);
    $('built').textContent = D.built;
    const ratio = D.ratio, median = D.buildtimes.map((r) => +r.months).sort((a, b) => a - b);
    const mid = median.length >> 1, med = median.length % 2 ? median[mid] : (median[mid - 1] + median[mid]) / 2;
    cards($('kpis'), [
      ['Big 5 capex, Q3 2026', '$' + comma(num(ob('capex', '2026-09-30')), 1) + 'B', 'per quarter, from SEC filings'],
      ['AI campus power online', comma(num(ob('gw_online', D.built)), 2) + ' GW', 'Epoch-tracked frontier campuses'],
      ['Weekly users, OpenAI products', comma(num(ob('users', '2026-09-30'))) + 'M', 'Sep 2026; ChatGPT alone 900M in Feb'],
      ['Price at GPT-4 level', '$' + num(ob('price', '2025-02-05')), 'per million tokens, Feb 2025; $37.50 in Mar 2023'],
      ['Energy per median query', num(ob('energy', '2026-07-31')) + ' Wh', 'OpenAI, Jul 2026; average 2.9 Wh'],
      ['Capex per lab revenue dollar', comma(+ratio[0].ratio, 1) + ' → ' + comma(+ratio[ratio.length - 1].ratio, 1), ratio[0].quarter + ' to ' + ratio[ratio.length - 1].quarter],
    ]);

    // main chart
    const idx = D.index.map((r) => ({ ...r, d: day(r.date), v: +r.index }));
    const pts = D.points.map((r) => ({ ...r, d: day(r.date), v: +r.index }));
    const x0 = day('2022-10-01'), x1 = day('2027-01-01');
    const series = ORDER.map((m) => ({ key: m, label: SHORT[m], color: color(m), pts: idx.filter((r) => r.measure === m), dots: pts.filter((r) => r.measure === m && r.d >= x0) }));
    const picks = new Set(); let hover = null;
    const box = $('main-chart');
    const apply = () => {
      const on = new Set(picks); if (hover) on.add(hover);
      box.classList.toggle('hl', on.size > 0);
      box.querySelectorAll('.line, .dot').forEach((e) => { const m = [...e.classList].find((c) => c.startsWith('m-')); e.classList.toggle('on', on.has(m && m.slice(2))); });
    };
    const leg = $('legend'); leg.replaceChildren();
    ORDER.forEach((m) => {
      const b = h('button', { type: 'button', 'aria-pressed': 'false' }); const sw = h('span', { class: 'sw' }); sw.style.background = color(m); b.append(sw, document.createTextNode(NAME[m]));
      b.addEventListener('pointerenter', (e) => { if (e.pointerType === 'mouse') { hover = m; apply(); } });
      b.addEventListener('pointerleave', () => { hover = null; apply(); });
      b.addEventListener('focus', () => { if (b.matches(':focus-visible')) { hover = m; apply(); } });
      b.addEventListener('blur', () => { hover = null; apply(); });
      b.addEventListener('click', () => { picks.has(m) ? picks.delete(m) : picks.add(m); b.setAttribute('aria-pressed', String(picks.has(m))); apply(); });
      leg.appendChild(b);
    });
    const quarters = [...new Set(idx.map((r) => +r.d))].sort((a, b) => a - b);
    const drawMain = () => {
      lineChart(box, {
        series, log: true, x: [x0, x1], top: 34,
        aria: 'Indexed lines, 2024 Q4 equals 100, log scale, late 2022 to 2026: capex, GW added, users, lab revenue and tokens rise; price per token and energy per query fall.',
        refs: [{ d: day('2022-11-30'), t: 'ChatGPT launch' }, { d: day('2023-09-30'), t: 'Capex turns up' }],
        bracket: { a: day('2023-09-30'), b: new Date(+day('2023-09-30') + med * 30.44 * 864e5), t: `median ${Math.round(med)} months to first power` },
        tipStops: quarters,
        tip: (st) => {
          const rs = idx.filter((r) => +r.d === st); const rows = [rs[0].quarter + ' (' + ymd(new Date(st)) + ')'];
          ORDER.forEach((m) => { const r = rs.find((z) => z.measure === m); if (r) rows.push([SHORT[m], sig(r.value) + ' ' + UNIT[m] + ' · ' + comma(r.index) + (r.kind !== 'reported' ? (r.kind === 'estimate' ? ' est.' : r.kind === 'interpolated' ? ' interp.' : ' ' + r.kind) : ''), false, color(m)]); });
          rows.push(['value · index (2024 Q4 = 100)', '', true]); return rows;
        },
      });
      apply();
    };

    const drawRatio = () => {
      const rs = ratio.map((r) => ({ ...r, d: day(r.date), v: +r.ratio, kind: 'reported' }));
      lineChart($('ratio-chart'), {
        h: 240, right: 110, series: [{ key: 'ratio', color: C[0], pts: rs, dots: rs, end: (e) => comma(e.v, 1) + '× in ' + e.quarter }],
        aria: 'Big 5 trailing capex per dollar of AI lab annualized revenue, falling from about 34 at end of 2024 to about 5.5 in Q3 2026.',
        tipStops: rs.map((r) => +r.d),
        tip: (st) => { const r = rs.find((z) => +z.d === st); return [r.quarter, ['12-month capex', '$' + comma(r.ttm_capex_bn) + 'B'], ['Lab revenue, annualized', '$' + comma(r.lab_revenue_bn, 1) + 'B'], ['Capex per revenue dollar', comma(r.v, 1)]]; },
      });
    };

    table($('leadlag-body'), D.leadlag, [['leads'], ['lags'], ['gap'], ['strength'], ['evidence']]);

    const drawBuild = () => {
      const bins = []; for (let b = 0; b < 66; b += 6) bins.push({ label: `${b}–${b + 6}`, vals: [{ v: D.buildtimes.filter((r) => +r.months >= b && +r.months < b + 6).length, color: C[0] }] });
      barChart($('build-chart'), { groups: bins, gap: 0.1, xlabel: 'months from first construction to first power (campuses per bar)', valueLabels: (v) => String(v),
        aria: 'Histogram of months from construction start to first power for 80 AI campuses; most took 18 to 36 months.',
        ref: { v: med, max: 66, t: `median ${comma(med, 1)}` } });
    };

    // Anthropic
    const A = D.anthropic, af = (item, when) => A.find((r) => r.item === item && r.when === when);
    const halves = D.anthropic_halves;
    cards($('ant-kpis'), [
      ['Annualized revenue, Oct 31, 2026', '$' + af('Annualized run rate', '2026-10-31').value + 'B', 'about $9B at end of 2025'],
      ['Revenue, first half of 2026', '$' + comma(+af('Revenue, first half', 'H1 2026').value, 1) + 'B', 'vs $1.16B in H1 2025'],
      ['Compute expense, share of revenue', halves[halves.length - 1].compute_share + '%', 'H1 2026, down from 201% in H1 2025'],
      ['Compute commitments, end 2025', '$' + af('Lease and commercial obligations', '2025-12-31').value + 'B', 'minimum payments in the S-1; later reports $518B to $895B'],
      ['Customers over $100K a year', comma(+af('Customers over $100K a year', '2026-09-30').value), 'Sep 30, 2026, from about 950 a year earlier'],
      ['Capacity expected, end 2026', af('Compute capacity expected', '2026-12-31').value + '+ GW', 'press reports; about 1.4 GW at end of 2025'],
    ]);
    const aq = D.anthropic_quarterly.map((r) => ({ ...r, d: day(r.date) }));
    const b0 = aq[0];
    const drawAnt = () => {
      const gw = aq.map((r) => ({ d: r.d, v: 100 * r.gw_all / b0.gw_all, kind: 'reported' }));
      const rr = aq.filter((r) => r.run_rate_bn).map((r) => ({ d: r.d, v: 100 * r.run_rate_bn / b0.run_rate_bn, kind: r.rr_kind }));
      lineChart($('ant-chart'), {
        h: 260, right: 70, log: true,
        series: [{ key: 'gw', color: C[1], pts: gw, dots: gw, end: () => 'GW' }, { key: 'rev', color: C[5], pts: rr, dots: rr, end: () => 'Revenue' }],
        aria: 'Indexed to end of 2024: Anthropic campus power rose about 20 times and annualized revenue about 75 times, power first in 2025 and revenue faster in 2026.',
        tipStops: aq.map((r) => +r.d),
        tip: (st) => { const r = aq.find((z) => +z.d === st); return [r.quarter, ['Power, Epoch campuses', comma(r.gw_all, 2) + ' GW'], ['Annualized revenue', r.run_rate_bn ? '$' + comma(r.run_rate_bn, 1) + 'B' : 'not yet'], ['Revenue per GW', r.rev_per_gw ? '$' + comma(r.rev_per_gw, 1) + 'B' : '—']]; },
      });
      barChart($('ant-halves'), {
        groups: halves.map((r) => ({ label: r.period, vals: [{ v: +r.revenue_bn, color: C[5] }, { v: +r.compute_bn, color: C[1] }] })),
        legend: [['Revenue', C[5]], ['Compute expense', C[1]]], valueLabels: (v) => comma(v, 1),
        aria: 'Grouped bars: Anthropic revenue and compute expense by period; compute was larger than revenue until 2025 and about half of revenue in H1 2026.',
      });
    };
    const antTable = () => { const want = $('ant-pick').value; table($('ant-body'), A.filter((r) => !want || r.category === want), [['category'], ['item'], ['when'], ['value', null, 'n'], ['unit'], ['kind'], ['note'], ['source']]); };
    $('ant-pick').addEventListener('change', antTable); antTable();

    // Forecast
    const F = D.forecast, f28 = (v, c) => F.find((r) => r.view === v && r.scenario === c && r.quarter === '2028 Q4');
    const p = $('fc-words'); p.replaceChildren();
    p.append(`In the middle case, OpenAI plus Anthropic revenue reaches about $${comma(+f28('labs', 'base').revenue_bn)}B a year by the end of 2028, within $${comma(+f28('labs', 'low').revenue_bn)}B to $${comma(+f28('labs', 'high').revenue_bn)}B. Anthropic alone reaches about $${comma(+f28('anthropic', 'base').revenue_bn)}B, within $${comma(+f28('anthropic', 'low').revenue_bn)}B to $${comma(+f28('anthropic', 'high').revenue_bn)}B. The trend in revenue per GW moves the answer far more than delivery or lag.`);
    table($('assume-body'), D.assumptions, [['scenario', (v) => CASE[v]], ['tokens_per_gw_gain_pct_yr', (v) => '+' + v, 'n'], ['price_per_token_change_pct_yr', null, 'n'], ['revenue_per_gw_change_pct_yr', (v) => (+v > 0 ? '+' : '') + v, 'n'], ['planned_power_on_time_pct', null, 'n'], ['lag_quarters', null, 'n']]);
    table($('sens-body'), D.sensitivity, [['view', (v) => CASE[v]], ['assumption'], ['low_bn', (v) => comma(v), 'n'], ['base_bn', (v) => comma(v), 'n'], ['high_bn', (v) => comma(v), 'n'], ['spread_bn', (v) => comma(v), 'n']]);
    const drawFc = (id, view) => {
      const rs = F.filter((r) => r.view === view).map((r) => ({ ...r, d: day(r.date), v: +r.revenue_bn }));
      const act = rs.filter((r) => r.scenario === 'actual'), last = act[act.length - 1];
      const sc = (k) => [last].concat(rs.filter((r) => r.scenario === k));
      const ser = [{ key: 'act', color: 'var(--ink)', pts: act.map((r) => ({ ...r, kind: 'actual' })), dots: act.map((r) => ({ ...r, kind: 'actual' })) }].concat(
        ['low', 'base', 'high'].map((k) => ({ key: k, color: C[5], dash: k !== 'base', pts: sc(k), end: (e) => CASE[k] + ' $' + comma(e.v) + 'B' })));
      lineChart($(id), {
        h: 280, right: 110, log: true, x: [day('2024-10-01'), day('2029-01-15')], yfmt: (t) => '$' + comma(t) + 'B',
        series: ser, band: [sc('low'), sc('high')], bandColor: C[5], refs: [{ d: last.d, t: 'scenarios →' }],
        aria: 'Annualized revenue, reported to Q3 2026 then low, middle and high scenarios to end of 2028, log scale.',
        tipStops: [...new Set(rs.map((r) => +r.d))].sort((a, b) => a - b),
        tip: (st) => { const q = rs.filter((r) => +r.d === st); const rows = [q[0].quarter + ', power ' + comma(+q[0].gw, 1) + ' GW']; ['actual', 'low', 'base', 'high'].forEach((k) => { const r = q.find((z) => z.scenario === k); if (r) rows.push([CASE[k], '$' + comma(r.v) + 'B a year']); }); return rows; },
      });
    };

    // Implied arithmetic
    const sh = (item) => D.shares.find((r) => r.item === item);
    $('dil').textContent = comma(+sh('Diluted shares used here').value, 3);
    $('cashps').textContent = comma(+sh('Net cash per diluted share').value);
    const xs = ['x5', 'x10', 'x15', 'x20', 'x30', 'x40'];
    table($('implied-body'), D.implied, [['quarter'], ['scenario', (v) => CASE[v]], ['revenue_bn', (v) => comma(v), 'n']].concat(xs.map((k) => [k, (v) => comma(v), 'n'])));
    table($('shares-body'), D.shares, [['item'], ['value', null, 'n'], ['unit'], ['note'], ['source']]);

    // All figures
    const pick = $('measure-pick'), seen = [];
    obs.forEach((r) => { if (!seen.includes(r.measure)) { seen.push(r.measure); pick.appendChild(h('option', { value: r.measure }, r.series)); } });
    const obsTable = () => table($('obs-body'), obs.filter((r) => !pick.value || r.measure === pick.value), [['series'], ['date'], ['value', null, 'n'], ['unit'], ['kind'], ['note'], ['source']]);
    pick.addEventListener('change', obsTable); obsTable();

    const redraw = () => { drawMain(); drawRatio(); drawBuild(); drawAnt(); drawFc('fc-labs', 'labs'); drawFc('fc-anth', 'anthropic'); };
    redraw();
    let w = window.innerWidth, t = null;
    window.addEventListener('resize', () => { if (window.innerWidth === w) return; w = window.innerWidth; clearTimeout(t); t = setTimeout(redraw, 150); });
  }

  fetch('data.json').then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(draw).catch(() => {
    const p = h('p', { class: 'err' }, 'The data for this page failed to load.'); document.querySelector('main').insertBefore(p, document.getElementById('kpis'));
  });
})();
