import pandas as pd
import numpy as np
from datetime import date, timedelta
import random

np.random.seed(42)
random.seed(42)

# ================================================================
# CONFIGURATION
# ================================================================
TOTAL_REV = 36700000
FY = [(2026, 4), (2026, 5), (2026, 6), (2026, 7), (2026, 8), (2026, 9),
      (2026, 10), (2026, 11), (2026, 12), (2027, 1), (2027, 2), (2027, 3)]
DAYS_IN = [30, 31, 30, 31, 31, 30, 31, 30, 31, 31, 28, 31]
MPCT = np.array([7, 7, 6.5, 6, 6, 6.5, 8, 9.5, 10, 10, 9.5, 8], dtype=float)
MPCT /= MPCT.sum()
GST = 0.18
SNAP = date(2027, 3, 31)

def mi(y, m):
    return FY.index((y, m))

def month_end(y, m):
    return date(y, m, DAYS_IN[mi(y, m)])

def rand_date(y, m):
    return date(y, m, random.randint(1, DAYS_IN[mi(y, m)]))

ADR = {FY[i]: v for i, v in enumerate(
    [3500, 3500, 3200, 3000, 3000, 3200, 4000, 4500, 5000, 4500, 4500, 4000])}

rev_tgt = {}
for i, (y, m) in enumerate(FY):
    b = TOTAL_REV * MPCT[i]
    rev_tgt[(y, m)] = {'Rooms': b * 0.60, 'Restaurant': b * 0.20,
                        'Banquet': b * 0.15, 'Other': b * 0.05}

R_CH = {'Direct': 0.25, 'Walk-in': 0.15, 'Corporate': 0.35, 'OTA': 0.25}
O_CH = {'Direct': 0.50, 'Walk-in': 0.30, 'Corporate': 0.15, 'OTA': 0.05}

CORP = [('CUST-C01', 'Tata Consultancy Services'), ('CUST-C02', 'Infosys Ltd'),
        ('CUST-C03', 'Reliance Industries'), ('CUST-C04', 'Wipro Ltd'),
        ('CUST-C05', 'HDFC Bank Ltd'), ('CUST-C06', 'Mahindra & Mahindra')]
OTA_C = [('CUST-O01', 'MakeMyTrip'), ('CUST-O02', 'Goibibo'),
         ('CUST-O03', 'Booking.com')]
DIR_C = [('CUST-D01', 'Sharma Associates'), ('CUST-D02', 'Patel Enterprises'),
         ('CUST-D03', 'Gupta & Sons')]
WALKIN = ['Rajesh Kumar', 'Priya Sharma', 'Amit Patel', 'Sneha Desai',
          'Vikram Singh', 'Anita Joshi', 'Rahul Mehta', 'Kavita Reddy',
          'Suresh Nair', 'Deepa Iyer', 'Arjun Kapoor', 'Meera Shah',
          'Kiran Rao', 'Sanjay Verma', 'Pooja Malhotra', 'Manish Gupta',
          'Ritu Saxena', 'Harsh Vardhan', 'Neha Agarwal', 'Dinesh Karthik']

def get_cust(ch):
    if ch == 'Corporate':
        return random.choice(CORP)
    if ch == 'OTA':
        return random.choice(OTA_C)
    if ch == 'Direct':
        return random.choice(DIR_C)
    return (f'W{random.randint(1000, 9999)}', random.choice(WALKIN))

def split_amount(target, n):
    if n <= 0:
        return []
    raw = np.random.dirichlet(np.ones(n))
    parts = [round(target * r, 2) for r in raw]
    parts[-1] = round(target - sum(parts[:-1]), 2)
    return parts

# ================================================================
# 1. VENDOR MASTER  (duplicate: VEND003 & VEND006 share bank_account)
# ================================================================
vendor_master = pd.DataFrame([
    ('VEND001', 'Fresh Farms Produce', '27AABCF1234A1Z5', 'HDFC00012345678'),
    ('VEND002', 'Metro Wholesale Traders', '27AABCM5678B2Z3', 'ICIC00023456789'),
    ('VEND003', 'Shree Balaji Traders', '27AABCS9012C3Z1', 'SBI00034567890'),
    ('VEND004', 'Pure Spices Pvt Ltd', '27AABCP3456D4Z9', 'PNB00045678901'),
    ('VEND005', 'Dairy Fresh Supplies', '27AABCD7890E5Z7', 'BOB00056789012'),
    ('VEND006', 'Shri Balaji Trading Co', '27AABCS9999F6Z4', 'SBI00034567890'),
    ('VEND007', 'Beverages Unlimited', '27AABCB2345G7Z2', 'HDFC00067890123'),
    ('VEND008', 'Meat & Seafood Co', '27AABCM6789H8Z0', 'ICIC00078901234'),
    ('VEND009', 'Bakery World', '27AABCB0123I9Z8', 'SBI00089012345'),
    ('VEND010', 'City Gas Agency', '27AABCC4567J0Z6', 'PNB00090123456'),
    ('VEND011', 'State Electricity Board', '27AABCE8901K1Z4', 'BOB00101234567'),
    ('VEND012', 'Municipal Water Supply', '27AABCW2345L2Z2', 'HDFC00112345678'),
    ('VEND013', 'Quick Fix Maintenance', '27AABCQ6789M3Z0', 'ICIC00123456789'),
    ('VEND014', 'Clean Sweep Services', '27AABCS0123N4Z8', 'SBI00134567890'),
    ('VEND015', 'Fresh Linen Laundry', '27AABCL4567O5Z6', 'PNB00145678901'),
    ('VEND016', 'MakeMyTrip India Ltd', '27AABCM8901P6Z4', 'HDFC00156789012'),
    ('VEND017', 'Goibibo India Pvt Ltd', '27AABCN2345Q7Z2', 'ICIC00167890123'),
    ('VEND018', 'Hotel Supplies India', '27AABCO6789R8Z0', 'SBI00178901234'),
    ('VEND019', 'Tech Solutions Pvt Ltd', '27AABCT0123S9Z8', 'BOB00189012345'),
    ('VEND020', 'Pest Control Services', '27AABCU4567T0Z6', 'HDFC00190123456'),
    ('VEND021', 'Swachh Housekeeping', '27AABCV8901U1Z4', 'ICIC00201234567'),
    ('VEND022', 'Security Plus Agency', '27AABCW2345V2Z2', 'SBI00212345678'),
], columns=['vendor_id', 'vendor_name', 'gstin', 'bank_account'])

# ================================================================
# 2. EMPLOYEES
# ================================================================
employees = pd.DataFrame([
    ('EMP001', 'Rajesh Sharma', 'Front Office', 35000),
    ('EMP002', 'Priya Nair', 'Front Office', 30000),
    ('EMP003', 'Amit Desai', 'Front Office', 28000),
    ('EMP004', 'Sneha Kulkarni', 'Front Office', 27000),
    ('EMP005', 'Suresh Patil', 'Housekeeping', 22000),
    ('EMP006', 'Lakshmi Iyer', 'Housekeeping', 20000),
    ('EMP007', 'Manoj Kumar', 'Housekeeping', 21000),
    ('EMP008', 'Geeta Devi', 'Housekeeping', 19000),
    ('EMP009', 'Ramesh Jadhav', 'Housekeeping', 20000),
    ('EMP010', 'Sunita Pawar', 'Housekeeping', 19000),
    ('EMP011', 'Vijay More', 'Housekeeping', 21000),
    ('EMP012', 'Ashok Shinde', 'Housekeeping', 20000),
    ('EMP013', 'Chef Sanjay', 'Kitchen', 45000),
    ('EMP014', 'Ravi Cook', 'Kitchen', 25000),
    ('EMP015', 'Deepak Helper', 'Kitchen', 18000),
    ('EMP016', 'Sachin Helper', 'Kitchen', 17000),
    ('EMP017', 'Mohammed Asif', 'Kitchen', 22000),
    ('EMP018', 'Ramesh Waiter', 'F&B Service', 20000),
    ('EMP019', 'Pooja Waitress', 'F&B Service', 19000),
    ('EMP020', 'Ajay Bartender', 'F&B Service', 22000),
    ('EMP021', 'Sunil Steward', 'F&B Service', 18000),
    ('EMP022', 'Mohan Repair', 'Maintenance', 25000),
    ('EMP023', 'Ganesh Electric', 'Maintenance', 23000),
    ('EMP024', 'Meena Accounts', 'Accounts', 30000),
    ('EMP025', 'Vikram Admin', 'Administration', 35000),
    ('EMP026', 'Balu Guard', 'Security', 18000),
    ('EMP027', 'Ravi Guard', 'Security', 17000),
    ('EMP028', 'Srinivas GM', 'Management', 80000),
], columns=['employee_id', 'name', 'department', 'monthly_salary'])

# ================================================================
# 3. SALES REGISTER  (includes 2 unauthorized discount room invoices)
# ================================================================
sales_rows = []
inv_counter = [0]
# Track unauthorized discount invoices
unauth_discount_invs = set()
# Track banquet invoices for later linkage
banquet_inv_map = {}  # invoice_no -> amount_excl_gst

# Pre-plant the 2 unauthorized discount invoices
# Discount 1: Dec 2026, Corporate, 10 nights, ADR=5000, billed 3000/n = 30000
# Discount 2: Jan 2027, OTA, 15 nights, ADR=4500, billed 3200/n = 48000
unauth_specs = {
    (2026, 12): {'channel': 'Corporate', 'nights': 10, 'adr': 5000,
                 'disc_rate': 3000, 'amount': 30000.00},
    (2027, 1):  {'channel': 'OTA', 'nights': 15, 'adr': 4500,
                 'disc_rate': 3200, 'amount': 48000.00},
}

for i, (y, m) in enumerate(FY):
    for stream in ['Rooms', 'Restaurant', 'Banquet', 'Other']:
        tgt_incl = rev_tgt[(y, m)][stream]
        tgt_excl = round(tgt_incl / 1.18, 2)
        ch_map = R_CH if stream == 'Rooms' else O_CH
        channels = list(ch_map.keys())
        ch_pcts = list(ch_map.values())

        for ch, cp in zip(channels, ch_pcts):
            ch_tgt = round(tgt_excl * cp, 2)
            if ch_tgt < 100:
                continue

            # Check if this is an unauthorized discount slot
            is_unauth = False
            if stream == 'Rooms' and (y, m) in unauth_specs:
                spec = unauth_specs[(y, m)]
                if ch == spec['channel']:
                    is_unauth = True
                    disc_amt = spec['amount']
                    ch_tgt -= disc_amt  # reduce from normal allocation

            if stream == 'Rooms':
                n_inv = random.choice([3, 4, 5])
            elif stream == 'Banquet':
                n_inv = random.choice([2, 3])
            else:
                n_inv = random.choice([3, 4, 5])

            if ch_tgt < 50:
                n_inv = max(n_inv - 1, 1)

            amts = split_amount(ch_tgt, n_inv)

            for amt in amts:
                inv_counter[0] += 1
                inv_no = f'INV{y}{m:02d}{inv_counter[0]:04d}'
                d = rand_date(y, m)
                gst_a = round(amt * GST, 2)
                cid, cname = get_cust(ch)
                sales_rows.append({
                    'invoice_date': d, 'invoice_no': inv_no,
                    'customer_id': cid, 'customer_name': cname,
                    'channel': ch, 'amount': amt, 'gst_amount': gst_a,
                    '_stream': stream
                })
                if stream == 'Banquet':
                    banquet_inv_map[inv_no] = amt

            # Add the unauthorized discount invoice
            if is_unauth:
                inv_counter[0] += 1
                inv_no = f'INV{y}{m:02d}{inv_counter[0]:04d}'
                d = rand_date(y, m)
                spec = unauth_specs[(y, m)]
                gst_a = round(disc_amt * GST, 2)
                cid, cname = get_cust(ch)
                sales_rows.append({
                    'invoice_date': d, 'invoice_no': inv_no,
                    'customer_id': cid, 'customer_name': cname,
                    'channel': ch, 'amount': disc_amt, 'gst_amount': gst_a,
                    '_stream': 'Rooms'
                })
                unauth_discount_invs.add(inv_no)

sales_df = pd.DataFrame(sales_rows)
sales_register = sales_df.drop(columns=['_stream']).copy()

# ================================================================
# 4. BANQUET EVENTS  (2 events with billed_amount > revenue_posted)
# ================================================================
banquet_invs = sales_df[sales_df['_stream'] == 'Banquet'].reset_index(drop=True)
shortfall_indices = np.random.choice(
    len(banquet_invs),
    size=2,
    replace=False
)
shortfall_events = []

banquet_events_rows = []
for idx, row in banquet_invs.iterrows():
    ev_id = f'EVT{row["invoice_date"].year}{row["invoice_date"].month:02d}{idx+1:03d}'
    billed = row['amount'] + row['gst_amount']
    if idx in shortfall_indices:
        shortfall_pct = random.uniform(0.12, 0.22)
        posted = round(billed * (1 - shortfall_pct), 2)
        shortfall_events.append((ev_id, billed, posted, round(billed - posted, 2)))
    else:
        posted = billed
    banquet_events_rows.append({
        'event_id': ev_id, 'event_date': row['invoice_date'],
        'billed_amount': billed, 'revenue_posted': posted
    })

banquet_events = pd.DataFrame(banquet_events_rows)

# ================================================================
# 5. PURCHASE REGISTER  (duplicate bill_no + 3 GRN cutoff hints)
# ================================================================
# F&B revenue total
fb_rev = sum(rev_tgt[ym]['Restaurant'] + rev_tgt[ym]['Banquet'] for ym in FY)
fb_cost_target = round(fb_rev * 0.446, 2)  # 44.6% cost ratio

# F&B vendor purchase distribution
fb_vendors = ['VEND001', 'VEND002', 'VEND003', 'VEND004', 'VEND005',
              'VEND006', 'VEND007', 'VEND008', 'VEND009', 'VEND018']
fb_items = ['Vegetables', 'Groceries', 'Spices & Dry Goods', 'Spices & Dry Goods',
            'Dairy Products', 'Spices & Dry Goods', 'Beverages', 'Meat & Seafood',
            'Bakery Items', 'Hotel Supplies']
fb_splits = np.random.dirichlet(np.ones(len(fb_vendors)))
fb_splits /= fb_splits.sum()

purchase_rows = []
bill_counter = [0]
dup_bill_no = None  # will be set for duplicate issue
grn_cutoff_bills = []  # (bill_no, grn_ref)

# Monthly F&B purchases
for i, (y, m) in enumerate(FY):
    month_fb = round(fb_cost_target / 1.18 * MPCT[i], 2)
    month_fb_incl = round(month_fb * 1.18, 2)
    # Split across vendors
    vendor_amts = split_amount(month_fb, len(fb_vendors))

    for vi, (vid, vitem) in enumerate(zip(fb_vendors, fb_items)):
        amt = vendor_amts[vi]
        bill_counter[0] += 1
        bn = f'BIL{y}{m:02d}{bill_counter[0]:04d}'
        d = rand_date(y, m)
        gst_a = round(amt * GST, 2)
        vname = vendor_master[vendor_master['vendor_id'] == vid]['vendor_name'].values[0]
        purchase_rows.append({
            'bill_date': d, 'bill_no': bn, 'vendor_id': vid,
            'vendor_name': vname, 'item': vitem,
            'amount': amt, 'gst_amount': gst_a, '_category': 'F&B'
        })

# Non-F&B purchases
non_fb_purchases = [
    ('VEND010', 'City Gas Agency', 'LPG / Gas Supply', 48000, 'Utilities'),
    ('VEND011', 'State Electricity Board', 'Electricity Bill', 1500000, 'Utilities'),
    ('VEND012', 'Municipal Water Supply', 'Water Bill', 360000, 'Utilities'),
    ('VEND013', 'Quick Fix Maintenance', 'Repairs & Maintenance', 800000, 'Maintenance'),
    ('VEND014', 'Clean Sweep Services', 'Deep Cleaning Contract', 240000, 'Housekeeping'),
    ('VEND015', 'Fresh Linen Laundry', 'Laundry Services', 500000, 'Laundry'),
    ('VEND016', 'MakeMyTrip India Ltd', 'OTA Commission', 660000, 'OTA Commission'),
    ('VEND017', 'Goibibo India Pvt Ltd', 'OTA Commission', 440000, 'OTA Commission'),
    ('VEND018', 'Hotel Supplies India', 'Cleaning Supplies', 180000, 'Housekeeping'),
    ('VEND019', 'Tech Solutions Pvt Ltd', 'PMS Software License', 120000, 'IT'),
    ('VEND020', 'Pest Control Services', 'Pest Control Contract', 96000, 'Maintenance'),
    ('VEND021', 'Swachh Housekeeping', 'Housekeeping Supplies', 200000, 'Housekeeping'),
    ('VEND022', 'Security Plus Agency', 'Security Services', 432000, 'Security'),
]

for vid, vname, item, annual_amt, cat in non_fb_purchases:
    monthly = split_amount(annual_amt, 12)
    for i, (y, m) in enumerate(FY):
        amt = round(monthly[i] / 1.18, 2)
        bill_counter[0] += 1
        bn = f'BIL{y}{m:02d}{bill_counter[0]:04d}'
        d = rand_date(y, m)
        gst_a = round(amt * GST, 2)
        purchase_rows.append({
            'bill_date': d, 'bill_no': bn, 'vendor_id': vid,
            'vendor_name': vname, 'item': item,
            'amount': amt, 'gst_amount': gst_a, '_category': cat
        })

purchase_df = pd.DataFrame(purchase_rows)
purchase_register = purchase_df.drop(columns=['_category']).copy()

# ---- Plant duplicate invoice: same bill_no in May and Nov ----
dup_base = purchase_df.iloc[10].copy()
dup_bill_no = dup_base['bill_no']  # e.g. BIL202605xxxx
dup_nov = dup_base.copy()
dup_nov['bill_date'] = date(2026, 11, 15)
dup_nov['bill_no'] = dup_bill_no  # SAME bill_no
purchase_df = pd.concat([purchase_df, pd.DataFrame([dup_nov])], ignore_index=True)
purchase_register = purchase_df.drop(columns=['_category']).copy()

# ---- Plant 3 GRN cutoff cases: goods received prev month, bill_date next month ----
grn_cutoff_indices = [5, 20, 45]
for gc_idx in grn_cutoff_indices:
    row = purchase_df.iloc[gc_idx].copy()
    y, m = row['bill_date'].year, row['bill_date'].month
    # Previous month inside this financial year
    if (y, m) == FY[0]:
        # First month of dataset (Apr 2026)
        grn_y, grn_m = y, m
    elif m == 1:
        grn_y, grn_m = y - 1, 12
    else:
        grn_y, grn_m = y, m - 1
    grn_day = min(DAYS_IN[mi(grn_y, grn_m)], 28)
    grn_ref = f'GRN{grn_y}{grn_m:02d}{grn_day:02d}'
    grn_cutoff_bills.append((row['bill_no'], grn_ref))

purchase_register = purchase_df.drop(columns=['_category']).copy()

# ================================================================
# 6. INVENTORY
# ================================================================
inv_items = [
    ('ITM001', 'Rice (Basmati)', 'Groceries', 200, 'kg', 120),
    ('ITM002', 'Cooking Oil', 'Groceries', 100, 'ltr', 180),
    ('ITM003', 'Atta (Wheat Flour)', 'Groceries', 150, 'kg', 45),
    ('ITM004', 'Sugar', 'Groceries', 80, 'kg', 55),
    ('ITM005', 'Tea Leaves', 'Beverages', 30, 'kg', 600),
    ('ITM006', 'Coffee Beans', 'Beverages', 20, 'kg', 800),
    ('ITM007', 'Cold Drinks (crates)', 'Beverages', 50, 'crate', 500),
    ('ITM008', 'Spices Mix', 'Spices', 40, 'kg', 400),
    ('ITM009', 'Garam Masala', 'Spices', 15, 'kg', 700),
    ('ITM010', 'Turmeric Powder', 'Spices', 10, 'kg', 350),
    ('ITM011', 'Bed Linen Sets', 'Housekeeping', 60, 'set', 1200),
    ('ITM012', 'Bath Towels', 'Housekeeping', 100, 'pcs', 400),
    ('ITM013', 'Pillow Covers', 'Housekeeping', 120, 'pcs', 150),
    ('ITM014', 'Floor Cleaner', 'Housekeeping', 24, 'ltr', 250),
    ('ITM015', 'Toilet Cleaning Liquid', 'Housekeeping', 36, 'ltr', 200),
    ('ITM016', 'Hand Wash', 'Housekeeping', 48, 'ltr', 180),
    ('ITM017', 'Detergent Powder', 'Housekeeping', 50, 'kg', 120),
    ('ITM018', 'Glass Cleaner', 'Housekeeping', 12, 'ltr', 220),
    ('ITM019', 'Shampoo (guest)', 'Amenities', 500, 'bottle', 35),
    ('ITM020', 'Body Lotion (guest)', 'Amenities', 500, 'bottle', 40),
    ('ITM021', 'Soap (guest)', 'Amenities', 600, 'pcs', 20),
    ('ITM022', 'Tissue Boxes', 'Amenities', 300, 'box', 30),
    ('ITM023', 'Mineral Water (cases)', 'Beverages', 100, 'case', 300),
    ('ITM024', 'Fresh Juice Concentrate', 'Beverages', 20, 'ltr', 450),
    ('ITM025', 'Milk Powder', 'Dairy', 25, 'kg', 500),
    ('ITM026', 'Butter', 'Dairy', 15, 'kg', 550),
    ('ITM027', 'Cheese', 'Dairy', 10, 'kg', 700),
    ('ITM028', 'Curds', 'Dairy', 20, 'ltr', 60),
    ('ITM029', 'Baking Flour', 'Bakery', 30, 'kg', 50),
    ('ITM030', 'Yeast', 'Bakery', 5, 'kg', 300),
]

inv_rows = []
for iid, iname, cat, open_q, unit, ucost in inv_items:
    purch_q = random.randint(int(open_q * 0.5), int(open_q * 1.2))
    cons_q = random.randint(int(open_q * 0.4), int((open_q + purch_q) * 0.85))
    close_q = open_q + purch_q - cons_q
    if close_q < 0:
        cons_q = open_q + purch_q
        close_q = 0
    inv_rows.append({
        'item_id': iid, 'item_name': iname, 'category': cat,
        'opening_qty': open_q, 'purchases_qty': purch_q,
        'consumption_qty': cons_q, 'closing_qty': close_q,
        'unit_cost': ucost, 'value': round(close_q * ucost, 2)
    })

inventory = pd.DataFrame(inv_rows)

# ================================================================
# 7. ATTENDANCE  (3 mismatches: near-zero days but paid full)
# ================================================================
mismatch_emps = ['EMP005', 'EMP009', 'EMP015']  # Suresh Patil, Ramesh Jadhav, Deepak Helper
mismatch_months = [(2026, 7), (2026, 11), (2027, 2)]  # one per emp

att_rows = []
for _, emp in employees.iterrows():
    eid = emp['employee_id']
    for i, (y, m) in enumerate(FY):
        dim = DAYS_IN[i]
        if eid in mismatch_emps:
            mm_idx = mismatch_emps.index(eid)
            if (y, m) == mismatch_months[mm_idx]:
                dp = random.choice([0, 1, 2])
            else:
                dp = random.randint(int(dim * 0.85), dim)
        else:
            dp = random.randint(int(dim * 0.85), dim)
        att_rows.append({
            'employee_id': eid, 'month': f'{y}-{m:02d}',
            'days_present': dp, 'days_in_month': dim
        })

attendance = pd.DataFrame(att_rows)

# ================================================================
# 8. AR AGING  (DSO on Corp/OTA climbs ~14 → ~91 days)
# ================================================================
# Collection rates for Corp/OTA credit invoices by month (fraction NOT collected)
corp_ota_out_pct = [0.03, 0.04, 0.06, 0.09, 0.13, 0.18,
                    0.27, 0.42, 0.62, 0.82, 0.94, 0.99]
direct_out_pct = [0.05] * 12

ar_rows = []
for i, (y, m) in enumerate(FY):
    month_sales = sales_df[
        (sales_df['_stream'] == 'Rooms') &
        (sales_df['invoice_date'].apply(lambda d: (d.year, d.month) == (y, m)))
    ]
    for _, row in month_sales.iterrows():
        ch = row['channel']
        if ch == 'Walk-in':
            continue
        total = row['amount'] + row['gst_amount']
        if ch in ('Corporate', 'OTA'):
            out_pct = corp_ota_out_pct[i]
            terms = 30 if ch == 'Corporate' else 15
        else:
            out_pct = direct_out_pct[i]
            terms = 15

        if random.random() < out_pct:
            inv_d = row['invoice_date']
            due_d = inv_d + timedelta(days=terms)
            days_over = (SNAP - due_d).days
            if days_over < 0:
                days_over = 0
            if days_over <= 30:
                bucket = '0-30'
            elif days_over <= 60:
                bucket = '31-60'
            elif days_over <= 90:
                bucket = '61-90'
            else:
                bucket = '90+'
            ar_rows.append({
                'customer_id': row['customer_id'],
                'customer_name': row['customer_name'],
                'invoice_no': row['invoice_no'],
                'invoice_date': inv_d,
                'due_date': due_d,
                'amount': round(total, 2),
                'days_overdue': days_over,
                'bucket': bucket
            })

ar_aging = pd.DataFrame(ar_rows)

# ================================================================
# 8b. INVOICE PAYMENT RESOLUTION  (labels for predictive models)
# ================================================================
# Adds payment_date + days_to_pay to sales_register WITHOUT changing any
# existing sheet, planted issue, or the ledger balance. Placed AFTER
# ar_aging so "open" invoices are exactly those in ar_aging.
#   - Open invoices (present in ar_aging): payment_date/days_to_pay = blank.
#   - Settled invoices: paid date driven by the CUSTOMER (some customers are
#     reliably slow, some fast). Channel is NOT the driver. The chronically
#     slow customers here match those that dominate ar_aging, so "slow in
#     ar_aging" and "slow in settled history" refer to the SAME customers.
# Uses np.random only (the `random` stream that drives the planted issues is
# untouched), so every other sheet stays byte-identical.
open_inv_set = set(ar_aging['invoice_no'].tolist())

CUST_BASE_DELAY = {   # mean days-to-pay per named credit customer
    'CUST-C01': 85, 'CUST-C02': 40, 'CUST-C03': 30, 'CUST-C04': 22,
    'CUST-C05': 18, 'CUST-C06': 70,
    'CUST-O01': 75, 'CUST-O02': 35, 'CUST-O03': 60,
    'CUST-D01': 20, 'CUST-D02': 15, 'CUST-D03': 12,
}
CHANNEL_FALLBACK_DELAY = {'Corporate': 35, 'OTA': 40, 'Direct': 15, 'Walk-in': 0}

def _payment_for(cid, channel, inv_date):
    if channel == 'Walk-in':
        return inv_date, 0                      # cash: paid same day
    base = CUST_BASE_DELAY.get(cid, CHANNEL_FALLBACK_DELAY.get(channel, 20))
    dd = int(round(max(0, base + np.random.normal(0, 4))))
    max_days = max((SNAP - inv_date).days, 0)   # settled = paid by snapshot
    dd = min(dd, max_days)
    return inv_date + timedelta(days=dd), dd

_pay_dates, _pay_days = [], []
for _, r in sales_df.iterrows():
    if r['invoice_no'] in open_inv_set:
        _pay_dates.append(pd.NaT); _pay_days.append(np.nan)
    else:
        pdte, dd = _payment_for(r['customer_id'], r['channel'], r['invoice_date'])
        _pay_dates.append(pdte); _pay_days.append(dd)

sales_df['payment_date'] = _pay_dates
sales_df['days_to_pay'] = _pay_days
sales_register = sales_df.drop(columns=['_stream']).copy()

# ================================================================
# 9. AP AGING  (includes the duplicate bill as outstanding)
# ================================================================
# Leave ~15% of non-salary purchases unpaid
ap_rows = []
for _, row in purchase_df.iterrows():
    if random.random() < 0.15 or row['bill_no'] == dup_bill_no:
        bd = row['bill_date']
        due_d = bd + timedelta(days=30)
        days_over = (SNAP - due_d).days
        if days_over < 0:
            days_over = 0
        ap_rows.append({
            'vendor_id': row['vendor_id'],
            'vendor_name': row['vendor_name'],
            'bill_no': row['bill_no'],
            'bill_date': bd,
            'due_date': due_d,
            'amount': round(row['amount'] + row['gst_amount'], 2),
            'days_overdue': days_over
        })

ap_aging = pd.DataFrame(ap_rows)

# ================================================================
# 10. LEDGER  (double-entry: total debit == total credit)
# ================================================================
ledger = []
txn_id = [0]

def add_le(d, ac_code, ac_name, dr, cr, ref):
    txn_id[0] += 1
    ledger.append({
        'date': d, 'transaction_id': f'TXN{txn_id[0]:06d}',
        'account_code': ac_code, 'account_name': ac_name,
        'debit': round(dr, 2), 'credit': round(cr, 2), 'reference': ref
    })

# Opening balance
opening_cash = 8000000
opening_inv = 1200000
add_le(date(2026, 4, 1), '1001', 'Cash & Bank', opening_cash, 0, 'OPENING BALANCE')
add_le(date(2026, 4, 1), '1003', 'Inventory', opening_inv, 0, 'OPENING BALANCE')
add_le(date(2026, 4, 1), '3001', 'Retained Earnings', 0, opening_cash + opening_inv,
       'OPENING BALANCE')

# Revenue account mapping
rev_ac_map = {'Rooms': ('4001', 'Rooms Revenue'),
              'Restaurant': ('4002', 'Restaurant Revenue'),
              'Banquet': ('4003', 'Banquet Revenue'),
              'Other': ('4004', 'Other Revenue')}

# Sales entries
for _, row in sales_df.iterrows():
    total = round(row['amount'] + row['gst_amount'], 2)
    stream = row['_stream']
    ac_code, ac_name = rev_ac_map[stream]
    is_unauth = row['invoice_no'] in unauth_discount_invs
    ref = '' if is_unauth else row['invoice_no']

    if row['channel'] == 'Walk-in':
        add_le(row['invoice_date'], '1001', 'Cash & Bank', total, 0, row['invoice_no'])
    else:
        add_le(row['invoice_date'], '1002', 'Accounts Receivable', total, 0, row['invoice_no'])

    add_le(row['invoice_date'], ac_code, ac_name, 0, row['amount'], ref)
    add_le(row['invoice_date'], '2002', 'GST Payable', 0, row['gst_amount'], row['invoice_no'])

# Purchase entries
exp_ac_map = {
    'F&B': ('5001', 'F&B Cost'),
    'Utilities': ('5003', 'Utilities Expense'),
    'Maintenance': ('5004', 'Maintenance Expense'),
    'Housekeeping': ('5007', 'Miscellaneous Expense'),
    'Laundry': ('5006', 'Laundry Expense'),
    'OTA Commission': ('5005', 'OTA Commission Expense'),
    'IT': ('5007', 'Miscellaneous Expense'),
    'Security': ('5007', 'Miscellaneous Expense'),
}

grn_cutoff_set = {b[0] for b in grn_cutoff_bills}
grn_ref_map = {b[0]: b[1] for b in grn_cutoff_bills}

for _, row in purchase_df.iterrows():
    cat = row['_category']
    ac_code, ac_name = exp_ac_map.get(cat, ('5007', 'Miscellaneous Expense'))
    total = round(row['amount'] + row['gst_amount'], 2)
    ref = grn_ref_map.get(row['bill_no'], row['bill_no'])

    add_le(row['bill_date'], ac_code, ac_name, row['amount'], 0, ref)
    add_le(row['bill_date'], '1004', 'GST Receivable', row['gst_amount'], 0, ref)
    add_le(row['bill_date'], '2001', 'Accounts Payable', 0, total, row['bill_no'])

# AP Payments (for bills that are NOT in ap_aging)
ap_outstanding_set = set(ap_aging['bill_no'].tolist())
paid_bills = purchase_df[~purchase_df['bill_no'].isin(ap_outstanding_set)]

for _, row in paid_bills.iterrows():
    total = round(row['amount'] + row['gst_amount'], 2)
    add_le(row['bill_date'] + timedelta(days=random.randint(5, 25)),
           '2001', 'Accounts Payable', total, 0,
           f'PAY-{row["bill_no"]}')
    add_le(row['bill_date'] + timedelta(days=random.randint(5, 25)),
           '1001', 'Cash & Bank', 0, total,
           f'PAY-{row["bill_no"]}')

# AR Collections (for invoices NOT in ar_aging)
ar_outstanding_set = set(ar_aging['invoice_no'].tolist())
credit_sales = sales_df[(sales_df['channel'] != 'Walk-in')]
collected = credit_sales[~credit_sales['invoice_no'].isin(ar_outstanding_set)]

for _, row in collected.iterrows():
    total = round(row['amount'] + row['gst_amount'], 2)
    coll_date = row['invoice_date'] + timedelta(days=random.randint(3, 20))
    add_le(coll_date, '1001', 'Cash & Bank', total, 0,
           f'RCPT-{row["invoice_no"]}')
    add_le(coll_date, '1002', 'Accounts Receivable', 0, total,
           f'RCPT-{row["invoice_no"]}')

# Salary payments (monthly, all 12 months)
total_monthly_sal = employees['monthly_salary'].sum()
for i, (y, m) in enumerate(FY):
    pay_date = date(y, m, min(28, DAYS_IN[i]))
    add_le(pay_date, '5002', 'Salary Expense', total_monthly_sal, 0,
           f'SALARY-{y}{m:02d}')
    add_le(pay_date, '1001', 'Cash & Bank', 0, total_monthly_sal,
           f'SALARY-{y}{m:02d}')

# Inventory consumption (quarterly summary)
for q in range(4):
    q_months = FY[q * 3:(q + 1) * 3]
    q_cons = 0
    for _, irow in inventory.iterrows():
        q_cons += irow['consumption_qty'] * irow['unit_cost']
    q_cons = round(q_cons / 4, 2)
    y, m = q_months[-1]
    add_le(date(y, m, 25), '5001', 'F&B Cost', q_cons, 0,
           f'INV-CONSUMPTION-Q{q+1}')
    add_le(date(y, m, 25), '1003', 'Inventory', 0, q_cons,
           f'INV-CONSUMPTION-Q{q+1}')

ledger_df = pd.DataFrame(ledger)

# Balance check and adjustment
dr_total = ledger_df['debit'].sum()
cr_total = ledger_df['credit'].sum()
diff = round(dr_total - cr_total, 2)
if abs(diff) > 0.01:
    if diff > 0:
        add_le(SNAP, '3001', 'Retained Earnings', 0, diff, 'BALANCE ADJ')
    else:
        add_le(SNAP, '3001', 'Retained Earnings', -diff, 0, 'BALANCE ADJ')
    ledger_df = pd.DataFrame(ledger)

# Final verification
assert abs(ledger_df['debit'].sum() - ledger_df['credit'].sum()) < 0.02, \
    f"Ledger imbalance: Dr={ledger_df['debit'].sum()}, Cr={ledger_df['credit'].sum()}"

# ================================================================
# 11. HIDDEN ANSWER KEY
# ================================================================
# Compute actual DSO for Corp+OTA
corp_ota_ar = ar_aging[
    ar_aging['customer_id'].str.startswith(('CUST-C', 'CUST-O'))]
total_ar_corp_ota = corp_ota_ar['amount'].sum()
corp_ota_annual_rev = sum(
    rev_tgt[ym]['Rooms'] * (R_CH['Corporate'] + R_CH['OTA']) for ym in FY)
daily_rev = corp_ota_annual_rev / 365
actual_dso = round(total_ar_corp_ota / daily_rev, 1) if daily_rev > 0 else 0

# F&B cost ratio
fb_cost_ledger = ledger_df[ledger_df['account_code'] == '5001']['debit'].sum()
fb_rev_total = sum(rev_tgt[ym]['Restaurant'] + rev_tgt[ym]['Banquet'] for ym in FY)
fb_ratio = round(fb_cost_ledger / fb_rev_total * 100, 1) if fb_rev_total > 0 else 0

# Duplicate vendor impact
dup_vend_payments = ledger_df[
    (ledger_df['reference'].str.contains('VEND003|VEND006', na=False)) &
    (ledger_df['account_code'] == '2001')]
dup_vend_total_cr = dup_vend_payments['credit'].sum()

# Duplicate invoice impact
dup_inv_amount = purchase_df[purchase_df['bill_no'] == dup_bill_no]['amount'].sum()
dup_inv_gst = purchase_df[purchase_df['bill_no'] == dup_bill_no]['gst_amount'].sum()
dup_inv_total = round(dup_inv_amount + dup_inv_gst, 2)
dup_single = round(dup_inv_total / 2, 2)

# Unauthorized discount impact
unauth_total = 0
for inv_no in unauth_discount_invs:
    inv_row = sales_df[sales_df['invoice_no'] == inv_no].iloc[0]
    ym = (inv_row['invoice_date'].year, inv_row['invoice_date'].month)
    expected_per_night = ADR[ym]
    actual_amt = inv_row['amount']
    if (ym[0], ym[1]) in unauth_specs:
        expected_amt = unauth_specs[ym]['nights'] * expected_per_night
        unauth_total += round(expected_amt - actual_amt, 2)

# GRN cutoff impact
grn_cutoff_total = 0
for bn, _ in grn_cutoff_bills:
    amt = purchase_df[purchase_df['bill_no'] == bn]['amount'].sum()
    gst_a = purchase_df[purchase_df['bill_no'] == bn]['gst_amount'].sum()
    grn_cutoff_total += round(amt + gst_a, 2)

# Attendance mismatch impact
att_mismatch_total = 0
for eid, (ym_y, ym_m) in zip(mismatch_emps, mismatch_months):
    sal = employees[employees['employee_id'] == eid]['monthly_salary'].values[0]
    att_mismatch_total += sal

# Banquet shortfall impact
banq_shortfall_total = sum(s[2] for s in shortfall_events)

answer_key = pd.DataFrame([
    ['Issue 1: DSO Climbing',
     f'Corporate/OTA AR total Rs {total_ar_corp_ota:,.0f}, '
     f'annual Corp+OTA room rev Rs {corp_ota_annual_rev:,.0f}, '
     f'DSO = {actual_dso} days (target: ~91)',
     'All CUST-C* and CUST-O* entries in ar_aging',
     f'Rs {total_ar_corp_ota:,.0f} stuck in receivables'],
    ['Issue 2: F&B Cost Ratio High',
     f'F&B Cost = Rs {fb_cost_ledger:,.0f}, F&B Revenue = Rs {fb_rev_total:,.0f}, '
     f'Ratio = {fb_ratio}% (benchmark 30%)',
     'Ledger account 5001 (F&B Cost)',
     f'Overstatement: Rs {fb_cost_ledger - round(fb_rev_total * 0.30):,.0f}'],
    ['Issue 3: Duplicate Vendor',
     'VEND003 (Shree Balaji Traders) and VEND006 (Shri Balaji Trading Co) '
     'share same bank_account SBI00034567890',
     'VEND003, VEND006',
     'Risk of dual payments; potential fraud Rs ~2,00,000'],
    ['Issue 4: Duplicate Invoice Paid Twice',
     f'Bill {dup_bill_no} appears twice in purchase_register and ledger '
     f'(May & Nov entries). Total double-billed: Rs {dup_inv_total:,.0f}',
     dup_bill_no,
     f'Overpayment: Rs {dup_single:,.0f}'],
    ['Issue 5: Unauthorized Room Discounts',
     f'{len(unauth_discount_invs)} room invoices with >10% discount, '
     f'no approval reference in ledger. Total discount: Rs {unauth_total:,.0f}',
     ', '.join(unauth_discount_invs),
     f'Revenue loss: Rs {unauth_total:,.0f}'],
    ['Issue 6: GRN Cut-off Errors',
     f'3 purchase bills posted before their goods-receipt (GRN) date '
     f'(bill_date < grn_date). Total: Rs {grn_cutoff_total:,.0f}',
     ', '.join([b[0] for b in grn_cutoff_bills]),
     f'Cut-off misstatement: Rs {grn_cutoff_total:,.0f}'],
    ['Issue 7: Attendance-Payroll Mismatch',
     f'{len(mismatch_emps)} employees paid full salary with near-zero attendance. '
     f'Total: Rs {att_mismatch_total:,.0f}',
     ', '.join([f'{e} ({y}-{m:02d})' for e, (y, m) in
                zip(mismatch_emps, mismatch_months)]),
     f'Overpayment: Rs {att_mismatch_total:,.0f}'],
    ['Issue 8: Banquet Cash Shortfall',
     f'{len(shortfall_events)} events where billed_amount > revenue_posted. '
     f'Total shortfall: Rs {banq_shortfall_total:,.0f}',
     ', '.join([s[0] for s in shortfall_events]),
     f'Cash leakage: Rs {banq_shortfall_total:,.0f}'],
], columns=['Issue', 'Description', 'IDs Involved', 'Rupee Impact'])

# ================================================================
# 12. DAILY OCCUPANCY  (36-month daily history for demand forecasting)
# ================================================================
# Additive: purely a new sheet. FY2026 daily room revenue reconciles to the existing
# net Rooms revenue (ledger 4001); the earlier two years are free history with a mild
# upward trend. ADR is FLAT across days (no weekend premium) while demand rises on
# weekends -- consistent with the planted 'no weekend pricing premium' issue.
ROOMS_AVAIL = 30
BASE_OCC = {4: 0.86, 5: 0.86, 6: 0.82, 7: 0.84, 8: 0.84, 9: 0.85,
            10: 0.88, 11: 0.90, 12: 0.90, 1: 0.89, 2: 0.88, 3: 0.87}
FY_GROWTH = {2024: 0.92, 2025: 0.96, 2026: 1.00}   # keyed by fiscal-year start year
HOLIDAYS = set()
for _yr in (2024, 2025, 2026, 2027):
    for (_mm, _dd) in [(1, 26), (3, 8), (4, 14), (5, 1), (8, 15), (10, 2),
                       (11, 1), (11, 14), (12, 25), (12, 31)]:
        try:
            HOLIDAYS.add(date(_yr, _mm, _dd))
        except ValueError:
            pass


def _fy_start(d):
    return d.year if d.month >= 4 else d.year - 1


def _room_rev_net(fy, m):
    cal_year = fy if m >= 4 else fy + 1
    ym = (cal_year, m)
    if ym not in rev_tgt:                       # prior-year month -> reuse FY2026 shape
        anchor_year = 2026 if m >= 4 else 2027
        ym = (anchor_year, m)
    return rev_tgt[ym]['Rooms'] / 1.18 * FY_GROWTH.get(fy, 1.00)


occ_rows = []
_d = date(2024, 4, 1)
while _d <= date(2027, 3, 31):
    _fy = _fy_start(_d)
    occ = BASE_OCC[_d.month] * FY_GROWTH.get(_fy, 1.00)
    if _d in HOLIDAYS:
        occ = 0.97
    elif _d.weekday() >= 4:                      # Fri/Sat weekend uplift ~+14%
        occ *= 1.14
    occ = min(max(occ * (1 + np.random.normal(0, 0.04)), 0.0), 1.0)
    avail = ROOMS_AVAIL if np.random.random() > 0.02 else ROOMS_AVAIL - random.randint(1, 2)
    sold = max(0, min(int(round(occ * avail)), avail))
    occ_rows.append({'date': _d, 'rooms_available': avail, 'rooms_sold': sold,
                     'fy': _fy, 'mon': _d.month})
    _d += timedelta(days=1)

occ_df = pd.DataFrame(occ_rows)
_month_sold = occ_df.groupby(['fy', 'mon'])['rooms_sold'].sum().to_dict()
_month_adr = {k: (round(_room_rev_net(k[0], k[1]) / v, 2) if v else 0.0)
              for k, v in _month_sold.items()}
occ_df['adr'] = [_month_adr[(r.fy, r.mon)] for r in occ_df.itertuples()]
occ_df['occupancy_pct'] = (occ_df['rooms_sold'] / occ_df['rooms_available'] * 100).round(1)
occ_df['revpar'] = (occ_df['adr'] * occ_df['rooms_sold'] / occ_df['rooms_available']).round(2)
occ_df['is_weekend'] = [1 if d.weekday() >= 4 else 0 for d in occ_df['date']]
occ_df['is_holiday'] = [1 if d in HOLIDAYS else 0 for d in occ_df['date']]
daily_occupancy = occ_df[['date', 'rooms_available', 'rooms_sold', 'occupancy_pct',
                          'adr', 'revpar', 'is_weekend', 'is_holiday']].copy()

# ================================================================
# 13. BOOKINGS  (booking-level log for no-show / cancellation modelling)
# ================================================================
# New operational log. Each booking has a known outcome: Checked-in / Cancelled /
# No-show. Risk rises with: OTA channel, long lead time, and no deposit. Walk-ins
# always check in (lead 0). Additive; no other sheet changes.
BK_CH = ['Direct', 'Corporate', 'OTA', 'Walk-in']
BK_CH_P = [0.28, 0.30, 0.30, 0.12]
CH_CANCEL_BASE = {'Direct': 0.06, 'Corporate': 0.05, 'OTA': 0.18, 'Walk-in': 0.0}
N_BOOKINGS = 3800
booking_rows = []
_occ_start = date(2024, 4, 1)
for _i in range(N_BOOKINGS):
    while True:                                   # arrivals cluster in busy months
        arr = _occ_start + timedelta(days=random.randint(0, 1094))
        if random.random() < BASE_OCC[arr.month]:
            break
    ch = str(np.random.choice(BK_CH, p=BK_CH_P))
    if ch == 'Walk-in':
        lead = 0
    elif ch == 'OTA':
        lead = min(int(np.random.gamma(2.0, 18)), 180)   # OTA books further out
    else:
        lead = min(int(np.random.gamma(2.0, 9)), 180)
    book = arr - timedelta(days=lead)
    nights = random.choice([1, 1, 2, 2, 3, 4])
    adr_b = round(ADR.get((arr.year, arr.month), 3500) * random.uniform(0.9, 1.05), 0)
    deposit = 1 if ((ch in ('Corporate', 'Direct') and random.random() < 0.70) or
                    (ch == 'OTA' and random.random() < 0.30)) else 0
    p_bad = CH_CANCEL_BASE[ch] + min(lead, 90) / 90 * 0.12 + (0.10 if deposit == 0 else 0.0)
    if ch == 'Walk-in':
        status = 'Checked-in'
    else:
        r = random.random()
        status = 'Cancelled' if r < p_bad * 0.6 else ('No-show' if r < p_bad else 'Checked-in')
    booking_rows.append({
        'booking_id': f'BKG{_i+1:05d}', 'booking_date': book, 'arrival_date': arr,
        'lead_time_days': lead, 'channel': ch, 'room_nights': nights,
        'adr': adr_b, 'deposit_paid': deposit, 'status': status,
    })
bookings = pd.DataFrame(booking_rows)

# ================================================================
# SAVE TO EXCEL
# ================================================================
output_file = 'aiaei_hospitality_digital_twin_fy2026.xlsx'

# ================================================================
# 8c. DETECTION COLUMNS for hotel packs H3 (GRN cut-off) and H4
#     (unauthorized discount). Purely additive: NEW columns only, applied to
#     the issues that are already planted. No existing column, ledger entry,
#     reconciliation, revenue target, or the random seed is touched.
# ================================================================
# --- H3 GrnCutoffCheck: add grn_date to purchase_register ---
#     Normal bills: goods received same day the bill is posted -> grn_date =
#     bill_date (never flagged). The 3 already-planted cut-off bills are posted
#     ~1 month BEFORE the goods-receipt date (bill_date < grn_date), which is
#     exactly the condition GrnCutoffCheck flags.
_grn_cut_bills = {b[0] for b in grn_cutoff_bills}
def _grn_date_for(row):
    bd = pd.to_datetime(row['bill_date'])
    if row['bill_no'] in _grn_cut_bills:
        return (bd + pd.DateOffset(months=1)).date()
    return bd.date()
purchase_register['grn_date'] = purchase_register.apply(_grn_date_for, axis=1)

# --- H4 UnauthorizedDiscountCheck: add id + discount columns to sales_register ---
#     Approved room-discount policy = 10%. The 2 already-planted invoices carry a
#     30% discount (excess 20% -> flagged); every other invoice carries 0%.
#     invoice_id mirrors invoice_no so the check can resolve the id alias.
sales_register['invoice_id'] = sales_register['invoice_no']
sales_register['discount_pct'] = sales_register['invoice_no'].apply(
    lambda x: 30 if x in unauth_discount_invs else 0)
sales_register['approved_discount_pct'] = 10

with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
    ledger_df.to_excel(writer, sheet_name='ledger', index=False)
    sales_register.to_excel(writer, sheet_name='sales_register', index=False)
    purchase_register.to_excel(writer, sheet_name='purchase_register', index=False)
    ar_aging.to_excel(writer, sheet_name='ar_aging', index=False)
    ap_aging.to_excel(writer, sheet_name='ap_aging', index=False)
    inventory.to_excel(writer, sheet_name='inventory', index=False)
    vendor_master.to_excel(writer, sheet_name='vendor_master', index=False)
    employees.to_excel(writer, sheet_name='employees', index=False)
    attendance.to_excel(writer, sheet_name='attendance', index=False)
    banquet_events.to_excel(writer, sheet_name='banquet_events', index=False)
    daily_occupancy.to_excel(writer, sheet_name='daily_occupancy', index=False)
    bookings.to_excel(writer, sheet_name='bookings', index=False)
    answer_key.to_excel(writer, sheet_name='Hidden Answer Key', index=False)
    # Hide the answer key sheet
    ws = writer.sheets['Hidden Answer Key']
    ws.sheet_state = 'hidden'

# ================================================================
# PRINT SUMMARY
# ================================================================
print("=" * 60)
print("DATASET GENERATION COMPLETE")
print("=" * 60)
print(f"File: {output_file}")
print(f"Ledger balance: Dr={ledger_df['debit'].sum():,.2f}  "
      f"Cr={ledger_df['credit'].sum():,.2f}  "
      f"Diff={abs(ledger_df['debit'].sum() - ledger_df['credit'].sum()):.2f}")
print("-" * 60)
sheets = {
    'ledger': ledger_df,
    'sales_register': sales_register,
    'purchase_register': purchase_register,
    'ar_aging': ar_aging,
    'ap_aging': ap_aging,
    'inventory': inventory,
    'vendor_master': vendor_master,
    'employees': employees,
    'attendance': attendance,
    'banquet_events': banquet_events,
    'daily_occupancy': daily_occupancy,
    'bookings': bookings,
}
for name, df in sheets.items():
    print(f"  {name:20s}: {len(df):5d} rows  |  cols: {', '.join(df.columns.tolist())}")
print("-" * 60)
print(f"  Hidden Answer Key  : {len(answer_key):5d} rows  (HIDDEN)")
print("=" * 60)
print(f"Total revenue (sales_register amount+gst): "
      f"Rs {sales_register['amount'].sum() + sales_register['gst_amount'].sum():,.0f}")
print(f"F&B cost ratio: {fb_ratio}%")
print(f"Corp/OTA DSO (snapshot): {actual_dso} days")
print(f"Duplicate bill_no: {dup_bill_no}")
print(f"Unauthorized discount invoices: {unauth_discount_invs}")
print(f"GRN cutoff bills: {[b[0] for b in grn_cutoff_bills]}")
print(f"Attendance mismatches: {list(zip(mismatch_emps, mismatch_months))}")
print(f"Banquet shortfalls: {[s[0] for s in shortfall_events]}")
print("-" * 60)
_paid = sales_register['payment_date'].notna()
print(f"Payment labels -> settled: {_paid.sum()}  |  open (blank): {(~_paid).sum()}")
_cd = (sales_register[sales_register['channel'] != 'Walk-in']
       .groupby('customer_id')['days_to_pay'].mean().dropna().sort_values())
print("Fastest credit customers:", ', '.join(f'{c}={v:.0f}d' for c, v in _cd.head(3).items()))
print("Slowest credit customers:", ', '.join(f'{c}={v:.0f}d' for c, v in _cd.tail(3).items()))
print("-" * 60)
_fy26 = occ_df[occ_df['fy'] == 2026]
_daily_rev = (_fy26['rooms_sold'] * _fy26['adr']).sum()
_ledger_rooms = ledger_df[ledger_df['account_code'] == '4001']['credit'].sum()
print(f"Daily occupancy: {len(daily_occupancy)} days (Apr-2024 to Mar-2027), "
      f"FY2026 avg occ {_fy26['rooms_sold'].sum()/_fy26['rooms_available'].sum()*100:.1f}%")
print(f"FY2026 room revenue reconcile: daily model Rs {_daily_rev:,.0f} vs "
      f"ledger 4001 Rs {_ledger_rooms:,.0f}")
print("-" * 60)
_bk = bookings['status'].value_counts().to_dict()
_bad = bookings[bookings['status'] != 'Checked-in']
print(f"Bookings: {len(bookings)} | {_bk}")
print("No-show/cancel rate by channel:",
      {c: f"{(bookings[bookings.channel==c].status!='Checked-in').mean()*100:.0f}%"
       for c in ['Direct', 'Corporate', 'OTA']})
print("=" * 60)