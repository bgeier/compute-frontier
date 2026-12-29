"""Builds the data for site/public/economics/: the five-measure comparison: observations, a quarterly index (2024 Q4 = 100) and campus build times.
Inputs: SEC capex and Epoch campus timelines from the compute-frontier data branch (fetched 2026-12-28),
plus dated figures from company disclosures and Epoch AI, each with its source."""
import argparse, json, math, csv, statistics as st
from datetime import date, timedelta
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument('--cache', required=True, help="the data branch's cache/ folder (scalers/sec-*.json and epoch.json)")
ap.add_argument('--out', default='site/public/economics', help='where data.json and the CSVs go')
ap.add_argument('--today', default='2026-12-28', help='the date of the cache; later Epoch dates count as plans')
args = ap.parse_args()
CACHE, OUT = Path(args.cache), Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
D = date.fromisoformat
TODAY = args.today
SEC = ('SEC filings, cash capex (Compute Frontier data branch)', 'https://github.com/bgeier/compute-frontier/tree/data/cache/scalers')
EPOCH = ('Epoch AI Frontier Data Centers, campus timelines (Compute Frontier data branch)', 'https://github.com/bgeier/compute-frontier/blob/data/cache/epoch.json')
SEL = ('Search Engine Land, ChatGPT statistics (compiles OpenAI statements)', 'https://searchengineland.com/guide/chatgpt-stats')
TC900 = ('TechCrunch, ChatGPT reaches 900M weekly active users (Feb 27, 2026)', 'https://techcrunch.com/2026/02/27/chatgpt-reaches-900m-weekly-active-users')
TNW = ('The Next Web, citing The Information: ChatGPT nears 1B weekly users (Jul 2026)', 'https://thenextweb.com/news/chatgpt-1-billion-weekly-active-users-openai-target')
PRINT = ('ThePrint, OpenAI public benefit report: 1.2B weekly users of OpenAI products (Dec 2026)', 'https://theprint.in/tech/chatgpt-has-1-2-billion-users-worldwide-largest-number-of-weekly-users-in-india-reveals-openai/3132818/')
DIGIT = ('Digit, Sundar Pichai at Google I/O 2026', 'https://www.digit.in/features/general/google-io-2026-sundar-pichai-gave-numbers-to-explain-rapid-ai-adoption.html')
G325 = ('Alphabet Q3 2025 CEO remarks', 'https://blog.google/company-news/inside-google/message-ceo/alphabet-earnings-q3-2025/')
TR = ('TechRepublic, Alphabet Q2 2026 earnings', 'https://www.techrepublic.com/article/news-google-gemini-950-million-monthly-users-alphabet-earnings/')
G1B = ('Google, Gemini app passes 1 billion monthly users (Aug 11, 2026)', 'https://blog.google/innovation-and-ai/products/gemini-app/one-billion-monthly-users/')
G326 = ('Alphabet Q3 2026 CEO remarks', 'https://blog.google/company-news/inside-google/message-ceo/alphabet-earnings-q3-2026/')
TUN = ('Tomasz Tunguz, The trillion-token race (cites Alphabet Q2 2025 letter)', 'https://www.tomtunguz.com/trillion-token-race/index.md')
TUN4 = ('Tomasz Tunguz, Google Q4 2025 earnings', 'https://www.tomtunguz.com/google-earnings-q4-2025/index.md')
EPP = ('Epoch AI, LLM inference prices have fallen rapidly but unequally (Mar 2025)', 'https://epoch.ai/data-insights/ai-inference-price-trends')
EPT = ('Epoch AI, The plunging price of thought (Sep 2026)', 'https://epoch.ai/publications/the-plunging-price-of-thought')
CNBC = ('CNBC, GPT-4 Turbo launch pricing (Nov 6, 2023)', 'https://www.cnbc.com/2023/11/06/openai-announces-more-powerful-gpt-4-turbo-and-cuts-prices.html')
SW = ('Simon Willison, GPT-4o launch pricing (May 13, 2024)', 'https://simonwillison.net/2024/May/13/gpt-4o')
DS = ('DeepSeek, DeepSeek-V3 release and pricing (Dec 26, 2024)', 'https://deepseek.com/en/news/deepseek-v3/')
TC5 = ('TechCrunch, GPT-5 API pricing (Aug 8, 2025)', 'https://techcrunch.com/2025/08/08/openai-priced-gpt-5-so-low-it-may-spark-a-price-war')
OAP = ('OpenAI API pricing page, read Dec 2026', 'https://developers.openai.com/docs/pricing')
TCE = ('TechCrunch on Epoch AI: ChatGPT may not be as power-hungry as assumed (Feb 11, 2025)', 'https://techcrunch.com/2025/02/11/chatgpt-may-not-be-as-power-hungry-as-once-assumed')
GCE = ('Google Cloud, Measuring the environmental impact of AI inference (Aug 21, 2025)', 'https://cloud.google.com/blog/products/infrastructure/measuring-the-environmental-impact-of-ai-inference')
TDS = ('Towards Data Science on Sam Altman\'s 0.34 Wh figure (Jun 2025)', 'https://towardsdatascience.com/lets-analyze-openais-claims-about-chatgpt-energy-use/')
LDS = ('Let\'s Data Science, OpenAI per-query energy and water figures (Dec 9, 2026)', 'https://letsdatascience.com/news/openai-publishes-per-query-chatgpt-and-codex-energy-and-wate-24687bf9')

obs = []
def add(measure, series, d, v, unit, kind, note, src):
    obs.append(dict(measure=measure, series=series, date=d, value=v, unit=unit, kind=kind, note=note, source=src[0], url=src[1]))

# 1. Capex, quarterly, five hyperscalers
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import scalers as S   # the same quarterly-flow logic the growth panel uses
cap = {}
for name in ['microsoft', 'alphabet', 'amazon', 'meta', 'oracle']:
    f = S._flow(json.loads((CACHE / 'scalers' / f'sec-{name}.json').read_text()), S.CAPEX)
    cap[name] = {q: v / 1e9 for q, v in f.items() if q >= '2019Q1'}
qend = {1: '03-31', 2: '06-30', 3: '09-30', 4: '12-31'}
for q in sorted(cap['microsoft']):
    if q < '2022Q1': continue
    vals = [cap[n].get(q) for n in cap]
    if any(v is None for v in vals): continue
    add('capex', 'Big 5 hyperscaler cash capex', f"{q[:4]}-{qend[int(q[-1])]}", round(sum(vals), 1), '$B per quarter', 'reported',
        'Microsoft, Alphabet, Amazon, Meta, Oracle; purchases of property and equipment; excludes finance leases. Fiscal quarters mapped to the calendar quarter they end in.', SEC)

# 2. GW: Epoch campus power online, and added per trailing 4 quarters
ep = json.loads((CACHE / 'epoch.json').read_text())['sites']
def at(tl, day, key):
    v = 0.0
    for t in sorted(tl, key=lambda t: t.get('date') or ''):
        if t.get('date') and t['date'] <= day and t.get(key) is not None:
            v = t[key]
    return v or 0.0
def online(day): return sum(at(s.get('timeline') or [], day, 'power_mw') for s in ep) / 1000
gwdays = [f"{y}-{qend[q]}" for y in range(2022, 2027) for q in (1, 2, 3, 4)]
gwdays = [d for d in gwdays if d <= TODAY] + [TODAY]
for d in gwdays:
    add('gw_online', 'AI campus power online (Epoch-tracked)', d, round(online(d), 2), 'GW', 'reported' if d != TODAY else 'to date',
        f"{len(ep)} frontier AI campuses Epoch tracks (79 in the US); facility power. Coverage is thin before 2023, so early growth is partly new coverage.", EPOCH)
for d in gwdays:
    y = D(d)
    prev = date(y.year - 1, y.month, y.day if not (y.month == 2 and y.day == 29) else 28)
    if prev.isoformat() < '2022-03-31': continue
    add('gw_added', 'GW added, trailing 12 months (Epoch-tracked)', d, round(online(d) - online(prev.isoformat()), 2), 'GW per year', 'reported' if d != TODAY else 'to date',
        'Change in power online over the previous 12 months, same campuses.', EPOCH)

# 3. Users
for d, v, k, n, s in [
    ('2023-11-06', 100, 'reported', 'OpenAI at DevDay', SEL), ('2024-08-29', 200, 'reported', 'OpenAI', SEL),
    ('2024-10-15', 250, 'reported', 'OpenAI', SEL), ('2024-12-04', 300, 'reported', 'Sam Altman', SEL),
    ('2025-02-20', 400, 'reported', 'OpenAI', SEL), ('2025-03-31', 500, 'reported', 'OpenAI', SEL),
    ('2025-08-04', 700, 'reported', 'OpenAI', SEL), ('2025-10-06', 800, 'reported', 'Sam Altman at DevDay', TC900),
    ('2026-02-27', 900, 'reported', 'OpenAI blog post', TC900),
    ('2026-07-15', 1000, 'reported', 'Near 1B per OpenAI internal figures reported by The Information; not an official figure', TNW),
    ('2026-09-30', 1200, 'scope change', 'All OpenAI products, not ChatGPT alone, as of Sep 2026 (first public benefit report)', PRINT)]:
    add('users', 'ChatGPT weekly active users', d, v, 'millions', k, n, s)
for d, v, n, s in [('2025-05-20', 400, 'Pichai at I/O 2026, looking back a year', DIGIT), ('2025-10-29', 650, '"over 650 million"', G325),
                   ('2026-02-04', 750, 'after Q4 2025', TR), ('2026-05-19', 900, '"surpassed 900 million"', DIGIT),
                   ('2026-07-23', 950, 'Q2 2026 earnings', TR), ('2026-08-11', 1000, '"more than 1 billion"', G1B),
                   ('2026-10-28', 1000, '"1B+", Q3 2026 earnings', G326)]:
    add('users_gemini', 'Gemini app monthly active users', d, v, 'millions', 'reported', n, s)

# Token demand (context)
for d, v, n, s in [('2024-05-14', 9.7, 'Pichai: "two years ago"', DIGIT), ('2025-05-20', 480, 'I/O 2025', DIGIT),
                   ('2025-07-23', 980, 'Q2 2025 letter', TUN), ('2025-10-29', 1300, '"over 1.3 quadrillion"', G325),
                   ('2026-05-19', 3200, 'I/O 2026', DIGIT)]:
    add('tokens', 'Google tokens processed per month, all surfaces', d, v, 'trillions per month', 'reported', n, s)
for d, v, n, s in [('2025-10-29', 7, 'Q3 2025', G325), ('2026-02-04', 10, 'Q4 2025, "over 10 billion"', TUN4),
                   ('2026-05-19', 19, 'I/O 2026', DIGIT), ('2026-07-23', 22, 'Q2 2026', TR), ('2026-10-28', 32, 'Q3 2026, "nearly 32 billion"', G326)]:
    add('tokens_api', 'Google first-party API tokens per minute', d, v, 'billions per minute', 'reported', n, s)

# 4. Price per token: cheapest list price at GPT-4 (Mar 2023) capability or better; blended 3 input : 1 output
bl = lambda i, o: round((3 * i + o) / 4, 4)
for d, v, n, s in [('2023-03-14', 37.5, 'GPT-4 ($30 in / $60 out); MMLU 86', EPP),
                   ('2023-11-06', bl(10, 30), 'GPT-4 Turbo ($10 / $30)', CNBC),
                   ('2024-05-13', bl(5, 15), 'GPT-4o ($5 / $15)', SW),
                   ('2024-12-26', bl(0.27, 1.10), 'DeepSeek-V3 ($0.27 / $1.10, standard price from Feb 8, 2025); MMLU 88.5 per its tech report', DS),
                   ('2025-02-05', 0.175, 'Gemini 2.0 Flash ($0.10 / $0.40); MMLU 88', EPP)]:
    add('price', 'Cheapest price at GPT-4 level', d, v, '$ per million tokens', 'reported', n, s)
# After Feb 2025: Epoch's decline rate for a capability level two years after it was state of the art (4.7x per year)
base = D('2025-02-05')
for d in ['2025-06-30', '2025-12-31', '2026-06-30', '2026-12-31']:
    yrs = (D(d) - base).days / 365.25
    add('price', 'Cheapest price at GPT-4 level', d, round(0.175 / 4.7 ** yrs, 4), '$ per million tokens', 'estimate',
        "Estimate: Epoch's measured decline of 4.7x per year for a capability level two years after it led, applied from Gemini 2.0 Flash", EPT)
for d, v, n, s in [('2023-03-14', 37.5, 'GPT-4', EPP), ('2023-11-06', bl(10, 30), 'GPT-4 Turbo', CNBC), ('2024-05-13', bl(5, 15), 'GPT-4o', SW),
                   ('2025-08-07', bl(1.25, 10), 'GPT-5 ($1.25 / $10)', TC5), ('2026-12-28', bl(2, 10), 'gpt-6.2-sol ($2 / $10), as listed now', OAP)]:
    add('price_frontier', "OpenAI mainstream flagship price", d, v, '$ per million tokens', 'reported', n, s)

# 5. Energy per typical text query
for d, v, k, n, s in [
    ('2023-10-10', 3.0, 'estimate', 'Commonly cited 2023 estimate (~3 Wh), assumed older, less efficient chips', TCE),
    ('2025-02-11', 0.3, 'estimate', 'Epoch AI estimate for a GPT-4o query', TCE),
    ('2025-05-31', 0.24, 'reported', 'Google, median Gemini Apps text prompt, measured May 2025 (not third-party verified)', GCE),
    ('2026-07-31', 0.33, 'reported', 'OpenAI, median ChatGPT and Codex query, July 2026 logs; a different company and method, so the chart shows it as a dot, not joined to the line', LDS)]:
    add('energy', 'Energy per typical (median) text query', d, v, 'Wh per query', k, n, s)
for d, v, k, n, s in [
    ('2024-05-31', round(0.24 * 33, 1), 'derived', 'Derived: Google says median prompt energy fell 33x from May 2024 to May 2025', GCE),
    ('2025-06-10', 0.34, 'reported', 'Sam Altman, average ChatGPT query', TDS),
    ('2026-07-31', 2.9, 'reported', 'OpenAI, average ChatGPT and Codex query, July 2026 (average fell 27% from March while tokens per query rose)', LDS)]:
    add('energy_other', 'Energy per query, other figures', d, v, 'Wh per query', k, n, s)

# 6. AI lab revenue, annualized run rate ($B per year). OpenAI reports net of cloud partners' share; Anthropic gross.
BENZ = ('Benzinga, OpenAI says revenue passed $20B run rate (Jan 2026; gives 2023 and 2024)', 'https://www.benzinga.com/markets/tech/26/01/49987763/openais-revenue-soars-past-20-billion-after-233-jump-but-explosive-growth-comes-with-massive-compute-costs-and-a-17-billion-burn-rate')
RTE = ('RTE, citing The Information: OpenAI tops $25B annualized (Mar 2026)', 'https://rte.ie/news/business/2026/0305/1561832-openai-tops-25-billion-in-annualised-revenue-report/')
BLAW = ('Bloomberg Law, citing the FT: OpenAI run rate nears $50B (Oct 8, 2026)', 'https://news.bloomberglaw.com/states-of-play/openais-annualized-revenue-nears-50-billion-ft-says')
CB = ('Crypto Briefing, OpenAI run rate stalls near $50B (Dec 4, 2026)', 'https://cryptobriefing.com/openai-revenue-stalls-anthropic-enterprise-share/')
STAR = ('The Star, Reuters citing Axios: OpenAI nears $70B (Sep 29, 2026)', 'https://www.thestar.com.my/tech/tech-news/2026/09/29/openai039s-annual-recurring-revenue-nears-70-billion-axios-reports')
GBC = ('Anthropic, Google and Broadcom compute partnership (Apr 6, 2026)', 'https://www.anthropic.com/news/google-broadcom-partnership-compute')
ANF = ('Anthropic, Series F announcement (Sep 2, 2025)', 'https://www.anthropic.com/news/anthropic-raises-series-f-at-usd183b-post-money-valuation')
PYM = ('PYMNTS, citing Bloomberg: Anthropic hits $30B run rate (Apr 7, 2026)', 'https://www.pymnts.com/artificial-intelligence-2/2026/anthropic-hits-30-billion-run-rate-as-enterprise-demand-accelerates/')
BBG = ('Bloomberg, Anthropic nears $20B revenue run rate (Mar 3, 2026)', 'https://www.bloomberg.com/news/articles/2026-03-03/anthropic-nears-20-billion-revenue-run-rate-amid-pentagon-feud')
DEC = ('The Decoder, citing Bloomberg: Anthropic above $65B (Aug 18, 2026)', 'https://the-decoder.com/anthropic-increases-revenue-sevenfold-hits-annualized-rate-above-65-billion/')
FWM = ('FourWeekMBA, on Anthropic S-1/A Amendment 2 (Nov 10, 2026)', 'https://fourweekmba.com/ai-anthropics-run-rate-hit-81b-october-added-2-2x-2025-sales/')
for d, v, n, s in [('2023-12-31', 2, 'OpenAI figure for 2023', BENZ), ('2024-12-31', 6, 'OpenAI figure for 2024', BENZ),
                   ('2025-12-31', 20, '"more than $20 billion" run rate, per OpenAI', BENZ), ('2026-02-28', 25, '"more than $25 billion", end of Feb', RTE),
                   ('2026-09-30', 50, 'about $50B, on a basis comparable with Anthropic per the FT; Axios reported nearly $70B', BLAW),
                   ('2026-11-30', 50, 'held near $50B through November, about 20% below internal targets', CB)]:
    add('revenue_openai', 'OpenAI annualized revenue', d, v, '$B per year', 'reported', n, s)
add('revenue_other', 'OpenAI annualized revenue, higher report', '2026-09-29', 70, '$B per year', 'reported', 'Nearly $70B per a source to Reuters, after Axios; later FT reporting put it near $50B', STAR)
for d, v, n, s in [('2024-12-31', 1, '"approximately $1 billion" at the beginning of 2025', ANF), ('2025-08-31', 5, '"over $5 billion" by August 2025', ANF),
                   ('2025-12-31', 9, 'about $9B at end of 2025, per its Apr 2026 announcement', GBC), ('2026-03-03', 20, 'nearing $20B (headline)', BBG),
                   ('2026-04-06', 30, 'about $30B', PYM), ('2026-07-31', 65, 'above $65B through end of July', DEC),
                   ('2026-10-31', 81, 'about $81B at Oct 31, gross of cloud partners, per its S-1/A filing', FWM)]:
    add('revenue_anthropic', 'Anthropic annualized revenue', d, v, '$B per year', 'reported', n, s)

# Quarterly index, 2024 Q4 = 100, log-linear interpolation between observations, no extrapolation
# The energy line joins only the 2023 estimate, Epoch's estimate and Google's measurement; OpenAI's 2026 figure
# uses another company's method, so it is a dot on the chart rather than the end of the line.
LINE_UNTIL = {'energy': D('2025-05-31')}
def series(m, line=False): return sorted([(D(o['date']), o['value'], o['kind']) for o in obs if o['measure'] == m and not (line and m in LINE_UNTIL and D(o['date']) > LINE_UNTIL[m])])
def interp(pts, day):
    for (d0, v0, k0), (d1, v1, k1) in zip(pts, pts[1:]):
        if d0 <= day <= d1:
            if day == d0: return v0, k0
            if day == d1: return v1, k1
            f = (day - d0).days / (d1 - d0).days
            kind = 'estimate' if 'estimate' in (k0, k1) else 'interpolated'
            return math.exp(math.log(v0) + f * (math.log(v1) - math.log(v0))), kind
    return None, None
qdays = [(f"{y} Q{q}", D(f"{y}-{qend[q]}")) for y in range(2022, 2027) for q in (1, 2, 3, 4)]
qdays[-1] = ('2026 Q4', D(TODAY))
BASE = D('2024-12-31')
def _lab(day):
    a, _ = interp(series('revenue_openai'), day); b, _ = interp(series('revenue_anthropic'), day)
    return None if a is None or b is None else a + b
for label, day in qdays:
    if day.isoformat() == TODAY: continue
    v = _lab(day)
    if v is not None:
        exact = any(p[0] == day for p in series('revenue_openai')) and any(p[0] == day for p in series('revenue_anthropic'))
        add('revenue', 'AI lab revenue, OpenAI + Anthropic', day.isoformat(), round(v, 2), '$B per year', 'reported' if exact else 'interpolated',
            'Sum of the two annualized run rates, each interpolated between reports. OpenAI is net of cloud partners, Anthropic gross, so the sum overstates a little.', ('Sum of the OpenAI and Anthropic rows', ''))
NAMES = {'capex': 'Capex', 'gw_added': 'GW added (12 mo)', 'users': 'Active users (ChatGPT)', 'price': 'Price per token (GPT-4 level)',
         'energy': 'Energy per query', 'revenue': 'AI lab revenue', 'tokens': 'Tokens served (Google)'}
idx = []
for m in NAMES:
    pts = series(m, line=True)
    b, _ = interp(pts, BASE)
    for label, day in qdays:
        v, k = interp(pts, day)
        if v is None: continue
        exact = any(p[0] == day for p in pts)
        idx.append(dict(quarter=label, date=day.isoformat(), measure=m, name=NAMES[m], index=round(100 * v / b, 2),
                        value=round(v, 4), unit=next(o['unit'] for o in obs if o['measure'] == m),
                        kind=(k if exact else (k or 'reported'))))
# capex is quarterly exact; mark observed points for others separately
obs_idx = []
for m in NAMES:
    pts = series(m); b, _ = interp(pts, BASE)
    for d, v, k in pts:
        obs_idx.append(dict(date=d.isoformat(), measure=m, name=NAMES[m], index=round(100 * v / b, 2), value=v, kind=k))

# Build times
bt = []
for s in ep:
    tl = sorted([t for t in s.get('timeline') or [] if t.get('date')], key=lambda t: t['date'])
    if not tl or (tl[0].get('power_mw') or 0) > 0: continue
    pw = [t for t in tl if (t.get('power_mw') or 0) > 0]
    if not pw or pw[0]['date'] > TODAY: continue
    bt.append(dict(campus=s['name'], first_seen=tl[0]['date'], first_power=pw[0]['date'],
                   months=round((D(pw[0]['date']) - D(tl[0]['date'])).days / 30.44, 1)))
bt.sort(key=lambda r: r['months'])
ms = [r['months'] for r in bt]
q1, med, q3 = st.quantiles(ms, n=4)
print('build', len(bt), med, q1, q3)

capq = {o['date']: o['value'] for o in obs if o['measure'] == 'capex'}
cd = sorted(capq)
ratio = []
for i in range(3, len(cd)):
    d = cd[i]; ttm = sum(capq[cd[j]] for j in range(i - 3, i + 1))
    rv = next((o['value'] for o in obs if o['measure'] == 'revenue' and o['date'] == d), None)
    if rv: ratio.append(dict(quarter=f"{d[:4]} Q{(int(d[5:7]) + 2) // 3}", date=d, ttm_capex_bn=round(ttm, 1), lab_revenue_bn=rv, ratio=round(ttm / rv, 1)))
print('ratio', [(r['quarter'], r['ttm_capex_bn'], r['lab_revenue_bn'], r['ratio']) for r in ratio])

OUTD = {}
OUTD['index'] = idx
OUTD['points'] = obs_idx
OUTD['buildtimes'] = bt
OUTD['ratio'] = ratio
with open(OUT / 'capex_to_revenue.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(ratio[0])); w.writeheader(); w.writerows(ratio)
with open(OUT / 'observations.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(obs[0])); w.writeheader(); w.writerows(obs)
with open(OUT / 'index_quarterly.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(idx[0])); w.writeheader(); w.writerows(idx)
with open(OUT / 'build_times.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(bt[0])); w.writeheader(); w.writerows(bt)
for m in NAMES:
    print(m, [(r['quarter'], r['index'], r['kind'][0]) for r in idx if r['measure'] == m][-6:])

# ---------------- Anthropic section ----------------
HN = ('HackerNoon, reading Anthropic\'s public S-1 (Oct 2026)', 'https://hackernoon.com/anthropics-s-1-shows-%24163b-in-half-year-revenue-a-900percent-nrr-and-an-%24807b-loss-that-mostly-isnt')
FOOL = ('Motley Fool, 5 key numbers from Anthropic\'s S-1 (Oct 26, 2026)', 'https://www.fool.com/investing/2026/10/26/5-key-numbers-from-anthropic-s-s-1-filing/')
VB = ('VentureBeat, Anthropic files to go public (Oct 2026)', 'https://venturebeat.com/technology/anthropic-files-to-go-public-on-nasdaq-as-ant-with-16-3b-in-revenue-for-first-six-months-of-2026')
TNWA = ('The Next Web, citing Reuters on the confidential draft S-1 (Sep 29, 2026)', 'https://thenextweb.com/news/anthropic-ipo-prospectus-42bn-loss-518bn-compute')
DCD = ('DatacenterDynamics, Anthropic files S-1 with $417bn in compute commitments (Oct 2026)', 'https://datacenterdynamics.com/en/news/anthropic-files-s-1-for-ipo-with-417bn-in-compute-commitments')
CBG = ('Crypto Briefing, Anthropic expects more than 3.5 GW by end of 2026 (Nov 3, 2026)', 'https://cryptobriefing.com/anthropic-3-5-gw-compute-capacity-2026/')
NYT = ('Bloomberg Law, citing the New York Times: investors see 5 GW this year (Sep 20, 2026)', 'https://news.bgov.com/capital-markets/anthropic-plans-to-have-5gw-worth-of-compute-by-year-end-nyt')
GTPU = ('Anthropic, Expanding our use of Google Cloud TPUs (Oct 23, 2025)', 'https://anthropic.com/news/expanding-our-use-of-google-cloud-tpus-and-services')
F50 = ('Anthropic, $50 billion in American AI infrastructure (Nov 12, 2025)', 'https://www.anthropic.com/news/anthropic-invests-50-billion-in-american-ai-infrastructure')
S1 = ('Anthropic, S-1 filed with the SEC (Oct 26, 2026)', 'https://anthropic.com/news/s1-sec')
PRC = ('Anthropic, prices initial public offering (Nov 18, 2026)', 'https://www.anthropic.com/news/anthropic-prices-initial-public-offering')
CLS = ('Anthropic, closing of initial public offering (Nov 20, 2026)', 'https://anthropic.com/news/ipo-close')
CPR = ('Claude API pricing page, read Dec 2026', 'https://claude.com/pricing')
ant = []
def A(cat, item, when, v, unit, kind, note, src):
    ant.append(dict(category=cat, item=item, when=when, value=v, unit=unit, kind=kind, note=note, source=src[0], url=src[1]))
# IPO
A('IPO', 'Public S-1 filed', '2026-10-26', '', '', 'filed', 'Nasdaq Global Select, ticker ANT; a confidential draft was filed in June per Reuters', S1)
A('IPO', 'IPO price', '2026-11-18', 83, '$ per share', 'filed', 'Trading began Nov 19, 2026', PRC)
A('IPO', 'IPO gross proceeds incl. overallotment', '2026-11-20', 93.5, '$B', 'filed', '1.127 billion Class A shares; about $91.6B to Anthropic', CLS)
A('IPO', 'Concurrent private placement', '2026-11-20', 26.0, '$B', 'filed', 'AMD, Broadcom, Google, Micron, Microsoft, NVIDIA, TSMC Partners at $83', CLS)
# Revenue (filed)
for when, v in [('2023', 0.041), ('2024', 0.386), ('2025', 4.585)]:
    A('Revenue', 'Revenue, full year', when, v, '$B', 'filed', 'From the S-1', HN)
A('Revenue', 'Revenue, first half', 'H1 2025', 1.163, '$B', 'filed', 'From the S-1', HN)
A('Revenue', 'Revenue, second half', 'H2 2025', round(4.585 - 1.163, 3), '$B', 'derived', 'Full year 2025 minus first half', HN)
A('Revenue', 'Revenue, first half', 'H1 2026', 16.286, '$B', 'filed', 'From the S-1; about 14x H1 2025', HN)
A('Revenue', 'Revenue, quarter', 'Q2 2026', 11.6, '$B', 'filed', 'Up from about $4.7B in Q1 2026', FOOL)
A('Revenue', 'Revenue, quarter', 'Q3 2026', 16.8, '$B', 'reported', 'WSJ report, up 45% from Q2; left blank in the first public S-1', HN)
for d, v, k, n, s in [('2024-12-31', 1, 'company', 'run rate', ANF), ('2025-08-31', 5, 'company', 'run rate', ANF),
                      ('2025-12-31', 9, 'company', 'run rate, about $9B at end of 2025, per its Apr 2026 announcement', GBC),
                      ('2026-04-06', 30, 'company', 'run rate', GBC), ('2026-07-31', 65, 'reported', 'run rate, press report', DEC),
                      ('2026-10-31', 81, 'filed', 'run rate, gross of cloud partners, S-1/A', FWM)]:
    A('Revenue', 'Annualized run rate', d, v, '$B per year', k, n, s)
# Costs and cash
A('Costs', 'Compute and infrastructure expense', '2024', round(7.33 / 3, 2), '$B', 'estimate', 'Reuters says 2025 was about three times 2024', TNWA)
A('Costs', 'Compute and infrastructure expense', '2025', 7.33, '$B', 'reported', 'Reuters, from the draft S-1', TNWA)
A('Costs', 'Compute and infrastructure expense', 'H1 2025', 2.334, '$B', 'filed', 'From the S-1', HN)
A('Costs', 'Compute and infrastructure expense', 'H2 2025', round(7.33 - 2.334, 3), '$B', 'derived', '2025 total (Reuters) minus H1 2025', HN)
A('Costs', 'Compute and infrastructure expense', 'H1 2026', 8.945, '$B', 'filed', 'From the S-1; about 55% of revenue', HN)
A('Costs', 'Operating loss', '2024', 2.98, '$B', 'reported', 'Reuters, draft S-1', TNWA)
A('Costs', 'Operating loss', '2025', 8.06, '$B', 'reported', 'Reuters, draft S-1; net loss was $42B, mostly a non-cash charge on convertible financing', TNWA)
A('Costs', 'Operating loss', 'H1 2026', 0.693, '$B', 'filed', 'Down from $2.14B in H1 2025; adjusted operating income $1.62B', VB)
A('Costs', 'Operating cash flow', 'H1 2026', 3.93, '$B', 'filed', 'Positive, versus a $1.5B outflow in H1 2025', VB)
A('Costs', 'Debt', '2026-10-26', 6.2, '$B', 'filed', 'Debt as stated in the S-1, as reported by DCD', DCD)
A('Costs', 'Cash and short-term investments', '2026-06-30', 131.7, '$B', 'filed', '$112.4B cash plus $19.3B short-term investments, before the IPO', HN)
# Commitments
A('Compute commitments', 'Lease and commercial obligations', '2025-12-31', 417, '$B', 'filed', 'Aggregate future minimum payments; terms under 1 to 20 years', DCD)
A('Compute commitments', 'Fixed or minimum guaranteed commitments', '2026-10-26', 265.6, '$B', 'filed', 'Plus $125-150B of expanded deals for 2028-2031 not yet final', DCD)
A('Compute commitments', 'Commitments over about a decade, six partners', '2026-09-29', 518, '$B', 'reported', 'Reuters on the draft: Google $111.1B, Amazon $110B, Microsoft $31.4B, Broadcom-linked leases $161.2B; about 80% non-cancellable', TNWA)
A('Compute commitments', 'Potential commitments, public S-1', '2026-10-26', 637, '$B', 'reported', 'Motley Fool reading; not all firm', FOOL)
A('Compute commitments', 'Commitments, S-1/A of Nov 2', '2026-11-02', 895.4, '$B', 'reported', 'Crypto Briefing reading of the amended filing', CBG)
# Capacity
A('Capacity', 'Compute capacity', '2025-12-31', 1.4, 'GW', 'reported', 'About 1.4 to 1.5 GW (Crypto Briefing; NYT says 1.5)', CBG)
A('Capacity', 'Compute capacity expected', '2026-12-31', 3.5, 'GW', 'reported', 'More than 3.5 GW expected online; investors told about 5 GW per the NYT', CBG)
A('Capacity', 'Compute capacity target', '2027-12-31', 10, 'GW', 'reported', 'About 9.5 to 10 GW', CBG)
A('Capacity', 'Google TPU deal', '2025-10-23', 1, 'GW', 'company', 'Up to one million TPUs, "well over a gigawatt" in 2026', GTPU)
A('Capacity', 'Own US data centers with Fluidstack', '2025-11-12', 50, '$B', 'company', 'Texas and New York, coming online through 2026', F50)
A('Capacity', 'Google and Broadcom TPU expansion', '2026-04-06', '', '', 'company', '"Multiple gigawatts" starting in 2027', GBC)
# Customers
A('Customers', 'Customers over $100K a year', '2025-09-30', 950, 'count', 'filed', 'Just over 950', HN)
A('Customers', 'Customers over $100K a year', '2026-09-30', 11900, 'count', 'filed', 'More than 11,900', HN)
A('Customers', 'Customers over $1M a year', '2026-02-15', 500, 'count', 'company', 'Over 500 at the Series G', GBC)
A('Customers', 'Customers over $1M a year', '2026-04-06', 1000, 'count', 'company', 'Over 1,000', GBC)
A('Customers', 'Customers over $1M a year', '2026-09-30', 1900, 'count', 'filed', 'More than 1,900; about 250 over $10M', VB)
A('Customers', 'Net revenue retention', '2026-09-30', 900, '%', 'filed', 'About 900%; quarter vs same quarter a year earlier; excludes Pro and Max subscribers', HN)
# Prices now
for m, i, o in [('Fable 5.2', 8, 40), ('Opus 5.6', 4, 20), ('Sonnet 5.6', 2, 10), ('Haiku 5.5', 0.10, 0.50), ('Opus 4.5 (legacy)', 5, 25), ('Sonnet 4.5 (legacy)', 3, 15)]:
    A('Prices', f'{m} API price, 3:1 blend', '2026-12-28', round((3 * i + o) / 4, 3), '$ per million tokens', 'company', f'${i} input, ${o} output', CPR)

# Anthropic quarterly: Epoch-tracked power at campuses it uses, and run rate
mine = [s for s in ep if any(u['name'] == 'Anthropic' for u in s.get('users') or [])]
sole = [s for s in mine if [u['name'] for u in s['users']] == ['Anthropic']]
aq = []
for label, day in qdays:
    if day < D('2024-12-31'): continue
    d = day.isoformat()
    g_all = sum(at(s.get('timeline') or [], d, 'power_mw') for s in mine) / 1000
    g_sole = sum(at(s.get('timeline') or [], d, 'power_mw') for s in sole) / 1000
    rr, k = interp(series('revenue_anthropic'), day)
    aq.append(dict(quarter=label, date=d, gw_all=round(g_all, 2), gw_sole=round(g_sole, 2), run_rate_bn=round(rr, 1) if rr else None,
                   rr_kind=k, rev_per_gw=round(rr / g_all, 1) if rr and g_all else None))
print('anthropic', [(r['quarter'], r['gw_all'], r['gw_sole'], r['run_rate_bn'], r['rev_per_gw']) for r in aq])
half = [dict(period=p, revenue_bn=r, compute_bn=c, compute_share=round(100 * c / r)) for p, r, c in
        [('2024', 0.386, round(7.33 / 3, 2)), ('H1 2025', 1.163, 2.334), ('H2 2025', round(4.585 - 1.163, 3), round(7.33 - 2.334, 3)), ('H1 2026', 16.286, 8.945)]]
OUTD['anthropic_quarterly'] = aq
OUTD['anthropic_halves'] = half
with open(OUT / 'anthropic_figures.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(ant[0])); w.writeheader(); w.writerows(ant)
with open(OUT / 'anthropic_quarterly.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(aq[0])); w.writeheader(); w.writerows(aq)
print(half)

# ---------------- Forecast: revenue from planned power (scenario model, not a prediction) ----------------
def uses(s, who): return any(u['name'] == who for u in s.get('users') or []) or any(o['name'] == who for o in s.get('owners') or [])
lab_sites = [s for s in ep if uses(s, 'OpenAI') or uses(s, 'Anthropic')]
fq = [(f"{y} Q{q}", D(f"{y}-{qend[q]}")) for y in range(2024, 2029) for q in (1, 2, 3, 4)]
def epoch_gw(sites, day): return sum(at(s.get('timeline') or [], day.isoformat(), 'power_mw') for s in sites) / 1000
oa_sites = [s for s in ep if uses(s, 'OpenAI') and not uses(s, 'Anthropic')]
# Anthropic plan: about 1.4 GW end 2025, more than 3.5 GW end 2026, about 10 GW end 2027 (press reports);
# no public figure for 2028, so it grows by the same ratio as Epoch's Anthropic campuses in 2028 (an assumption).
an_sites = [s for s in ep if uses(s, 'Anthropic')]
g27, g28 = epoch_gw(an_sites, D('2027-12-31')), epoch_gw(an_sites, D('2028-12-31'))
plan_pts = [(D('2024-12-31'), 0.18), (D('2025-12-31'), 1.4), (D('2026-12-31'), 3.5), (D('2027-12-31'), 10.0), (D('2028-12-31'), 10.0 * g28 / g27)]
def lin(pts, day):
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d0 <= day <= d1: return v0 + (v1 - v0) * (day - d0).days / (d1 - d0).days
    return pts[-1][1] if day > pts[-1][0] else pts[0][1]
an_gw = {lab: lin(plan_pts, day) for lab, day in fq}
# Labs view: OpenAI's Epoch-tracked campuses plus Anthropic's stated plan. The plan is press-reported capacity; the
# Anthropic chart instead counts whole Epoch campuses it uses (all of shared Colossus 2), so the two differ.
lab_gw = {lab: epoch_gw(oa_sites, day) + an_gw[lab] for lab, day in fq}
SCEN = {  # rpg_growth = (1 + efficiency gain in tokens per GW) * (1 + change in average price per token) - 1
    'low':  dict(lag=1, deliver=0.6, eff=0.75, price=-0.60),
    'base': dict(lag=2, deliver=0.8, eff=1.00, price=-0.50),
    'high': dict(lag=3, deliver=1.0, eff=1.50, price=-0.40),
}
for k, v in SCEN.items(): v['rpg'] = round((1 + v['eff']) * (1 + v['price']) - 1, 3)
labels = [l for l, _ in fq]
# Start from the latest quarter that has both capex and lab revenue
T0 = max(r['quarter'] for r in ratio); NOWD = D(TODAY)
def run(gw, rev0, sc):
    i0 = labels.index(T0)
    def eff_gw(i):
        lab, day = fq[i]
        if day <= NOWD: return gw[lab]
        base_now = lin([(fq[i0][1], gw[T0]), (D('2026-12-31'), gw['2026 Q4'])], NOWD) if day > fq[i0][1] else gw[lab]
        return base_now + sc['deliver'] * (gw[lab] - base_now)
    g0 = eff_gw(i0 - sc['lag'])
    out = []
    for i in range(i0, len(fq)):
        yrs = (fq[i][1] - fq[i0][1]).days / 365.25
        out.append((labels[i], fq[i][1].isoformat(), rev0 * eff_gw(i - sc['lag']) / g0 * (1 + sc['rpg']) ** yrs))
    return out
fc = []
lab_rev = {o['date']: o['value'] for o in obs if o['measure'] == 'revenue'}
an_rev = {r['date']: r['run_rate_bn'] for r in aq if r['run_rate_bn']}
for view, gw, hist in [('labs', lab_gw, lab_rev), ('anthropic', an_gw, an_rev)]:
    for lab, day in fq:
        v = hist.get(day.isoformat())
        if v and lab <= T0: fc.append(dict(view=view, scenario='actual', quarter=lab, date=day.isoformat(), revenue_bn=round(v, 1), gw=round(gw[lab], 2)))
    rev0 = hist[fq[labels.index(T0)][1].isoformat()]
    for name, sc in SCEN.items():
        for lab, d, v in run(gw, rev0, sc)[1:]:
            fc.append(dict(view=view, scenario=name, quarter=lab, date=d, revenue_bn=round(v, 1), gw=round(gw[lab], 2)))
# sensitivity: swing one assumption at a time from base, 2028 Q4 revenue
sens = []
for view, gw, hist in [('labs', lab_gw, lab_rev), ('anthropic', an_gw, an_rev)]:
    rev0 = hist[fq[labels.index(T0)][1].isoformat()]
    base = run(gw, rev0, SCEN['base'])[-1][2]
    for key, name in [('rpg', 'Revenue per GW trend (price vs efficiency)'), ('deliver', 'Share of planned power on time'), ('lag', 'Lag from power to revenue')]:
        lo = dict(SCEN['base']); hi = dict(SCEN['base']); lo[key] = SCEN['low'][key]; hi[key] = SCEN['high'][key]
        sens.append(dict(view=view, assumption=name, low_bn=round(run(gw, rev0, lo)[-1][2]), base_bn=round(base), high_bn=round(run(gw, rev0, hi)[-1][2]),
                         spread_bn=round(run(gw, rev0, hi)[-1][2] - run(gw, rev0, lo)[-1][2])))
assum = [dict(scenario=k, lag_quarters=v['lag'], planned_power_on_time_pct=int(100 * v['deliver']), tokens_per_gw_gain_pct_yr=int(100 * v['eff']),
              price_per_token_change_pct_yr=int(100 * v['price']), revenue_per_gw_change_pct_yr=round(100 * v['rpg'])) for k, v in SCEN.items()]
for r in fc:
    if r['quarter'] in ('2027 Q4', '2028 Q4'): print(r)
for r in sens: print(r)
print(assum)
print('lab gw', {k: round(v, 2) for k, v in lab_gw.items() if k >= '2026'}, 'anth plan', {k: round(v, 2) for k, v in an_gw.items() if k >= '2026'})
OUTD['forecast'] = fc
OUTD['sensitivity'] = sens
OUTD['assumptions'] = assum
for nm, rows in [('forecast', fc), ('forecast_sensitivity', sens), ('forecast_assumptions', assum)]:
    with open(OUT / f'{nm}.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

# ---------------- Implied share price arithmetic (not a forecast or a target) ----------------
LS = ('Leverage Shares, ANT shares outstanding (Nov 23, 2026), from the 424B4 prospectus', 'https://leverageshares.com/us/anthropic-stock-news/anthropic-shares-outstanding-how-many-ant-shares-exist/')
FD = ('FourWeekMBA, basic vs fully diluted ANT shares, from the 424B4', 'https://fourweekmba.com/ai-anthropic-is-worth-1-28t-or-1-8t-how-fully-diluted-works/')
basic = 13.367; options = 1.774; rsus = 1.074
diluted = round(basic + options + rsus, 3)
net_cash = round(131.7 + 91.6 + 26.0 - 6.2, 1)   # Jun 30 cash and investments + IPO (after discounts) and placement proceeds - debt
MULTS = [5, 10, 15, 20, 30, 40]
imp = []
for r in fc:
    if r['view'] == 'anthropic' and r['scenario'] in ('low', 'base', 'high') and r['quarter'] in ('2027 Q4', '2028 Q4'):
        row = dict(scenario=r['scenario'], quarter=r['quarter'], revenue_bn=r['revenue_bn'])
        for m in MULTS: row[f'x{m}'] = round(r['revenue_bn'] * m / diluted, 0)
        imp.append(row)
order = {'low': 0, 'base': 1, 'high': 2}
imp.sort(key=lambda r: (r['quarter'], order[r['scenario']]))
share_facts = [
    dict(item='Basic shares after IPO', value=basic, unit='billion', note='13,219,642,276 in the 424B4 plus 147 million overallotment shares', source=LS[0], url=LS[1]),
    dict(item='Stock options', value=options, unit='billion', note='Weighted-average exercise price $2.91', source=FD[0], url=FD[1]),
    dict(item='Restricted stock units', value=rsus, unit='billion', note='Outstanding Sep 30 plus later grants', source=FD[0], url=FD[1]),
    dict(item='Diluted shares used here', value=diluted, unit='billion', note='Basic plus options and RSUs; leaves out about 1.55B possible Amazon note conversion shares and about 2B reserved for future awards', source='Sum of the rows above', url=''),
    dict(item='Net cash, rough', value=net_cash, unit='$B', note='Jun 30 cash and investments ($131.7B) plus IPO proceeds to Anthropic ($91.6B, after underwriting discounts) and the placement ($26.0B) minus $6.2B debt; before other costs and later cash flow', source='Derived from the cash, IPO, placement and debt rows of the Anthropic figures table', url=''),
    dict(item='Net cash per diluted share', value=round(net_cash / diluted, 1), unit='$', note='Add to any price in the table if you count cash', source='Derived', url=''),
]
print(imp); print(share_facts)
OUTD['implied'] = imp
OUTD['shares'] = share_facts
for nm, rows in [('implied_share_price', imp), ('share_facts', share_facts)]:
    with open(OUT / f'{nm}.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

# lead and lag findings and everything else go into one file the page reads
OUTD['observations'] = obs
# Written from the figures above; update the wording when the figures change.
LEADLAG = [
 {
  "order": "1",
  "leads": "Active users",
  "lags": "Capex",
  "gap": "About 3 quarters",
  "strength": "Suggested",
  "evidence": "ChatGPT launched Nov 2022. Big 5 quarterly capex bottomed at $35.3B in Q2 2023, turned up in Q3 2023 and doubled by Q4 2024. One event, so the timing is suggestive, not measured."
 },
 {
  "order": "2",
  "leads": "Capex",
  "lags": "GW added",
  "gap": "Months for chips, about 2 years for new campuses",
  "strength": "Good for build time, weak for exact timing",
  "evidence": "Across 80 Epoch campuses, the median time from ground-breaking to first power is 27 months (middle half 20 to 34). Chips go into finished buildings within months. A lag test on the quarterly numbers cannot pick a lag: both series rise together at every lag from 0 to 9 quarters."
 },
 {
  "order": "3",
  "leads": "Price per token",
  "lags": "Tokens served",
  "gap": "0 to 2 quarters",
  "strength": "Suggested",
  "evidence": "The price of GPT-4-level output fell about 200x from Mar 2023 to Feb 2025, with the biggest cuts in May 2024, Dec 2024 and Feb 2025. Google tokens served rose about 50x from May 2024 to May 2025. Few data points, so this is co-movement with price cuts slightly ahead."
 },
 {
  "order": "4",
  "leads": "Tokens served",
  "lags": "GW added",
  "gap": "Same year (via capex)",
  "strength": "Suggested",
  "evidence": "Tokens grow much faster than users (Google tokens about 7x, May 2025 to May 2026, while ChatGPT and Gemini users roughly doubled), so tokens per user are rising. Power demand follows tokens, not head count."
 },
 {
  "order": "5",
  "leads": "Energy per token",
  "lags": "Total power demand",
  "gap": "Gains used up within the year",
  "strength": "Moderate",
  "evidence": "Google cut energy per median prompt 33x in a year while its tokens rose about 50x. Since mid-2025 the median query has stayed near 0.24 to 0.33 Wh, while OpenAI's average query reached 2.9 Wh in Jul 2026 as queries got longer."
 },
 {
  "order": "6",
  "leads": "AI revenue",
  "lags": "Capex (in proportion)",
  "gap": "Revenue now growing faster",
  "strength": "Moderate",
  "evidence": "Big 5 trailing-12-month capex per dollar of OpenAI plus Anthropic annualized revenue fell from about 34 at end of 2024 to about 5.5 in Q3 2026. Capex still grew 2.9x over that time, but lab revenue grew about 18x."
 },
 {
  "order": "7",
  "leads": "Anthropic compute capacity",
  "lags": "Anthropic revenue",
  "gap": "About 2 to 3 quarters",
  "strength": "Suggested",
  "evidence": "Power at Epoch-tracked campuses Anthropic uses (counting all of shared Colossus 2) rose from 0.18 GW (end 2024) to 1.9 GW (end 2025) while run-rate revenue per GW stayed near $5B. In 2026 revenue caught up: about $20B of run rate per GW by Q3 2026."
 }
]
OUTD['leadlag'] = LEADLAG
with open(OUT / 'leadlag.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(LEADLAG[0])); w.writeheader(); w.writerows(LEADLAG)
OUTD['anthropic'] = ant
OUTD['built'] = TODAY
(OUT / 'data.json').write_text(json.dumps(OUTD, separators=(',', ':')))
print('wrote', OUT / 'data.json', {k: len(v) if isinstance(v, list) else v for k, v in OUTD.items()})
