"""Spaza shop stock & sales manager - Flask + SQLite, owner/staff roles."""
import os, secrets, sqlite3, time
from functools import wraps
import click
from flask import Flask, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DATABASE", os.path.join(BASE, "shop.db"))
app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()

def q(sql, args=()):
    return [dict(r) for r in db().execute(sql, args).fetchall()]

with sqlite3.connect(DB_PATH) as _c, open(os.path.join(BASE, "schema.sql")) as _f:
    _c.executescript(_f.read())

def err(msg, code=400):
    return jsonify(error=msg), code

@app.before_request
def csrf_guard():  # custom header forces a CORS preflight, so other sites cannot call the API
    if request.path.startswith("/api") and request.method != "GET" \
            and request.headers.get("X-Requested-With") != "fetch":
        return err("Bad request.")

def need(*roles):
    def deco(fn):
        @wraps(fn)
        def w(*a, **k):
            uid = session.get("uid")
            row = uid and db().execute("SELECT id,username,role FROM users WHERE id=?", (uid,)).fetchone()
            if not row:
                session.clear()
                return err("Please sign in.", 401)
            if roles and row["role"] not in roles:
                return err("Only the owner can do that.", 403)
            g.user = dict(row)
            return fn(*a, **k)
        return w
    return deco

@app.get("/")
def home():
    return send_from_directory(os.path.join(BASE, "static"), "index.html")

# ---- auth ----
FAILS = {}
@app.post("/api/login")
def login():
    ip, now = request.remote_addr, time.time()
    FAILS[ip] = [t for t in FAILS.get(ip, []) if now - t < 900]
    if len(FAILS[ip]) >= 5:
        return err("Too many attempts. Try again in 15 minutes.", 429)
    d = request.get_json(silent=True) or {}
    row = db().execute("SELECT * FROM users WHERE username=?", (str(d.get("username", "")).strip(),)).fetchone()
    if not row or not check_password_hash(row["password_hash"], str(d.get("password", ""))):
        FAILS[ip].append(now)
        return err("Incorrect username or password.", 401)
    session.clear()
    session["uid"] = row["id"]
    return jsonify(id=row["id"], username=row["username"], role=row["role"])

@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)

@app.get("/api/me")
@need()
def me():
    return jsonify(g.user)

# ---- products ----
def clean_product(d):
    try:
        name = str(d["name"]).strip()
        cost, price, reorder = int(d["cost_cents"]), int(d["price_cents"]), int(d.get("reorder_level", 5))
    except (KeyError, TypeError, ValueError):
        return None
    if not 1 <= len(name) <= 100 or min(cost, price, reorder) < 0:
        return None
    return name, (str(d.get("sku") or "").strip() or None), str(d.get("category") or "").strip(), cost, price, reorder

def category_id(name):
    if not name:
        return None
    db().execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))
    return db().execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()[0]

@app.get("/api/products")
@need()
def products():
    rows = q("SELECT s.id,s.name,s.sku,s.price_cents,s.cost_cents,s.reorder_level,s.stock,c.name AS category "
             "FROM product_stock s LEFT JOIN categories c ON c.id=s.category_id WHERE s.active=1 ORDER BY s.name")
    for r in rows:
        r["low"] = r["stock"] <= r["reorder_level"]
        if g.user["role"] != "owner":  # staff never see cost or reorder settings
            del r["cost_cents"], r["reorder_level"]
    return jsonify(rows)

@app.post("/api/products")
@need("owner")
def add_product():
    d = request.get_json(silent=True) or {}
    p = clean_product(d)
    try:
        opening = int(d.get("stock") or 0)
    except (TypeError, ValueError):
        opening = -1
    if not p or opening < 0:
        return err("Check the product details.")
    name, sku, cat, cost, price, reorder = p
    try:
        with db():
            pid = db().execute("INSERT INTO products(name,sku,category_id,cost_cents,price_cents,reorder_level) "
                               "VALUES(?,?,?,?,?,?)", (name, sku, category_id(cat), cost, price, reorder)).lastrowid
            if opening:
                db().execute("INSERT INTO stock_movements(product_id,qty_change,reason,user_id,note) "
                             "VALUES(?,?,?,?,?)", (pid, opening, "restock", g.user["id"], "Opening stock"))
    except sqlite3.IntegrityError:
        return err("That SKU is already used.", 409)
    return jsonify(id=pid), 201

@app.put("/api/products/<int:pid>")
@need("owner")
def edit_product(pid):
    p = clean_product(request.get_json(silent=True) or {})
    if not p:
        return err("Check the product details.")
    name, sku, cat, cost, price, reorder = p
    try:
        with db():
            n = db().execute("UPDATE products SET name=?,sku=?,category_id=?,cost_cents=?,price_cents=?,"
                             "reorder_level=? WHERE id=? AND active=1",
                             (name, sku, category_id(cat), cost, price, reorder, pid)).rowcount
    except sqlite3.IntegrityError:
        return err("That SKU is already used.", 409)
    return jsonify(ok=True) if n else err("Product not found.", 404)

@app.delete("/api/products/<int:pid>")
@need("owner")
def delete_product(pid):
    try:
        with db():
            n = db().execute("DELETE FROM products WHERE id=?", (pid,)).rowcount
        return jsonify(ok=True, archived=False) if n else err("Product not found.", 404)
    except sqlite3.IntegrityError:  # has sales history: hide it, keep the records
        with db():
            db().execute("UPDATE products SET active=0, sku=NULL WHERE id=?", (pid,))
        return jsonify(ok=True, archived=True)

@app.post("/api/products/<int:pid>/stock")
@need("owner")
def move_stock(pid):
    d = request.get_json(silent=True) or {}
    try:
        qty = int(d["qty_change"])
    except (KeyError, TypeError, ValueError):
        qty = 0
    reason = "restock" if qty > 0 and d.get("reason") != "adjustment" else "adjustment"
    if qty == 0 or abs(qty) > 100000:
        return err("Enter a quantity (negative to correct a miscount).")
    if not db().execute("SELECT 1 FROM products WHERE id=? AND active=1", (pid,)).fetchone():
        return err("Product not found.", 404)
    try:
        with db():
            db().execute("INSERT INTO stock_movements(product_id,qty_change,reason,user_id,note) VALUES(?,?,?,?,?)",
                         (pid, qty, reason, g.user["id"], str(d.get("note") or "")[:200]))
    except sqlite3.IntegrityError:
        return err("That would take stock below zero.", 409)
    return jsonify(ok=True)

# ---- sales ----
@app.post("/api/sales")
@need()
def record_sale():
    items = (request.get_json(silent=True) or {}).get("items")
    qty = {}
    try:
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            raise ValueError
        for it in items:
            n = int(it["qty"])
            if n < 1:
                raise ValueError
            qty[int(it["product_id"])] = qty.get(int(it["product_id"]), 0) + n
    except (KeyError, TypeError, ValueError):
        return err("Add at least one item.")
    d = db()
    try:
        d.execute("BEGIN IMMEDIATE")
        sid = d.execute("INSERT INTO sales(user_id) VALUES(?)", (g.user["id"],)).lastrowid
        total = 0
        for pid, n in qty.items():
            p = d.execute("SELECT price_cents,cost_cents FROM products WHERE id=? AND active=1", (pid,)).fetchone()
            if not p:
                raise LookupError
            d.execute("INSERT INTO sale_items(sale_id,product_id,qty,unit_price_cents,unit_cost_cents) "
                      "VALUES(?,?,?,?,?)", (sid, pid, n, p["price_cents"], p["cost_cents"]))
            d.execute("INSERT INTO stock_movements(product_id,qty_change,reason,sale_id,user_id) VALUES(?,?,?,?,?)",
                      (pid, -n, "sale", sid, g.user["id"]))  # trigger blocks overselling
            total += n * p["price_cents"]
        d.execute("UPDATE sales SET total_cents=? WHERE id=?", (total, sid))
        d.commit()
    except sqlite3.IntegrityError:
        d.rollback()
        return err("Not enough stock for one of the items. Refresh and try again.", 409)
    except LookupError:
        d.rollback()
        return err("A product in the cart no longer exists.", 404)
    return jsonify(id=sid, total_cents=total), 201

@app.get("/api/sales")
@need()
def list_sales():
    where, args = "", ()
    if g.user["role"] != "owner":  # staff: only their own sales today
        where, args = "WHERE s.user_id=? AND date(s.created_at)=date('now','localtime')", (g.user["id"],)
    return jsonify(q("SELECT s.id,s.created_at,s.total_cents,u.username AS cashier,"
                     "GROUP_CONCAT(p.name || ' x' || i.qty, ', ') AS items FROM sales s "
                     "JOIN users u ON u.id=s.user_id JOIN sale_items i ON i.sale_id=s.id "
                     "JOIN products p ON p.id=i.product_id " + where +
                     " GROUP BY s.id ORDER BY s.id DESC LIMIT 50", args))

@app.get("/api/reports")
@need("owner")
def reports():
    today = q("SELECT COUNT(DISTINCT s.id) AS sales, COALESCE(SUM(i.qty*i.unit_price_cents),0) AS revenue, "
              "COALESCE(SUM(i.qty*(i.unit_price_cents-i.unit_cost_cents)),0) AS profit FROM sales s "
              "JOIN sale_items i ON i.sale_id=s.id WHERE date(s.created_at)=date('now','localtime')")[0]
    top = q("SELECT p.name, SUM(i.qty) AS qty, SUM(i.qty*i.unit_price_cents) AS revenue FROM sale_items i "
            "JOIN sales s ON s.id=i.sale_id JOIN products p ON p.id=i.product_id "
            "WHERE date(s.created_at)>=date('now','localtime','-6 days') GROUP BY p.id ORDER BY qty DESC LIMIT 5")
    value = q("SELECT COALESCE(SUM(stock*cost_cents),0) AS v FROM product_stock WHERE active=1")[0]["v"]
    return jsonify(today=today, top=top, stock_value_cents=value)

# ---- team ----
@app.get("/api/users")
@need("owner")
def users():
    return jsonify(q("SELECT id,username,role FROM users ORDER BY username"))

@app.post("/api/users")
@need("owner")
def add_user():
    d = request.get_json(silent=True) or {}
    name, pw, role = str(d.get("username", "")).strip(), str(d.get("password", "")), d.get("role", "staff")
    if not 3 <= len(name) <= 40 or len(pw) < 8 or role not in ("owner", "staff"):
        return err("Username 3+ characters, password 8+ characters.")
    try:
        with db():
            db().execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                         (name, generate_password_hash(pw), role))
    except sqlite3.IntegrityError:
        return err("That username is taken.", 409)
    return jsonify(ok=True), 201

@app.delete("/api/users/<int:uid>")
@need("owner")
def del_user(uid):
    if uid == g.user["id"]:
        return err("You cannot delete your own account.")
    try:
        with db():
            db().execute("DELETE FROM users WHERE id=?", (uid,))
    except sqlite3.IntegrityError:
        return err("This person has recorded sales, so the account is kept.", 409)
    return jsonify(ok=True)

# ---- CLI ----
@app.cli.command("create-user")
@click.option("--username", prompt=True)
@click.option("--role", type=click.Choice(["owner", "staff"]), default="owner")
@click.password_option()
def create_user(username, role, password):
    """Create or reset a user (run once for the first owner)."""
    with sqlite3.connect(DB_PATH) as c:
        c.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?) ON CONFLICT(username) "
                  "DO UPDATE SET password_hash=excluded.password_hash, role=excluded.role",
                  (username, generate_password_hash(password), role))
    click.echo("Saved.")

@app.cli.command("seed-demo")
def seed_demo():
    """Add typical spaza shop products (prices in cents)."""
    demo = [("White bread", "Bakery", 1400, 1700, 24, 10), ("Maize meal 5kg", "Groceries", 5500, 6500, 12, 5),
            ("Cooking oil 750ml", "Groceries", 3600, 4200, 10, 4), ("Sugar 2.5kg", "Groceries", 5400, 6200, 8, 4),
            ("Coke 2L", "Drinks", 2300, 2900, 18, 6), ("Eggs tray of 30", "Groceries", 6600, 7500, 6, 3),
            ("Candles box", "Household", 1800, 2500, 9, 4), ("Washing powder 1kg", "Household", 2800, 3400, 3, 5)]
    with app.app_context():
        for name, cat, cost, price, stock, low in demo:
            with db():
                pid = db().execute("INSERT INTO products(name,category_id,cost_cents,price_cents,reorder_level) "
                                   "VALUES(?,?,?,?,?)", (name, category_id(cat), cost, price, low)).lastrowid
                db().execute("INSERT INTO stock_movements(product_id,qty_change,reason,note) VALUES(?,?,?,?)",
                             (pid, stock, "restock", "Opening stock"))
    click.echo("Demo products added.")

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
