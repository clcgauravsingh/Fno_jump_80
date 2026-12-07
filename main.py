"""FNO-Jump80: EOD scan of F&O stock options (NSE Bhavcopy).
Alert when an OTM option (CE/PE, strike at least 10% away from spot) has traded at
>= 1.80 x its weekly low (last 5 sessions); >= 2.50 x goes in a separate 'ABOVE 2.5' section -> premium jumped ~80%+.
"""
import os, io, json, sys, zipfile, datetime as dt
import requests
import pandas as pd

URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d}_F_0000.csv.zip"
MIN_DIST = 0.10    # strike must be at least 10% away from spot (CE above, PE below)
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
    if MAX_DIST:
        ce &= t["StrkPric"] <= s * (1 + MAX_DIST) + e
        pe &= t["StrkPric"] >= s * (1 - MAX_DIST) - e
    t = t[ce | pe].join(low, on=key)
    hit = t[(t["wlow"] >= MIN_LOW) & (t["TtlTradgVol"] >= MIN_VOL)
            & (t["HghPric"] >= JUMP * t["wlow"])].copy()
    hit["jump"] = (hit["HghPric"] / hit["wlow"] - 1) * 100
    return len(t), hit.sort_values("jump", ascending=False)


def fmt(r):
    return (f"{r.TckrSymb} {int(r.StrkPric) if r.StrkPric == int(r.StrkPric) else r.StrkPric} "
            f"{r.OptnTp} ({r.XpryDt})\n"
            f"  Spot {r.UndrlygPric:.1f} | Wk low {r.wlow:.2f} -> High {r.HghPric:.2f} "
            f"(+{r.jump:.0f}%) | Close {r.ClsPric:.2f}\n"
            f"  Vol {int(r.TtlTradgVol)} | OI {int(r.OpnIntrst)}")


def tg(text):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print(text); return
    for i in range(0, len(text), 3800):
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": text[i:i + 3800]}, timeout=30)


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
    mid, high = [], []
    for r in hit.itertuples():
        k = f"{r.TckrSymb}|{r.XpryDt}|{r.StrkPric}|{r.OptnTp}"
        last = seen.get(k)
        if last == day.isoformat():
            continue                      # same-day rerun: don't send twice
        tag = "REPEAT" if last else "NEW"
        seen[k] = day.isoformat()
        (high if r.HghPric >= MAX_JUMP * r.wlow else mid).append((tag, r))
    head = f"FNO Jump80 | {day} | scanned {n} OTM options | alerts {len(mid) + len(high)}"
    parts = [head]
    if mid:
        parts.append("=== 1.8x to 2.5x (80% to 150% jump) ===\n\n"
                     + "\n\n".join(f"[{t}] " + fmt(r) for t, r in mid))
    if high:
        parts.append("=== ABOVE 2.5x (150%+ jump) ===\n"
                     + ", ".join(sorted({r.TckrSymb for _, r in high})) + "\n\n"
                     + "\n\n".join(f"[{t}] " + fmt(r) for t, r in high))
    if not (mid or high):
        parts.append("Koi option weekly low se 80% jump nahi hua.")
    tg("\n\n".join(parts))
    json.dump(seen, open(STATE, "w"))


if __name__ == "__main__":
    main()
