"""
MTF MACD SCREENER - Weekly + Daily + 75-min (NSE)   v2.0 (Dec 2026) - for Soumen
Runs on GitHub Actions after market close and writes results.csv.
The Google Sheet shows results.csv with =IMPORTDATA(...), so no Google permissions are needed.

MACD(12, 26, 9) on each timeframe. 3 checks per timeframe, SCORE /9:
  1) MACD line > Signal line   2) MACD line > 0   3) Histogram rising vs last bar
Alignment: ALL BULL = MACD > Signal on all 3 | ALL BEAR | MIXED
Fresh cross = bullish crossover within the last 3 bars (per timeframe)
Cross age: +N = N bars since bullish cross (still bullish), -N = N bars since bearish cross
Grades (only when ALL BULL): A+ = 9 | A = 8 | PASS = 7.  ALL BEAR rows show "BEAR".
"""
import csv, math, time, datetime as dt
import pandas as pd
import yfinance as yf

FAST, SLOW, SIGNAL = 12, 26, 9
FRESH_BARS = 3
CHUNK = 80
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

HEAD = ['Symbol', 'Sector', 'CMP (₹)', 'Score /9', 'Grade', 'Alignment', 'Fresh crosses',
        'W: MACD>Sig', 'W: MACD>0', 'W: Hist rising', 'W: Cross age',
        'D: MACD>Sig', 'D: MACD>0', 'D: Hist rising', 'D: Cross age',
        '75m: MACD>Sig', '75m: MACD>0', '75m: Hist rising', '75m: Cross age',
        'D MACD', 'D Signal', 'D Histogram', 'RSI 14 (D)', '% from 52W high', 'Note', 'Updated']


def ema(values, n):
    """TradingView-style EMA (SMA seed). Returns list with None before enough bars."""
    out = [None] * len(values)
    if len(values) < n:
        return out
    e = sum(values[:n]) / n
    out[n - 1] = e
    k = 2 / (n + 1)
    for i in range(n, len(values)):
        e = values[i] * k + e * (1 - k)
        out[i] = e
    return out


def tf_eval(closes):
    if closes is None or len(closes) < SLOW + SIGNAL + 5:
        return None
    ef, es = ema(closes, FAST), ema(closes, SLOW)
    macd = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    first = SLOW - 1
    sig_part = ema(macd[first:], SIGNAL)
    sig = [None] * first + sig_part
    L = len(closes) - 1
    hist = lambda i: None if macd[i] is None or sig[i] is None else macd[i] - sig[i]
    bull = hist(L) > 0
    i = L
    while i - 1 >= 0 and hist(i - 1) is not None and (hist(i - 1) > 0) == bull:
        i -= 1
    age = L - i
    above0 = macd[L] > 0
    rising = hist(L) > hist(L - 1)
    return dict(m=macd[L], s=sig[L], h=hist(L), bull=bull, above0=above0, rising=rising, age=age,
                pts=int(bull) + int(above0) + int(rising))


def rsi(c, n=14):
    if len(c) < n + 1:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def weekly_closes(daily):
    s = daily['Close'].dropna()
    idx = s.index.tz_localize(None) if s.index.tz is not None else s.index
    return s.groupby(idx.to_period('W-SUN')).last().tolist()


def closes_75m(intra):
    if intra is None or intra.empty:
        return None
    s = intra['Close'].dropna()
    idx = s.index.tz_convert('Asia/Kolkata') if s.index.tz is not None else s.index.tz_localize('UTC').tz_convert('Asia/Kolkata')
    mins = idx.hour * 60 + idx.minute - 555                  # minutes since 09:15
    keep = (mins >= 0) & (mins < 375)
    s, idx, mins = s[keep], idx[keep], mins[keep]
    key = [f"{d}#{m // 75}" for d, m in zip(idx.date, mins)]
    return s.groupby(key, sort=False).last().tolist()


def r2(x):
    return '' if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 2)


def analyse(sym, sector, daily, intra, stamp):
    blank = lambda note: [sym, sector, '', 0, 'NO DATA', '', ''] + [''] * 12 + ['', '', '', '', '', note, stamp]
    if daily is None or daily.empty or daily['Close'].dropna().shape[0] < 60:
        return blank('No data – check symbol')
    c = daily['Close'].dropna().tolist()
    h = daily['High'].dropna().tolist()
    cmp_ = c[-1]
    W, D, T = tf_eval(weekly_closes(daily)), tf_eval(c), tf_eval(closes_75m(intra))
    notes = []
    if not W: notes.append('Weekly: short history')
    if not T: notes.append('75-min data missing')
    allx = [W, D, T]
    score = sum(x['pts'] for x in allx if x)
    bulls = sum(1 for x in allx if x and x['bull'])
    bears = sum(1 for x in allx if x and not x['bull'])
    align = 'ALL BULL' if bulls == 3 else 'ALL BEAR' if bears == 3 else 'MIXED'
    fresh = sum(1 for x in allx if x and x['bull'] and x['age'] <= FRESH_BARS)
    if align == 'ALL BULL':
        grade = 'A+' if score >= 9 else 'A' if score >= 8 else 'PASS' if score >= 7 else '—'
    else:
        grade = 'BEAR' if align == 'ALL BEAR' else '—'
    tk = lambda b: '✔' if b else '✘'
    part = lambda x: [tk(x['bull']), tk(x['above0']), tk(x['rising']), x['age'] if x['bull'] else -x['age']] if x else [''] * 4
    hi52 = max(h[-252:])
    return ([sym, sector, r2(cmp_), score, grade, align, fresh] + part(W) + part(D) + part(T) +
            [r2(D['m']) if D else '', r2(D['s']) if D else '', r2(D['h']) if D else '',
             r2(rsi(c)), r2((cmp_ / hi52 - 1) * 100), '; '.join(notes), stamp])


def to_yahoo(s):
    s = s.strip().upper().replace('NSE:', '')
    return s if s.endswith(('.NS', '.BO')) or s.startswith('^') else s + '.NS'


def download(tickers, **kw):
    for attempt in range(3):
        try:
            return yf.download(tickers, group_by='ticker', auto_adjust=False, progress=False,
                               threads=True, **kw)
        except Exception as e:                                  # network hiccup -> retry
            print('download error', e); time.sleep(10)
    return pd.DataFrame()


def pick(df, t):
    try:
        x = df[t] if isinstance(df.columns, pd.MultiIndex) else df
        return x.dropna(how='all')
    except KeyError:
        return None


def main():
    rows = list(csv.DictReader(open('symbols.csv', encoding='utf-8-sig')))
    syms = [(r['Symbol'].strip(), (r.get('Sector') or '').strip()) for r in rows if r['Symbol'].strip()]
    stamp = dt.datetime.now(IST).strftime('%d-%b %H:%M')
    out = []
    for i in range(0, len(syms), CHUNK):
        part = syms[i:i + CHUNK]
        tick = [to_yahoo(s) for s, _ in part]
        d = download(tick, period='2y', interval='1d')
        m = download(tick, period='60d', interval='15m')
        for (s, sec), t in zip(part, tick):
            try:
                out.append(analyse(s, sec, pick(d, t), pick(m, t), stamp))
            except Exception as e:
                out.append([s, sec, '', 0, 'NO DATA', '', ''] + [''] * 12 + ['', '', '', '', '', f'Error: {e}', stamp])
        print(f'{min(i + CHUNK, len(syms))}/{len(syms)} done')
        time.sleep(2)
    out.sort(key=lambda r: (r[3], r[6] if r[6] != '' else 0), reverse=True)
    with open('results.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        w.writerows(out)
    bull = sum(1 for r in out if r[5] == 'ALL BULL')
    nodata = sum(1 for r in out if r[4] == 'NO DATA')
    with open('summary.txt', 'w', encoding='utf-8') as f:
        f.write(f'Updated {stamp} IST | {len(out)} scanned | ALL BULL: {bull} | '
                f"A+: {sum(r[4] == 'A+' for r in out)} | A: {sum(r[4] == 'A' for r in out)} | "
                f"PASS: {sum(r[4] == 'PASS' for r in out)} | No data: {nodata}\n")
    print(open('summary.txt').read())


if __name__ == '__main__':
    main()
