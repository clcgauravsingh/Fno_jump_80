"""FNO-Jump80: EOD scan of F&O stock options (NSE Bhavcopy).
Alert when an OTM option (CE/PE, strike at least 7% away from spot) has traded at
>= 1.80 x its weekly low (last 5 sessions); >= 2.50 x goes in a separate 'ABOVE 2.5' section -> premium jumped ~80%+.
"""
import os, io, json, sys, zipfile, datetime as dt
import requests
import pandas as pd

URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d}_F_0000.csv.zip"
MIN_DIST = 0.07    # strike must be at least 7% away from spot (CE above, PE below)
STRIKE_STEP = 50   # only strikes that are multiples of 50 (so 100s included); None = all strikes
MAX_DIST = None    # optional cap, e.g. 0.20 for max 20% away; None = no cap
JUMP = 1.80        # weekly low x 1.80 (lower limit)
MAX_JUMP = 2.50    # weekly low x 2.50: at/above this -> separate "ABOVE 2.5" section
LOOKBACK = 5       # sessions = "weekly"
MIN_LOW = 1.0      # ignore junk premiums (weekly low < Rs 1)
MIN_VOL = 50       # min contracts traded today
STATE = "alerted_options.json"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
       "Accept": "*/*", "Referer": "https://www.nseindia.com/"}
COLS = ["TckrSymb", "XpryDt", "StrkPric", "OptnTp", "HghPric", "LwPric",
        "ClsPric", "UndrlygPric", "TtlTradgVol", "OpnIntrst"]


def fetch_day(d):
    r = requests.get(URL.format(d=d.strftime("%Y%m%d")), headers=HDR, timeout=60)
    if r.status_code != 200:
        return None
    z = zipfile.ZipFile(io.BytesIO(r.content))
    df = pd.read_csv(z.open(z.namelist()[0]))
    df = df[df["FinInstrmTp"] == "STO"][COLS].copy()   # stock options only
    df["date"] = d
    return df


def load_frames(end):
    frames, d, tries = [], end, 0
    while len(frames) < LOOKBACK and tries < 14:
        try:
            f = fetch_day(d)
        except Exception as e:
            print("fetch error", d, e)
            f = None
        if f is not None and len(f):
            frames.append(f)
        elif d == end:
            return []          # today's file missing (holiday / not yet published)
        d -= dt.timedelta(days=1)
        tries += 1
    return frames[::-1]        # oldest -> newest


def scan(frames):
    allf = pd.concat(frames, ignore_index=True)
    key = ["TckrSymb", "XpryDt", "StrkPric", "OptnTp"]
    low = allf[allf["LwPric"] > 0].groupby(key)["LwPric"].min().rename("wlow")
    t = frames[-1].copy()
    t = t[t["XpryDt"] == t.groupby("TckrSymb")["XpryDt"].transform("min")]  # near expiry
    s = t["UndrlygPric"]
    e = 1e-9
    ce = (t["OptnTp"] == "CE") & (t["StrkPric"] >= s * (1 + MIN_DIST) - e)
    pe = (t["OptnTp"] == "PE") & (t["StrkPric"] <= s * (1 - MIN_DIST) + e)
    if STRIKE_STEP:
        ce &= (t["StrkPric"] % STRIKE_STEP).abs() < 1e-6
        pe &= (t["StrkPric"] % STRIKE_STEP).abs() < 1e-6
    if MAX_DIST:
        ce &= t["StrkPric"] <= s * (1 + MAX_DIST) + e
        pe &= t["StrkPric"] >= s * (1 - MAX_DIST) - e
    t = t[ce | pe].join(low, on=key)
    hit = t[(t["wlow"] >= MIN_LOW) & (t["TtlTradgVol"] >= MIN_VOL)
            & (t["HghPric"] >= JUMP * t["wlow"])].copy()
    hit["jump"] = (hit["HghPric"] / hit["wlow"] - 1) * 100
    return len(t), hit.sort_values("jump", ascending=False)


def fmt(r, tag, band):
    k = int(r.StrkPric) if r.StrkPric == int(r.StrkPric) else r.StrkPric
    return (f"  {k} {r.OptnTp} [{tag}] {band}\n"
            f"    Wk low {r.wlow:.2f} -> High {r.HghPric:.2f} (+{r.jump:.0f}%) | Close {r.ClsPric:.2f}\n"
            f"    Vol {int(r.TtlTradgVol)} | OI {int(r.OpnIntrst)}")


def stock_block(sym, items):
    r0 = items[0][1]
    items = sorted(items, key=lambda x: (x[1].OptnTp, x[1].StrkPric))
    lines = [f"{sym} | Spot {r0.UndrlygPric:.1f} | Exp {r0.XpryDt}"]
    for tag, r, band in items:
        lines.append(fmt(r, tag, band))
    return "\n".join(lines)


def tg(text):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print(text); return
    for i in range(0, len(text), 3800):
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": text[i:i + 3800]}, timeout=30)


def tg_blocks(head_parts, blocks, limit=3800):
    msg = "\n\n".join(head_parts)
    for b in blocks:
        if len(msg) + len(b) + 2 > limit and msg:
            tg(msg); msg = ""
        msg = (msg + "\n\n" + b) if msg else b
    if msg:
        tg(msg)


def main():
    today = dt.date.today()
    if len(sys.argv) > 1:
        today = dt.date.fromisoformat(sys.argv[1])
    frames = load_frames(today)
    if not frames:
        print("No bhavcopy for", today); return
    day = frames[-1]["date"].iloc[0]
    n, hit = scan(frames)
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    cut = (day - dt.timedelta(days=10)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cut}
    by_stock, above = {}, set()
    for r in hit.itertuples():
        k = f"{r.TckrSymb}|{r.XpryDt}|{r.StrkPric}|{r.OptnTp}"
        last = seen.get(k)
        if last == day.isoformat():
            continue                      # same-day rerun: don't send twice
        tag = "REPEAT" if last else "NEW"
        seen[k] = day.isoformat()
        is_high = r.HghPric >= MAX_JUMP * r.wlow
        if is_high:
            above.add(r.TckrSymb)
        band = "ABOVE 2.5x" if is_high else "1.8x-2.5x"
        by_stock.setdefault(r.TckrSymb, []).append((tag, r, band))
    total = sum(len(v) for v in by_stock.values())
    head = f"FNO Jump80 | {day} | scanned {n} OTM options | alerts {total} in {len(by_stock)} stocks"
    parts = [head]
    if above:
        parts.append("ABOVE 2.5x stocks: " + ", ".join(sorted(above)))
    order = sorted(by_stock, key=lambda x: -max(i[1].jump for i in by_stock[x]))
    blocks = [stock_block(sym, by_stock[sym]) for sym in order]
    if not blocks:
        parts.append("Koi option weekly low se 80% jump nahi hua.")
    tg_blocks(parts, blocks)
    json.dump(seen, open(STATE, "w"))


if __name__ == "__main__":
    main()
