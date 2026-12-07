import datetime as dt, pandas as pd
import main

def row(day, strike, tp, hi, lo, sym="ABC", spot=1000.0, vol=500):
    return dict(TckrSymb=sym, XpryDt="2026-12-30", StrkPric=strike, OptnTp=tp,
                HghPric=hi, LwPric=lo, ClsPric=hi, UndrlygPric=spot,
                TtlTradgVol=vol, OpnIntrst=1000, date=day)

def frames(rows_by_day):
    base = dt.date(2026, 12, 1)
    return [pd.DataFrame(r).assign(date=base + dt.timedelta(days=i)) for i, r in enumerate(rows_by_day)]

def test_trigger_and_filters():
    d = [[row(0, 1040, "CE", 10, 8), row(0, 960, "PE", 10, 8), row(0, 1100, "CE", 10, 8),
          row(0, 1040, "PE", 10, 8)] for _ in range(4)]
    d.append([row(0, 1040, "CE", 15, 9),    # 15 >= 1.8*8 -> HIT
              row(0, 960, "PE", 12, 8),     # 12 < 14.4 -> no
              row(0, 1100, "CE", 30, 8),    # 10% away -> outside band
              row(0, 1040, "PE", 30, 8),    # PE above spot = ITM -> skip
              row(0, 1020, "CE", 25, 8)])   # 25 >= 2.5*8 -> ABOVE 2.5 section
    n, hit = main.scan(frames(d))
    assert n == 3
    assert list(zip(hit.StrkPric, hit.OptnTp)) == [(1020, "CE"), (1040, "CE")]
    assert (hit.HghPric >= main.MAX_JUMP * hit.wlow).tolist() == [True, False]
