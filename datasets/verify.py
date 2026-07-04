"""Quick verification that all planted issues and leaks are present."""
import xml.etree.ElementTree as ET
from collections import Counter

import pandas as pd

customers = pd.read_csv("datasets/clean/customers.csv")
fg        = pd.read_csv("datasets/clean/fg_skus.csv")
vendors   = pd.read_csv("datasets/clean/vendors.csv")
bank      = pd.read_csv("datasets/clean/bank_reconciliation.csv")
wip       = pd.read_csv("datasets/clean/wip_inventory.csv")
scrap     = pd.read_csv("datasets/clean/scrap_log.csv")
ar        = pd.read_csv("datasets/clean/ar_payments.csv")
purch     = pd.read_csv("datasets/clean/purchases.csv")
rm        = pd.read_csv("datasets/clean/rm_skus.csv")

print("=== CLEAN CSV — SHOULD HAVE ZERO DQ ISSUES ===")
no_gst_clean = customers[customers["gstin"].isna()]
print(f"DQ-4 null GSTINs in clean CSV:   {len(no_gst_clean)} (expect 0)")

zero_cost_clean = fg[fg["unit_cost"] == 0]
print(f"DQ-5 zero unit_cost in clean CSV: {len(zero_cost_clean)} (expect 0)")

incomplete = bank[~bank["is_complete"]]
print(f"DQ-3 incomplete bank rec:         {list(incomplete['period'])} (expect ['2024-10'])")

print()
print("=== MESSY XML — ALL 5 DQ ISSUES MUST BE PRESENT ===")

tree_p = ET.parse("datasets/messy/tally_purchases.xml")
rates  = [e.text for e in tree_p.findall(".//RATE")]
blank  = sum(1 for r in rates if not r or r.strip() == "")
print(f"DQ-2 blank RATE elements:   {blank}/{len(rates)} = {blank/max(len(rates),1)*100:.1f}% (expect ~14%)")

names = [e.text for e in tree_p.findall(".//PARTYLEDGERNAME")]
ts_variants = [n for n in names if n and ("Tata" in n or "T.S." in n or "TATA" in n)]
print(f"DQ-1 Tata Steel variants:   {dict(Counter(ts_variants))}")

tree_s = ET.parse("datasets/messy/tally_sales.xml")
all_gstin = [e.text for e in tree_s.findall(".//PARTYGSTIN")]
blank_gstin = sum(1 for g in all_gstin if not g or g.strip() == "")
print(f"DQ-4 blank PARTYGSTIN:       {blank_gstin} entries across sales XML (expect > 0 for 3 customers)")

tree_st = ET.parse("datasets/messy/tally_stock_items.xml")
stock_items = tree_st.findall(".//STOCKITEM")
zero_std_cost = [
    item.get("NAME") for item in stock_items
    if item.find("STANDARDCOST") is not None
    and item.find("STANDARDCOST").text == "0.0"
]
print(f"DQ-5 zero STANDARDCOST:      {len(zero_std_cost)} SKUs (expect 12) -> {zero_std_cost[:3]}...")

print()
print("=== PROFIT LEAKS (in clean CSV) ===")
print(f"PL-1 avg WIP days: {wip['wip_days'].mean():.0f} (expect 43 vs benchmark 14)")

neg = fg[fg["has_negative_cm"]]
for _, s in neg.iterrows():
    print(f"PL-2 {s['sku_id']} {s['name']}: price={s['list_price']}, cost={s['std_cost']}, CM={s['list_price']-s['std_cost']:.0f}")

dso = ar.groupby("customer_tier")["days_outstanding"].mean().round(1)
print(f"PL-3 avg DSO by tier -> {dict(dso)} (expect C~78)")

merged = purch.merge(rm[["sku_id", "commodity_index_price"]], on="sku_id")
merged["dev"] = merged["unit_price"] / merged["commodity_index_price"] - 1
vdev = merged.groupby("vendor_id")["dev"].mean().sort_values(ascending=False)
print(f"PL-4 top vendor price deviation: {vdev.index[0]} = +{vdev.iloc[0]*100:.1f}% (expect VEN002 ~+11%)")

print()
print("=== NEW LEAKS PL-5 / PL-6 / PL-7 ===")
non_filer_vends = vendors[vendors["is_gst_non_filer"]]
print(f"PL-5 GST non-filer vendors: {list(non_filer_vends['vendor_id'])} (expect 4)")
itc_blocked_rows = purch[~purch["itc_eligible"]]
blocked_itc = itc_blocked_rows["amount"].sum() / 3 * 0.18
print(f"PL-5 annual blocked ITC: Rs.{blocked_itc/1000:.1f}K (expect Rs.400-700K)")

emg = purch[purch["is_emergency"]]
emg_pct = len(emg) / len(purch) * 100
emg_impact = emg["amount"].sum() / 3 * 0.08
print(f"PL-6 emergency POs: {emg_pct:.1f}% = {len(emg)} rows (expect ~12%)")
print(f"PL-6 annual premium cost: Rs.{emg_impact/1000:.1f}K (expect Rs.1200-1600K)")

excess_scrap = scrap["excess_scrap_value"].sum() / 3
avg_actual = scrap["actual_scrap_pct"].mean() * 100
print(f"PL-7 avg actual scrap: {avg_actual:.2f}% vs std 2.0% (expect ~3.1%)")
print(f"PL-7 annual excess scrap: Rs.{excess_scrap/1000:.1f}K (expect Rs.1400-2000K)")

from pandas import read_csv as _rc
_rev_annual = _rc("datasets/clean/sales.csv")["amount"].sum() / 3   # rupees
_rev_k = _rev_annual / 1000                                           # thousands
spec4 = 1955.3 + 555.2 + 318.7 + 2078.1
new3  = blocked_itc/1000 + emg_impact/1000 + excess_scrap/1000
grand = spec4 + new3
print()
print(f"TOTAL: §3.1 four leaks = Rs.{spec4:.0f}K ({spec4/_rev_k:.2%}) + new three = Rs.{new3:.0f}K -> Grand Rs.{grand:.0f}K ({grand/_rev_k:.2%})")
