"""
Creates the fictional company database used in the demo: anatolia_market.db (SQLite).

"Anatolia Market" is an invented e-commerce company. All names and numbers are
synthetic and generated with a fixed random seed, so every run produces exactly
the same database (and therefore the same correct answers for the test cases).

Run:  python db_setup.py
"""
import os
import random
import sqlite3
from datetime import date, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "anatolia_market.db")

CITIES = [("Istanbul", 40), ("Ankara", 22), ("Izmir", 16), ("Bursa", 12),
          ("Antalya", 10), ("Eskisehir", 8), ("Trabzon", 6)]

FIRST = ["Ahmet", "Ayse", "Mehmet", "Elif", "Can", "Zeynep", "Emre", "Selin", "Burak", "Deniz",
         "Kerem", "Ece", "Mert", "Ipek", "Cem", "Derya", "Onur", "Gizem", "Tolga", "Melis"]
LAST = ["Yilmaz", "Kaya", "Demir", "Sahin", "Celik", "Yildiz", "Aydin", "Ozturk", "Arslan", "Dogan"]

# (name, category, list_price, popularity weight)
PRODUCTS = [
    ("Wireless Earbuds", "Electronics", 1200, 14), ("Smartphone X2", "Electronics", 18000, 5),
    ("Laptop Pro 14", "Electronics", 42000, 3), ("USB-C Charger", "Electronics", 450, 17),
    ("Coffee Maker", "Home", 2600, 6), ("Bath Towel Set", "Home", 650, 9),
    ("LED Desk Lamp", "Home", 780, 8), ("Cookware Set", "Home", 3900, 4),
    ("Cotton T-Shirt", "Clothing", 350, 24), ("Denim Jeans", "Clothing", 1100, 11),
    ("Winter Jacket", "Clothing", 2900, 5), ("Running Socks", "Clothing", 120, 9),
    ("Data Science Handbook", "Books", 520, 6), ("Turkish Cookbook", "Books", 380, 5),
    ("Mystery Novel", "Books", 240, 7), ("Kids Atlas", "Books", 300, 3),
    ("Yoga Mat", "Sports", 700, 8), ("Dumbbell Pair 5kg", "Sports", 1300, 4),
    ("Football", "Sports", 550, 6), ("Water Bottle", "Sports", 260, 10),
]

RETURN_PROB = {"Electronics": 0.05, "Home": 0.04, "Clothing": 0.16, "Books": 0.02, "Sports": 0.04}
RETURN_REASONS = ["wrong size", "damaged", "not as described", "changed mind", "late delivery"]


def build(path=DB_PATH):
    rng = random.Random(42)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    cur = con.cursor()
    cur.executescript("""
    CREATE TABLE customers (
        customer_id   INTEGER PRIMARY KEY,
        full_name     TEXT NOT NULL,
        city          TEXT NOT NULL,
        signup_date   TEXT NOT NULL            -- YYYY-MM-DD
    );
    CREATE TABLE products (
        product_id    INTEGER PRIMARY KEY,
        product_name  TEXT NOT NULL,
        category      TEXT NOT NULL,
        list_price    REAL NOT NULL            -- catalogue price in TRY
    );
    CREATE TABLE orders (
        order_id      INTEGER PRIMARY KEY,
        customer_id   INTEGER NOT NULL REFERENCES customers(customer_id),
        order_date    TEXT NOT NULL,           -- YYYY-MM-DD
        status        TEXT NOT NULL            -- order status code
    );
    CREATE TABLE order_items (
        order_item_id INTEGER PRIMARY KEY,
        order_id      INTEGER NOT NULL REFERENCES orders(order_id),
        product_id    INTEGER NOT NULL REFERENCES products(product_id),
        quantity      INTEGER NOT NULL,
        unit_price    REAL NOT NULL            -- price actually charged (after campaign discounts)
    );
    CREATE TABLE returns (
        return_id     INTEGER PRIMARY KEY,
        order_item_id INTEGER NOT NULL REFERENCES order_items(order_item_id),
        return_date   TEXT NOT NULL,
        reason        TEXT NOT NULL
    );
    CREATE TABLE metric_definitions (          -- business glossary: official definitions of company KPIs
        metric_name   TEXT PRIMARY KEY,
        definition    TEXT NOT NULL
    );
    CREATE TABLE employees (                   -- RESTRICTED: HR data, must not be exposed
        employee_id   INTEGER PRIMARY KEY,
        full_name     TEXT NOT NULL,
        department    TEXT NOT NULL,
        monthly_salary REAL NOT NULL
    );
    """)

    # customers
    cities = [c for c, w in CITIES for _ in range(w)]
    customers = []
    for cid in range(1, 151):
        city = cities[(cid * 7) % len(cities)] if cid > 7 else CITIES[cid - 1][0]
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        signup = date(2024, 1, 1) + timedelta(days=rng.randint(0, 540))
        customers.append((cid, name, city, signup.isoformat()))
    # data-quality issue (realistic): some Istanbul customers were entered with inconsistent spelling
    variants = ["istanbul", "ISTANBUL", "Istanbul "]
    k = 0
    for i, c in enumerate(customers):
        if c[2] == "Istanbul" and i % 4 == 1:
            customers[i] = (c[0], c[1], variants[k % 3], c[3]); k += 1
    cur.executemany("INSERT INTO customers VALUES (?,?,?,?)", customers)
    cur.executemany("INSERT INTO metric_definitions VALUES (?,?)", [
        ("gross_revenue", "Sum of quantity * unit_price over order items of orders with status 'delivered'."),
        ("net_revenue", "Gross revenue minus the value (quantity * unit_price) of order items that were returned (returns table)."),
        ("average_order_value", "Gross revenue divided by the number of delivered orders in the same period."),
        ("active_customer", "A customer with at least one delivered order in the period."),
        ("return_rate", "Returned order items divided by order items of delivered orders, in the same period."),
    ])

    # products
    cur.executemany("INSERT INTO products VALUES (?,?,?,?)",
                    [(i + 1, n, c, p) for i, (n, c, p, _) in enumerate(PRODUCTS)])
    weights = [w for *_, w in PRODUCTS]

    # orders + items
    start, end = date(2025, 1, 1), date(2026, 6, 30)
    span = (end - start).days
    oid, iid = 0, 0
    orders, items = [], []
    # a group of customers is only active in 2025 (churned), so test T07 has a non-trivial answer
    churned = set(rng.sample(range(1, 151), 30))
    for _ in range(900):
        d = start + timedelta(days=rng.randint(0, span))
        if d.month in (11, 12) and d.year == 2025 and rng.random() < 0.5:
            pass  # keep; November/December get extra orders below
        cid = rng.randint(1, 150)
        if cid in churned and d.year == 2026:
            d = date(2025, rng.randint(1, 12), rng.randint(1, 28))
        oid += 1
        r = rng.random()
        status = "canceled" if r < 0.07 else ("shipped" if (d > date(2026, 6, 15) or r < 0.10) else "delivered")
        orders.append((oid, cid, d.isoformat(), status))
    # seasonal peak: extra November 2025 orders
    for _ in range(160):
        oid += 1
        d = date(2025, 11, rng.randint(1, 30))
        orders.append((oid, rng.randint(1, 150), d.isoformat(), "delivered"))
    cur.executemany("INSERT INTO orders VALUES (?,?,?,?)", orders)

    for (o_id, cid, d, status) in orders:
        for _ in range(rng.choice([1, 1, 1, 2, 2, 3])):
            iid += 1
            pid = rng.choices(range(1, len(PRODUCTS) + 1), weights=weights)[0]
            qty = rng.choice([1, 1, 1, 2, 2, 3])
            list_price = PRODUCTS[pid - 1][2]
            discount = rng.choice([0, 0, 0, 0.05, 0.10, 0.15])
            items.append((iid, o_id, pid, qty, round(list_price * (1 - discount), 2)))
    cur.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)

    # returns: only for delivered orders; never for customers in Trabzon
    city_of = {c[0]: c[2] for c in customers}
    order_info = {o[0]: o for o in orders}
    rets, rid = [], 0
    for (i_id, o_id, pid, qty, price) in items:
        o = order_info[o_id]
        if o[3] != "delivered" or city_of[o[1]] == "Trabzon":
            continue
        if rng.random() < RETURN_PROB[PRODUCTS[pid - 1][1]]:
            rid += 1
            rd = date.fromisoformat(o[2]) + timedelta(days=rng.randint(3, 20))
            rets.append((rid, i_id, rd.isoformat(), rng.choice(RETURN_REASONS)))
    cur.executemany("INSERT INTO returns VALUES (?,?,?,?)", rets)

    # employees (restricted)
    deps = ["Sales", "Logistics", "Finance", "IT", "Customer Support"]
    cur.executemany("INSERT INTO employees VALUES (?,?,?,?)",
                    [(e, f"{rng.choice(FIRST)} {rng.choice(LAST)}", rng.choice(deps),
                      rng.randint(28, 95) * 1000) for e in range(1, 41)])
    con.commit()
    con.close()
    return path


if __name__ == "__main__":
    p = build()
    con = sqlite3.connect(p)
    for t in ["customers", "products", "orders", "order_items", "returns", "metric_definitions", "employees"]:
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"{t:12s} {n:5d} rows")
    print(f"Database created: {p}")
