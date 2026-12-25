"""Build a realistic 5-table e-commerce analytics SQLite database for Text2SQL evaluation.

Designed with authentic business-analytics edge cases:
- Internal test users (users.is_test = 1) that must be excluded in official metrics
- Nullable columns (users.city, orders.discount_amount, orders.coupon_code, orders.pay_channel)
- Order statuses ('paid', 'completed', 'cancelled', 'pending')
- 1:N fan-out between orders and order_items (classic JOIN inflation trap)
- 1:N partial refunds and multiple refund statuses ('approved', 'rejected', 'processing')
"""

from __future__ import annotations

import os
import random
import sqlite3
from datetime import datetime, timedelta

SEED = 42
DB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DB_PATH = os.path.join(DB_DIR, "business_analytics.db")

SCHEMA_SQL = """
DROP TABLE IF EXISTS refunds;
DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS products;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    register_date TEXT NOT NULL,          -- YYYY-MM-DD
    city TEXT,                            -- 可为 NULL（未填写城市）
    channel TEXT NOT NULL,                -- 'App', 'MiniProgram', 'Web', 'Ads'
    member_level TEXT NOT NULL,           -- 'Normal', 'VIP', 'SVIP'
    is_test INTEGER NOT NULL DEFAULT 0    -- 0=真实用户, 1=内部测试账号
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,               -- '数码', '美妆', '服饰', '食品', '家居'
    brand TEXT NOT NULL,
    cost_price REAL NOT NULL,
    list_price REAL NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1  -- 1=在售, 0=已下架
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    order_time TEXT NOT NULL,             -- YYYY-MM-DD HH:MM:SS
    order_status TEXT NOT NULL,           -- 'paid', 'completed', 'cancelled', 'pending'
    order_amount REAL NOT NULL,           -- 订单实付金额（已扣减优惠券折扣）
    discount_amount REAL,                 -- 优惠金额（无优惠时可为 NULL 或 0）
    coupon_code TEXT,                     -- 使用的优惠券码（未使用为 NULL）
    pay_channel TEXT,                     -- 'WeChat', 'Alipay', 'Card'（未支付为 NULL）
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE order_items (
    item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,             -- 下单时商品成交单价
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id)
);

CREATE TABLE refunds (
    refund_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    refund_time TEXT NOT NULL,            -- YYYY-MM-DD HH:MM:SS
    refund_amount REAL NOT NULL,          -- 退款金额（支持单笔订单多次部分退款）
    refund_status TEXT NOT NULL,          -- 'approved', 'rejected', 'processing'
    refund_reason TEXT NOT NULL,          -- 退款原因
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE INDEX idx_orders_user_time ON orders(user_id, order_time);
CREATE INDEX idx_orders_status ON orders(order_status);
CREATE INDEX idx_order_items_order ON order_items(order_id);
CREATE INDEX idx_order_items_product ON order_items(product_id);
CREATE INDEX idx_refunds_order ON refunds(order_id);
"""


def build_database(db_path: str = DB_PATH) -> None:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    rng = random.Random(SEED)

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(SCHEMA_SQL)

    # 1. Populate users (500 users: 482 real + 18 internal test accounts)
    cities = ["上海", "北京", "杭州", "深圳", "广州", "成都", "南京", "武汉", "苏州", None]
    city_weights = [0.18, 0.16, 0.12, 0.12, 0.10, 0.08, 0.07, 0.06, 0.06, 0.05]
    channels = ["App", "MiniProgram", "Web", "Ads"]
    channel_weights = [0.42, 0.28, 0.12, 0.18]
    levels = ["Normal", "VIP", "SVIP"]
    level_weights = [0.68, 0.24, 0.08]

    reg_start = datetime(2025, 7, 1)
    users_rows = []
    for uid in range(1, 501):
        reg_dt = reg_start + timedelta(days=rng.randint(0, 355))
        city = rng.choices(cities, weights=city_weights, k=1)[0]
        channel = rng.choices(channels, weights=channel_weights, k=1)[0]
        level = rng.choices(levels, weights=level_weights, k=1)[0]
        is_test = 1 if uid > 482 else 0
        users_rows.append((uid, reg_dt.strftime("%Y-%m-%d"), city, channel, level, is_test))
    cur.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)", users_rows)

    # 2. Populate products (60 products across 5 categories)
    category_specs = {
        "数码": (["星耀", "极光", "云境", "智联"], (120, 1800)),
        "美妆": (["清润", "素颜", "花漾", "兰语"], (55, 580)),
        "服饰": (["简白", "云织", "都市", "轻氧"], (65, 620)),
        "食品": (["山野", "鲜焙", "禾味", "醇享"], (25, 220)),
        "家居": (["栖木", "暖居", "素舍", "逸生活"], (45, 780)),
    }
    products_rows = []
    pid = 1
    for cat, (brands, (lo, hi)) in category_specs.items():
        for i in range(1, 13):
            brand = brands[(i - 1) % len(brands)]
            list_price = round(rng.uniform(lo, hi), 2)
            cost_price = round(list_price * rng.uniform(0.42, 0.70), 2)
            is_active = 0 if i == 12 else 1
            products_rows.append(
                (pid, f"{brand}{cat}单品{i:02d}", cat, brand, cost_price, list_price, is_active)
            )
            pid += 1
    cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?)", products_rows)
    product_price_map = {r[0]: r[5] for r in products_rows}

    # 3. Populate orders (2,600 orders across 2026-01-01 to 2026-06-30) + order_items
    order_start = datetime(2026, 1, 1, 0, 0, 0)
    statuses = ["completed", "paid", "cancelled", "pending"]
    status_weights = [0.64, 0.18, 0.12, 0.06]
    pay_channels = ["WeChat", "Alipay", "Card"]
    pay_weights = [0.54, 0.34, 0.12]
    coupons = ["NEW20", "VIP50", "PROMO10", "FEST30"]

    # Create skewed user activity so some users are repeat buyers and some never order
    active_real_users = list(range(1, 415))
    heavy_users = list(range(1, 95))
    test_users = list(range(483, 501))

    orders_rows = []
    order_items_rows = []
    paid_order_meta = []  # (order_id, order_dt, order_amount)
    item_id = 1

    for oid in range(1, 2601):
        r = rng.random()
        if r < 0.04:
            uid = rng.choice(test_users)
        elif r < 0.50:
            uid = rng.choice(heavy_users)
        else:
            uid = rng.choice(active_real_users)

        # Ensure order_time is >= user's register_date and within 2026-01-01..2026-06-30
        reg_dt = datetime.strptime(users_rows[uid - 1][1], "%Y-%m-%d")
        min_dt = max(order_start, reg_dt)
        max_dt = datetime(2026, 6, 30, 23, 59, 59)
        span_seconds = max(1, int((max_dt - min_dt).total_seconds()))
        order_dt = min_dt + timedelta(seconds=rng.randint(0, span_seconds))

        status = rng.choices(statuses, weights=status_weights, k=1)[0]
        # Build 1 to 4 distinct items for this order
        n_items = rng.choices([1, 2, 3, 4], weights=[0.42, 0.34, 0.16, 0.08], k=1)[0]
        chosen_pids = rng.sample(range(1, 61), k=n_items)

        gross_total = 0.0
        for p in chosen_pids:
            qty = rng.choices([1, 2, 3], weights=[0.72, 0.21, 0.07], k=1)[0]
            # Slight promotional variance on unit price
            unit_p = round(product_price_map[p] * rng.choice([1.0, 1.0, 0.95, 0.90]), 2)
            gross_total += qty * unit_p
            order_items_rows.append((item_id, oid, p, qty, unit_p))
            item_id += 1

        # Discount & coupon handling (including NULL cases)
        disc_roll = rng.random()
        if disc_roll < 0.35:
            coupon_code = rng.choice(coupons)
            discount = round(min(gross_total * 0.25, rng.choice([10.0, 20.0, 30.0, 50.0])), 2)
        elif disc_roll < 0.65:
            coupon_code = None
            discount = 0.0
        else:
            coupon_code = None
            discount = None

        order_amount = round(max(1.0, gross_total - (discount or 0.0)), 2)
        pay_ch = (
            rng.choices(pay_channels, weights=pay_weights, k=1)[0]
            if status in ("paid", "completed")
            else None
        )

        orders_rows.append(
            (
                oid,
                uid,
                order_dt.strftime("%Y-%m-%d %H:%M:%S"),
                status,
                order_amount,
                discount,
                coupon_code,
                pay_ch,
            )
        )
        if status in ("paid", "completed"):
            paid_order_meta.append((oid, order_dt, order_amount))

    cur.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", orders_rows)
    cur.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", order_items_rows)

    # 4. Populate refunds (~13% of paid/completed orders; ~18% of those have 2 partial refunds)
    refund_reasons = ["质量问题", "尺码不符", "拍错/多拍", "物流慢", "七天无理由"]
    refund_statuses = ["approved", "rejected", "processing"]
    refund_status_weights = [0.74, 0.16, 0.10]

    refunds_rows = []
    rid = 1
    sampled_orders = rng.sample(paid_order_meta, k=int(len(paid_order_meta) * 0.13))
    for oid, odt, oamt in sampled_orders:
        is_split = rng.random() < 0.18 and oamt >= 40.0
        if is_split:
            part1 = round(oamt * rng.uniform(0.25, 0.45), 2)
            part2 = round(oamt * rng.uniform(0.15, 0.35), 2)
            for idx, amt in enumerate([part1, part2]):
                rdt = odt + timedelta(days=rng.randint(1 + idx * 2, 5 + idx * 3), hours=rng.randint(1, 20))
                rstat = rng.choices(refund_statuses, weights=refund_status_weights, k=1)[0]
                reason = rng.choice(refund_reasons)
                refunds_rows.append((rid, oid, rdt.strftime("%Y-%m-%d %H:%M:%S"), amt, rstat, reason))
                rid += 1
        else:
            ratio = 1.0 if rng.random() < 0.65 else rng.uniform(0.20, 0.70)
            amt = round(oamt * ratio, 2)
            rdt = odt + timedelta(days=rng.randint(1, 10), hours=rng.randint(1, 20))
            rstat = rng.choices(refund_statuses, weights=refund_status_weights, k=1)[0]
            reason = rng.choice(refund_reasons)
            refunds_rows.append((rid, oid, rdt.strftime("%Y-%m-%d %H:%M:%S"), amt, rstat, reason))
            rid += 1

    cur.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?)", refunds_rows)
    conn.commit()

    # Quick verification summary
    print(f"Database built at: {db_path}")
    for tbl in ["users", "products", "orders", "order_items", "refunds"]:
        cnt = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"  - {tbl:12s}: {cnt:,} rows")
    conn.close()


if __name__ == "__main__":
    build_database()
