import datetime as dt, pandas as pd
import main

def row(strike, tp, hi, lo, sym="ABC", spot=1000.0, vol=500):
    return dict(TckrSymb=sym, XpryDt="2026-12-30", StrkPric=strike, OptnTp=tp,
                HghPric=hi, LwPric=lo, ClsPric=hi, UndrlygPric=spot,
                TtlTradgVol=vol, OpnIntrst=1000)

def frames(days):
    base = dt.date(2026, 12, 1)
    return [pd.DataFrame(r).assign(date=base + dt.timedelta(days=i)) for i, r in enumerate(days)]

def test_min_5pct_distance():
    main.MIN_DIST = 0.05   # test is written for 5%
    main.STRIKE_STEP = None
    old = [row(1040, "CE", 10, 8), row(1060, "CE", 10, 8), row(1050, "CE", 10, 8),
           row(960, "PE", 10, 8), row(940, "PE", 10, 8), row(950, "PE", 10, 8),
           row(1100, "CE", 10, 8), row(1060, "PE", 10, 8)]
    new = [row(1040, "CE", 30, 9),    # only 4% away -> skipped
           row(1060, "CE", 15, 9),    # 6% away, 15 >= 14.4 -> HIT (1.8-2.5x)
           row(1050, "CE", 15, 9),    # exactly 5% -> HIT
           row(960, "PE", 30, 8),     # 4% away -> skipped
           row(940, "PE", 12, 8),     # 6% away but 12 < 14.4 -> no
           row(950, "PE", 25, 8),     # exactly 5% away, 25 >= 20 -> HIT (ABOVE 2.5)
           row(1100, "CE", 10, 8),    # no jump
           row(1060, "PE", 30, 8)]    # PE above spot = ITM -> skipped
    n, hit = main.scan(frames([old] * 4 + [new]))
    got = sorted(zip(hit.StrkPric, hit.OptnTp))
    assert got == [(950, "PE"), (1050, "CE"), (1060, "CE")], got
    assert n == 5   # 1060CE, 1050CE, 1100CE, 940PE, 950PE pass the distance filter

def test_strike_step_50():
    main.MIN_DIST = 0.07
    main.STRIKE_STEP = 50
    old = [row(k, tp, 10, 8) for k, tp in [(1100, "CE"), (1075, "CE"), (1150, "CE"), (1120, "CE"), (900, "PE"), (925, "PE"), (850, "PE")]]
    new = [row(k, tp, 15, 8) for k, tp in [(1100, "CE"), (1075, "CE"), (1150, "CE"), (1120, "CE"), (900, "PE"), (925, "PE"), (850, "PE")]]
    n, hit = main.scan(frames([old] * 4 + [new]))
    assert sorted(zip(hit.StrkPric, hit.OptnTp)) == [(850, "PE"), (900, "PE"), (1100, "CE"), (1150, "CE")]

if __name__ == "__main__":
    test_min_5pct_distance(); test_strike_step_50(); print("OK")
