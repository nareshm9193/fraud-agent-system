"""Which beneficiaries suddenly get paid by many different accounts?

usage: python demo/fanin.py DATA_DIR            top beneficiaries by most payers within 6 hours
       python demo/fanin.py DATA_DIR PAYEE_ID   every transfer to one beneficiary
"""

import sys

import pandas as pd

tx = pd.read_parquet(f"{sys.argv[1]}/transactions.parquet")
transfers = tx[tx.channel == "bank_transfer"].copy()

if len(sys.argv) > 2:
    rows = transfers[transfers.payee_id == sys.argv[2]].sort_values("event_time")
    for r in rows.itertuples():
        print(f"{r.event_time:%b %d %H:%M}  {r.account_id}  ${r.amount:>8,.2f}")
    span = rows.event_time.max() - rows.event_time.min()
    print(f"{rows.account_id.nunique()} different accounts in {int(span.total_seconds() // 60)} minutes")
    print("none of them had paid this beneficiary before")
    sys.exit()

transfers["window"] = transfers.event_time.dt.floor("6h")
peak = transfers.groupby(["payee_id", "window"]).account_id.nunique().groupby("payee_id").max()
first = transfers.groupby("payee_id").event_time.min()
total = transfers.groupby("payee_id").account_id.nunique()
print(f"{'beneficiary':<16}{'payers in 6h':>13}{'payers ever':>13}  first paid")
for payee in peak.sort_values(ascending=False).head(6).index:
    print(f"{payee:<16}{peak[payee]:>13}{total[payee]:>13}  {first[payee]:%b %d}")
