import json
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "food_ordering.db")

ORDER_STATUSES = (
    "placed",
    "accepted",
    "preparing",
    "ready_for_pickup",
    "out_for_delivery",
    "delivered",
    "rejected",
    "cancelled",
)

RESTAURANT_TRANSITIONS = {
    "placed": ("accepted", "rejected"),
    "accepted": ("preparing",),
    "preparing": ("ready_for_pickup",),
}

CUISINE_THEMES = {
    "italian": "linear-gradient(135deg, #b91c1c, #f97316)",
    "indian": "linear-gradient(135deg, #c2410c, #eab308)",
    "japanese": "linear-gradient(135deg, #0f172a, #e11d48)",
    "burgers": "linear-gradient(135deg, #78350f, #d97706)",
    "mexican": "linear-gradient(135deg, #065f46, #10b981)",
    "desserts": "linear-gradient(135deg, #701a75, #ec4899)",
}


def utc_now_iso(offset_minutes=0):
    dt = datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY", "quickbite_monolith_secret_2026"
    )
    app.config["DATABASE"] = db_path or os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)

    def get_db():
        if "db" not in g:
            conn = sqlite3.connect(app.config["DATABASE"])
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            g.db = conn
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db(seed_if_empty=True):
        db = sqlite3.connect(app.config["DATABASE"])
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('customer', 'restaurant', 'delivery', 'admin')),
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                is_available INTEGER NOT NULL DEFAULT 1,
                vehicle_type TEXT NOT NULL DEFAULT 'Scooter',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS restaurants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL REFERENCES users(id),
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                cuisine TEXT NOT NULL,
                address TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                rating REAL NOT NULL DEFAULT 4.5,
                delivery_time_min INTEGER NOT NULL DEFAULT 30,
                delivery_fee REAL NOT NULL DEFAULT 2.99,
                min_order REAL NOT NULL DEFAULT 10.0,
                is_open INTEGER NOT NULL DEFAULT 1,
                is_approved INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS menu_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                restaurant_id INTEGER NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price REAL NOT NULL CHECK(price >= 0),
                category TEXT NOT NULL DEFAULT 'Mains',
                is_veg INTEGER NOT NULL DEFAULT 0,
                is_available INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                customer_id INTEGER NOT NULL REFERENCES users(id),
                restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
                delivery_partner_id INTEGER REFERENCES users(id),
                subtotal REAL NOT NULL,
                delivery_fee REAL NOT NULL,
                tax REAL NOT NULL,
                total_amount REAL NOT NULL,
                delivery_address TEXT NOT NULL,
                contact_phone TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                payment_method TEXT NOT NULL CHECK(payment_method IN ('online', 'cod')),
                payment_status TEXT NOT NULL CHECK(payment_status IN ('pending', 'paid', 'refunded')),
                status TEXT NOT NULL CHECK(status IN (
                    'placed', 'accepted', 'preparing', 'ready_for_pickup',
                    'out_for_delivery', 'delivered', 'rejected', 'cancelled'
                )),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
                name TEXT NOT NULL,
                price REAL NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity >= 1)
            );

            CREATE TABLE IF NOT EXISTS order_status_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                status TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                updated_by INTEGER REFERENCES users(id),
                created_at TEXT NOT NULL
            );
            """
        )

        # Update the existing restaurant name
        db.execute(
            """
            UPDATE restaurants
            SET name = ?
            WHERE cuisine = 'Italian'
            AND name != ?
            """,
            ("Karunya Food Court", "Karunya Food Court"),
        )

        if seed_if_empty:
            user_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if user_count == 0:
                seed_data(db)

        db.commit()
        db.close()

    def seed_data(db):
        pw_hash = generate_password_hash("Password123!")
        now = utc_now_iso()

        users_seed = [
            ("Alice Rivera", "alice@quickbite.demo", pw_hash, "customer", "+1 555-0101", "42 Maple Street, Apt 4B, Downtown", 1, 1, "Scooter", now),
            ("Bob Chen", "bob@quickbite.demo", pw_hash, "customer", "+1 555-0102", "118 Oak Avenue, Suite 9, Midtown", 1, 1, "Scooter", now),
            ("Chef Mario Rossi", "mario@quickbite.demo", pw_hash, "restaurant", "+1 555-0201", "14 Little Italy Way", 1, 1, "Scooter", now),
            ("Kenji Takahashi", "kenji@quickbite.demo", pw_hash, "restaurant", "+1 555-0202", "88 Market Plaza", 1, 1, "Scooter", now),
            ("Devon Brooks", "rider1@quickbite.demo", pw_hash, "delivery", "+1 555-0301", "Zone A - Central Hub", 1, 1, "Electric Scooter", now),
            ("Priya Nair", "rider2@quickbite.demo", pw_hash, "delivery", "+1 555-0302", "Zone B - Westside", 1, 1, "Motorcycle", now),
            ("System Admin", "admin@quickbite.demo", pw_hash, "admin", "+1 555-0001", "QuickBite HQ", 1, 1, "Scooter", now),
        ]
        db.executemany(
            """
            INSERT INTO users (name, email, password_hash, role, phone, address, is_active, is_available, vehicle_type, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            users_seed,
        )
        user_by_email = {
            row["email"]: row["id"]
            for row in db.execute("SELECT id, email FROM users").fetchall()
        }

        restaurants_seed = [
            (user_by_email["mario@quickbite.demo"], "Karunya Food Court", "Hand-stretched sourdough Neapolitan pizzas and fresh homemade pasta baked over oak wood.", "Italian", "14 Little Italy Way, Downtown", "+1 555-1100", 4.8, 25, 2.49, 12.0, 1, 1, now),
            (user_by_email["mario@quickbite.demo"], "Saffron & Tandoor", "Slow-simmered curries, smoky tandoori platters, and warm garlic naan straight from the clay oven.", "Indian", "219 Spice Row, Midtown", "+1 555-1200", 4.7, 35, 2.99, 15.0, 1, 1, now),
            (user_by_email["kenji@quickbite.demo"], "Sakura Ramen Bar", "18-hour tonkotsu broths, hand-folded gyoza, and crisp matcha desserts.", "Japanese", "88 Market Plaza, Eastside", "+1 555-1300", 4.9, 30, 1.99, 12.0, 1, 1, now),
            (user_by_email["kenji@quickbite.demo"], "Smash & Crackle Burgers", "Double-seared dry-aged smash burgers, truffle fries, and house-spun shakes.", "Burgers", "502 Broadway, Westside", "+1 555-1400", 4.6, 20, 1.49, 10.0, 1, 1, now),
            (user_by_email["mario@quickbite.demo"], "Verde Bowl & Taco Co.", "Charred street tacos, avocado grain bowls, and cold-pressed citrus agua fresca.", "Mexican", "77 Harbor Walk, South Bay", "+1 555-1500", 4.5, 28, 2.25, 10.0, 1, 1, now),
        ]
        db.executemany(
            """
            INSERT INTO restaurants (owner_id, name, description, cuisine, address, phone, rating, delivery_time_min, delivery_fee, min_order, is_open, is_approved, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            restaurants_seed,
        )
        rest_by_name = {
            row["name"]: row
            for row in db.execute("SELECT * FROM restaurants").fetchall()
        }

        menu_seed = [
            (rest_by_name["Karunya Food Court"]["id"], "Margherita Classica", "San Marzano tomato, fior di latte mozzarella, fresh basil, EVOO", 14.50, "Mains", 1, 1, now),
            (rest_by_name["Karunya Food Court"]["id"], "Diavola Pepperoni", "Crisp cup pepperoni, calabrian chili honey, smoked provolone", 16.90, "Mains", 0, 1, now),
            (rest_by_name["Karunya Food Court"]["id"], "Truffle Mushroom Tagliatelle", "Wild cremini, aged parmigiano, black truffle butter", 17.50, "Mains", 1, 1, now),
            (rest_by_name["Karunya Food Court"]["id"], "Garlic Rosemary Focaccia", "Whipped ricotta dip and sea salt flakes", 7.50, "Starters", 1, 1, now),
            (rest_by_name["Karunya Food Court"]["id"], "Classic Tiramisu", "Espresso-soaked ladyfingers and mascarpone cream", 8.00, "Desserts", 1, 1, now),

            (rest_by_name["Saffron & Tandoor"]["id"], "Butter Chicken Masala", "Charred chicken tikka in velvety tomato-fenugreek gravy", 16.50, "Mains", 0, 1, now),
            (rest_by_name["Saffron & Tandoor"]["id"], "Paneer Tikka Makhani", "Cottage cheese cubes simmered in spiced cashew-tomato sauce", 15.00, "Mains", 1, 1, now),
            (rest_by_name["Saffron & Tandoor"]["id"], "Hyderabadi Veg Biryani", "Fragrant basmati rice layered with saffron, mint, and raita", 14.50, "Mains", 1, 1, now),
            (rest_by_name["Saffron & Tandoor"]["id"], "Garlic Butter Naan", "Blistered tandoor flatbread brushed with roasted garlic ghee", 4.25, "Sides", 1, 1, now),
            (rest_by_name["Saffron & Tandoor"]["id"], "Mango Lassi", "Chilled Alphonso mango yogurt smoothie with cardamom", 5.50, "Drinks", 1, 1, now),

            (rest_by_name["Sakura Ramen Bar"]["id"], "Tonkotsu Chashu Ramen", "Rich pork bone broth, braised belly, ajitama egg, scallions", 16.00, "Mains", 0, 1, now),
            (rest_by_name["Sakura Ramen Bar"]["id"], "Spicy Miso Veggie Ramen", "Roasted sesame miso broth, crispy tofu, sweet corn, bamboo", 14.75, "Mains", 1, 1, now),
            (rest_by_name["Sakura Ramen Bar"]["id"], "Pan-Seared Pork Gyoza", "6 crisp dumplings with yuzu soy dipping sauce", 8.50, "Starters", 0, 1, now),
            (rest_by_name["Sakura Ramen Bar"]["id"], "Edamame with Chili Salt", "Steamed pods tossed in toasted sesame and togarashi", 6.00, "Starters", 1, 1, now),
            (rest_by_name["Sakura Ramen Bar"]["id"], "Matcha Mochi Trio", "Green tea rice cakes filled with vanilla cream", 7.25, "Desserts", 1, 1, now),

            (rest_by_name["Smash & Crackle Burgers"]["id"], "Double Bacon Smash", "Two crispy-edged beef patties, aged cheddar, smokehouse sauce", 13.95, "Mains", 0, 1, now),
            (rest_by_name["Smash & Crackle Burgers"]["id"], "Crispy Plant Burger", "Seared Impossible patty, pickled jalapenos, chipotle mayo", 13.50, "Mains", 1, 1, now),
            (rest_by_name["Smash & Crackle Burgers"]["id"], "Truffle Parmesan Fries", "Shoestring fries with parsley and truffle aioli", 6.75, "Sides", 1, 1, now),
            (rest_by_name["Smash & Crackle Burgers"]["id"], "Salted Caramel Shake", "Hand-spun vanilla bean custard with sea salt caramel", 6.50, "Drinks", 1, 1, now),

            (rest_by_name["Verde Bowl & Taco Co."]["id"], "Baja Crispy Fish Tacos", "3 corn tortillas, cabbage slaw, lime crema, pickled onion", 14.00, "Mains", 0, 1, now),
            (rest_by_name["Verde Bowl & Taco Co."]["id"], "Charred Avocado Burrito Bowl", "Cilantro lime rice, black beans, roasted corn, salsa verde", 13.25, "Mains", 1, 1, now),
            (rest_by_name["Verde Bowl & Taco Co."]["id"], "Fresh Guacamole & Totopos", "House-fried tortilla chips with smashed avocado and lime", 7.95, "Starters", 1, 1, now),
            (rest_by_name["Verde Bowl & Taco Co."]["id"], "Hibiscus Agua Fresca", "Chilled jamaica flower cooler with fresh mint", 4.50, "Drinks", 1, 1, now),
        ]
        db.executemany(
            """
            INSERT INTO menu_items (restaurant_id, name, description, price, category, is_veg, is_available, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            menu_seed,
        )
        item_by_name = {
            row["name"]: row
            for row in db.execute("SELECT * FROM menu_items").fetchall()
        }

        def insert_seed_order(
            order_number,
            customer_email,
            restaurant_name,
            rider_email,
            picks,
            address,
            phone,
            notes,
            payment_method,
            payment_status,
            status,
            history_rows,
        ):
            rest = rest_by_name[restaurant_name]
            cust_id = user_by_email[customer_email]
            rider_id = user_by_email[rider_email] if rider_email else None
            subtotal = round(sum(item_by_name[n]["price"] * q for n, q in picks), 2)
            delivery_fee = round(rest["delivery_fee"], 2)
            tax = round(subtotal * 0.08, 2)
            total = round(subtotal + delivery_fee + tax, 2)
            created_at = history_rows[0][3]
            updated_at = history_rows[-1][3]

            cur = db.execute(
                """
                INSERT INTO orders (
                    order_number, customer_id, restaurant_id, delivery_partner_id,
                    subtotal, delivery_fee, tax, total_amount,
                    delivery_address, contact_phone, notes,
                    payment_method, payment_status, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_number, cust_id, rest["id"], rider_id,
                    subtotal, delivery_fee, tax, total,
                    address, phone, notes,
                    payment_method, payment_status, status, created_at, updated_at,
                ),
            )
            order_id = cur.lastrowid

            for name, qty in picks:
                m = item_by_name[name]
                db.execute(
                    """
                    INSERT INTO order_items (order_id, menu_item_id, name, price, quantity)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (order_id, m["id"], m["name"], m["price"], qty),
                )

            for st, note, actor_email, ts in history_rows:
                db.execute(
                    """
                    INSERT INTO order_status_history (order_id, status, note, updated_by, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (order_id, st, note, user_by_email.get(actor_email), ts),
                )

        insert_seed_order(
            "QB-1001",
            "alice@quickbite.demo",
            "Karunya Food Court",
            "rider1@quickbite.demo",
            [("Margherita Classica", 1), ("Garlic Rosemary Focaccia", 1)],
            "42 Maple Street, Apt 4B, Downtown",
            "+1 555-0101",
            "",
            "online",
            "paid",
            "delivered",
            [
                ("placed", "Order placed online", "alice@quickbite.demo", utc_now_iso(-90)),
                ("accepted", "Accepted by kitchen", "mario@quickbite.demo", utc_now_iso(-85)),
                ("preparing", "Pizza in wood-fired oven", "mario@quickbite.demo", utc_now_iso(-75)),
                ("ready_for_pickup", "Packed and ready at counter", "mario@quickbite.demo", utc_now_iso(-62)),
                ("out_for_delivery", "Picked up by Devon Brooks", "rider1@quickbite.demo", utc_now_iso(-55)),
                ("delivered", "Delivered to customer door", "rider1@quickbite.demo", utc_now_iso(-38)),
            ],
        )

        insert_seed_order(
            "QB-1002",
            "alice@quickbite.demo",
            "Sakura Ramen Bar",
            "rider1@quickbite.demo",
            [("Tonkotsu Chashu Ramen", 1), ("Pan-Seared Pork Gyoza", 1)],
            "42 Maple Street, Apt 4B, Downtown",
            "+1 555-0101",
            "Extra chili oil on the side please",
            "online",
            "paid",
            "out_for_delivery",
            [
                ("placed", "Order placed online", "alice@quickbite.demo", utc_now_iso(-24)),
                ("accepted", "Accepted by Sakura Ramen Bar", "kenji@quickbite.demo", utc_now_iso(-21)),
                ("preparing", "Simmering ramen broth", "kenji@quickbite.demo", utc_now_iso(-16)),
                ("ready_for_pickup", "Sealed for rider", "kenji@quickbite.demo", utc_now_iso(-9)),
                ("out_for_delivery", "Devon Brooks is on the way", "rider1@quickbite.demo", utc_now_iso(-6)),
            ],
        )

        insert_seed_order(
            "QB-1003",
            "bob@quickbite.demo",
            "Smash & Crackle Burgers",
            None,
            [("Double Bacon Smash", 2), ("Truffle Parmesan Fries", 1)],
            "118 Oak Avenue, Suite 9, Midtown",
            "+1 555-0102",
            "",
            "cod",
            "pending",
            "ready_for_pickup",
            [
                ("placed", "Cash on delivery order placed", "bob@quickbite.demo", utc_now_iso(-18)),
                ("accepted", "Accepted by Smash & Crackle Burgers", "kenji@quickbite.demo", utc_now_iso(-15)),
                ("preparing", "On the flat-top grill", "kenji@quickbite.demo", utc_now_iso(-10)),
                ("ready_for_pickup", "Waiting for delivery partner", "kenji@quickbite.demo", utc_now_iso(-3)),
            ],
        )

        insert_seed_order(
            "QB-1004",
            "bob@quickbite.demo",
            "Saffron & Tandoor",
            None,
            [("Butter Chicken Masala", 1), ("Garlic Butter Naan", 2), ("Mango Lassi", 1)],
            "118 Oak Avenue, Suite 9, Midtown",
            "+1 555-0102",
            "",
            "online",
            "paid",
            "placed",
            [
                ("placed", "Order placed online", "bob@quickbite.demo", utc_now_iso(-2)),
            ],
        )

    def current_user():
        uid = session.get("user_id")
        if not uid:
            return None
        user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not user or not user["is_active"]:
            session.pop("user_id", None)
            return None
        return user

    def get_cart_state():
        cart = session.get("cart") or {"restaurant_id": None, "items": {}}
        raw_items = cart.get("items") or {}
        restaurant_id = cart.get("restaurant_id")
        if not restaurant_id or not raw_items:
            return {"restaurant": None, "items": [], "subtotal": 0.0, "delivery_fee": 0.0, "tax": 0.0, "total": 0.0, "item_count": 0}

        db = get_db()
        restaurant = db.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
        if not restaurant:
            session.pop("cart", None)
            return {"restaurant": None, "items": [], "subtotal": 0.0, "delivery_fee": 0.0, "tax": 0.0, "total": 0.0, "item_count": 0}

        ids = [int(k) for k in raw_items.keys() if str(k).isdigit()]
        if not ids:
            session.pop("cart", None)
            return {"restaurant": None, "items": [], "subtotal": 0.0, "delivery_fee": 0.0, "tax": 0.0, "total": 0.0, "item_count": 0}

        rows = db.execute(
            "SELECT * FROM menu_items WHERE restaurant_id = ? AND id IN (SELECT value FROM json_each(?))",
            (restaurant_id, json.dumps(ids)),
        ).fetchall()
        row_map = {r["id"]: r for r in rows}

        items = []
        subtotal = 0.0
        item_count = 0
        for str_id, qty in raw_items.items():
            mid = int(str_id)
            if mid in row_map and qty > 0:
                m = row_map[mid]
                line_total = round(m["price"] * qty, 2)
                subtotal += line_total
                item_count += qty
                items.append({
                    "id": m["id"],
                    "name": m["name"],
                    "price": m["price"],
                    "quantity": qty,
                    "is_veg": m["is_veg"],
                    "line_total": line_total,
                })

        if not items:
            session.pop("cart", None)
            return {"restaurant": None, "items": [], "subtotal": 0.0, "delivery_fee": 0.0, "tax": 0.0, "total": 0.0, "item_count": 0}

        subtotal = round(subtotal, 2)
        delivery_fee = round(restaurant["delivery_fee"], 2)
        tax = round(subtotal * 0.08, 2)
        total = round(subtotal + delivery_fee + tax, 2)
        return {
            "restaurant": restaurant,
            "items": items,
            "subtotal": subtotal,
            "delivery_fee": delivery_fee,
            "tax": tax,
            "total": total,
            "item_count": item_count,
        }

    def hydrate_orders(order_rows):
        if not order_rows:
            return []
        db = get_db()
        order_ids = [o["id"] for o in order_rows]
        order_ids_json = json.dumps(order_ids)

        items_by_order = {oid: [] for oid in order_ids}
        for row in db.execute(
            "SELECT * FROM order_items WHERE order_id IN (SELECT value FROM json_each(?)) ORDER BY id ASC",
            (order_ids_json,),
        ).fetchall():
            items_by_order[row["order_id"]].append(dict(row))

        history_by_order = {oid: [] for oid in order_ids}
        for row in db.execute(
            "SELECT * FROM order_status_history WHERE order_id IN (SELECT value FROM json_each(?)) ORDER BY id ASC",
            (order_ids_json,),
        ).fetchall():
            history_by_order[row["order_id"]].append(dict(row))

        hydrated = []
        for o in order_rows:
            d = dict(o)
            d["items"] = items_by_order.get(o["id"], [])
            d["history"] = history_by_order.get(o["id"], [])
            hydrated.append(d)
        return hydrated

    def login_required(roles=None):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    flash("Please sign in to continue.", "error")
                    return redirect(url_for("login_view"))
                if roles and user["role"] not in roles:
                    flash("You do not have permission to access that section.", "error")
                    return redirect(url_for("home_view"))
                g.user = user
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    @app.context_processor
    def inject_globals():
        user = current_user()
        cart = get_cart_state()
        return {
            "current_user": user,
            "cart_count": cart["item_count"],
            "cuisine_themes": CUISINE_THEMES,
            "order_steps": [
                ("placed", "Placed"),
                ("accepted", "Accepted"),
                ("preparing", "Preparing"),
                ("ready_for_pickup", "Ready"),
                ("out_for_delivery", "On the Way"),
                ("delivered", "Delivered"),
            ],
        }

    # --- Health ---
    @app.get("/health")
    def health_view():
        get_db().execute("SELECT 1").fetchone()
        return jsonify({"status": "ok", "service": "quickbite-monolith", "db": "connected"})

    # --- Public Browsing ---
    @app.get("/")
    def home_view():
        db = get_db()
        q = request.args.get("q", "").strip()
        cuisine = request.args.get("cuisine", "All").strip()
        open_only = request.args.get("open_only") == "1"
        sort = request.args.get("sort", "rating")

        open_flag = 1 if open_only else 0
        like = f"%{q}%"
        restaurants = db.execute(
            """
            SELECT * FROM restaurants
            WHERE is_approved = 1
              AND (? = 0 OR is_open = 1)
              AND (? = 'All' OR ? = '' OR LOWER(cuisine) = LOWER(?))
              AND (? = '' OR name LIKE ? OR cuisine LIKE ? OR description LIKE ?)
            ORDER BY rating DESC, name ASC
            """,
            (open_flag, cuisine, cuisine, cuisine, q, like, like, like),
        ).fetchall()
        if sort == "delivery_time":
            restaurants = sorted(restaurants, key=lambda r: (r["delivery_time_min"], -r["rating"]))
        elif sort == "delivery_fee":
            restaurants = sorted(restaurants, key=lambda r: (r["delivery_fee"], -r["rating"]))
        cuisines = [
            r["cuisine"]
            for r in db.execute(
                "SELECT DISTINCT cuisine FROM restaurants WHERE is_approved = 1 ORDER BY cuisine ASC"
            ).fetchall()
        ]
        return render_template(
            "index.html",
            restaurants=restaurants,
            cuisines=cuisines,
            q=q,
            selected_cuisine=cuisine,
            open_only=open_only,
            sort=sort,
        )

    @app.get("/restaurants/<int:restaurant_id>")
    def restaurant_detail_view(restaurant_id):
        db = get_db()
        user = current_user()
        restaurant = db.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
        if not restaurant:
            flash("Restaurant not found.", "error")
            return redirect(url_for("home_view"))

        is_owner_or_admin = user and (user["role"] == "admin" or user["id"] == restaurant["owner_id"])
        if not restaurant["is_approved"] and not is_owner_or_admin:
            flash("Restaurant is currently unavailable.", "error")
            return redirect(url_for("home_view"))

        category = request.args.get("category", "All")
        veg_only = request.args.get("veg_only") == "1"
        q = request.args.get("q", "").strip()

        all_items = db.execute(
            "SELECT * FROM menu_items WHERE restaurant_id = ? ORDER BY category ASC, name ASC",
            (restaurant_id,),
        ).fetchall()
        categories = sorted({item["category"] for item in all_items})

        filtered = []
        for item in all_items:
            if category != "All" and item["category"] != category:
                continue
            if veg_only and not item["is_veg"]:
                continue
            if q and q.lower() not in item["name"].lower() and q.lower() not in item["description"].lower():
                continue
            filtered.append(item)

        cart = get_cart_state()
        qty_map = {}
        if cart["restaurant"] and cart["restaurant"]["id"] == restaurant_id:
            qty_map = {item["id"]: item["quantity"] for item in cart["items"]}

        return render_template(
            "restaurant.html",
            restaurant=restaurant,
            items=filtered,
            categories=categories,
            selected_category=category,
            veg_only=veg_only,
            q=q,
            cart=cart,
            qty_map=qty_map,
        )

    # --- Shopping Cart & Checkout ---
    @app.get("/cart")
    def cart_view():
        return render_template("cart.html", cart=get_cart_state())

    @app.post("/cart/add")
    def cart_add_view():
        restaurant_id = request.form.get("restaurant_id", type=int)
        menu_item_id = request.form.get("menu_item_id", type=int)
        next_url = request.form.get("next") or url_for("restaurant_detail_view", restaurant_id=restaurant_id)

        db = get_db()
        item = db.execute(
            """
            SELECT m.*, r.is_open, r.is_approved
            FROM menu_items m
            JOIN restaurants r ON r.id = m.restaurant_id
            WHERE m.id = ? AND m.restaurant_id = ?
            """,
            (menu_item_id, restaurant_id),
        ).fetchone()
        if not item or not item["is_approved"] or not item["is_open"] or not item["is_available"]:
            flash("This item is currently unavailable for ordering.", "error")
            return redirect(next_url)

        cart = session.get("cart") or {"restaurant_id": None, "items": {}}
        if cart.get("restaurant_id") != restaurant_id:
            cart = {"restaurant_id": restaurant_id, "items": {}}

        key = str(menu_item_id)
        cart["items"][key] = int(cart["items"].get(key, 0)) + 1
        session["cart"] = cart
        session.modified = True
        flash(f"Added {item['name']} to your cart.", "success")
        return redirect(next_url)

    @app.post("/cart/update")
    def cart_update_view():
        menu_item_id = request.form.get("menu_item_id", type=int)
        delta = request.form.get("delta", type=int, default=0)
        action = request.form.get("action", "")
        next_url = request.form.get("next") or url_for("cart_view")

        cart = session.get("cart") or {"restaurant_id": None, "items": {}}
        key = str(menu_item_id)
        if key in cart.get("items", {}):
            if action == "remove":
                del cart["items"][key]
            else:
                new_qty = int(cart["items"][key]) + delta
                if new_qty <= 0:
                    del cart["items"][key]
                else:
                    cart["items"][key] = new_qty

        if not cart.get("items"):
            session.pop("cart", None)
        else:
            session["cart"] = cart
            session.modified = True
        return redirect(next_url)

    @app.post("/cart/clear")
    def cart_clear_view():
        session.pop("cart", None)
        flash("Cart cleared.", "info")
        return redirect(url_for("cart_view"))

    @app.post("/checkout")
    @login_required(["customer", "admin"])
    def checkout_view():
        cart = get_cart_state()
        if not cart["restaurant"] or not cart["items"]:
            flash("Your cart is empty.", "error")
            return redirect(url_for("cart_view"))

        restaurant = cart["restaurant"]
        if not restaurant["is_open"] or not restaurant["is_approved"]:
            flash("This restaurant is currently closed.", "error")
            return redirect(url_for("cart_view"))

        if cart["subtotal"] < restaurant["min_order"]:
            flash(
                f"Minimum order for {restaurant['name']} is ${restaurant['min_order']:.2f}.",
                "error",
            )
            return redirect(url_for("cart_view"))

        delivery_address = request.form.get("delivery_address", "").strip()
        contact_phone = request.form.get("contact_phone", "").strip() or g.user["phone"]
        notes = request.form.get("notes", "").strip()
        payment_method = request.form.get("payment_method", "online")

        if not delivery_address:
            flash("Please provide a delivery address.", "error")
            return redirect(url_for("cart_view"))
        if payment_method not in ("online", "cod"):
            flash("Invalid payment method.", "error")
            return redirect(url_for("cart_view"))

        db = get_db()
        # Re-verify item availability & prices directly from SQLite
        item_ids = [i["id"] for i in cart["items"]]
        db_items = db.execute(
            "SELECT * FROM menu_items WHERE restaurant_id = ? AND id IN (SELECT value FROM json_each(?))",
            (restaurant["id"], json.dumps(item_ids)),
        ).fetchall()
        db_map = {r["id"]: r for r in db_items}

        verified_items = []
        subtotal = 0.0
        for ci in cart["items"]:
            m = db_map.get(ci["id"])
            if not m or not m["is_available"]:
                flash(f"{ci['name']} is no longer available.", "error")
                return redirect(url_for("cart_view"))
            subtotal += m["price"] * ci["quantity"]
            verified_items.append((m["id"], m["name"], m["price"], ci["quantity"]))

        subtotal = round(subtotal, 2)
        delivery_fee = round(restaurant["delivery_fee"], 2)
        tax = round(subtotal * 0.08, 2)
        total_amount = round(subtotal + delivery_fee + tax, 2)

        order_number = f"QB-{random.randint(1000, 9999)}{int(datetime.now().timestamp()) % 1000:03d}"
        payment_status = "paid" if payment_method == "online" else "pending"
        now = utc_now_iso()

        cur = db.execute(
            """
            INSERT INTO orders (
                order_number, customer_id, restaurant_id, delivery_partner_id,
                subtotal, delivery_fee, tax, total_amount,
                delivery_address, contact_phone, notes,
                payment_method, payment_status, status, created_at, updated_at
            )
            VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'placed', ?, ?)
            """,
            (
                order_number, g.user["id"], restaurant["id"],
                subtotal, delivery_fee, tax, total_amount,
                delivery_address, contact_phone, notes,
                payment_method, payment_status, now, now,
            ),
        )
        order_id = cur.lastrowid

        for mid, name, price, qty in verified_items:
            db.execute(
                "INSERT INTO order_items (order_id, menu_item_id, name, price, quantity) VALUES (?, ?, ?, ?, ?)",
                (order_id, mid, name, price, qty),
            )

        note = "Order placed and paid online" if payment_method == "online" else "Order placed with Cash on Delivery"
        db.execute(
            "INSERT INTO order_status_history (order_id, status, note, updated_by, created_at) VALUES (?, 'placed', ?, ?, ?)",
            (order_id, note, g.user["id"], now),
        )
        db.commit()
        session.pop("cart", None)
        flash(f"Order {order_number} placed successfully!", "success")
        return redirect(url_for("orders_view"))

    # --- Customer Order Tracking ---
    @app.get("/orders")
    @login_required()
    def orders_view():
        db = get_db()
        rows = db.execute(
            """
            SELECT o.*, r.name AS restaurant_name, r.cuisine AS restaurant_cuisine,
                   d.name AS rider_name, d.phone AS rider_phone, d.vehicle_type AS rider_vehicle
            FROM orders o
            JOIN restaurants r ON r.id = o.restaurant_id
            LEFT JOIN users d ON d.id = o.delivery_partner_id
            WHERE o.customer_id = ?
            ORDER BY o.id DESC
            """,
            (g.user["id"],),
        ).fetchall()
        return render_template("orders.html", orders=hydrate_orders(rows))

    @app.post("/orders/<int:order_id>/cancel")
    @login_required()
    def cancel_order_view(order_id):
        db = get_db()
        order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order or order["customer_id"] != g.user["id"]:
            flash("Order not found.", "error")
            return redirect(url_for("orders_view"))
        if order["status"] != "placed":
            flash("Only newly placed orders can be cancelled.", "error")
            return redirect(url_for("orders_view"))

        new_payment_status = "refunded" if order["payment_status"] == "paid" else order["payment_status"]
        now = utc_now_iso()
        db.execute(
            "UPDATE orders SET status = 'cancelled', payment_status = ?, updated_at = ? WHERE id = ?",
            (new_payment_status, now, order_id),
        )
        db.execute(
            "INSERT INTO order_status_history (order_id, status, note, updated_by, created_at) VALUES (?, 'cancelled', 'Cancelled by customer', ?, ?)",
            (order_id, g.user["id"], now),
        )
        db.commit()
        flash(f"Order {order['order_number']} cancelled.", "info")
        return redirect(url_for("orders_view"))

    # --- Auth ---
    def redirect_for_role(role):
        if role == "restaurant":
            return redirect(url_for("restaurant_dashboard_view"))
        if role == "delivery":
            return redirect(url_for("delivery_dashboard_view"))
        if role == "admin":
            return redirect(url_for("admin_dashboard_view"))
        return redirect(url_for("home_view"))

    @app.route("/login", methods=["GET", "POST"])
    def login_view():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not user or not check_password_hash(user["password_hash"], password):
                flash("Invalid email or password.", "error")
                return render_template("auth.html", mode="login")
            if not user["is_active"]:
                flash("This account has been deactivated by an administrator.", "error")
                return render_template("auth.html", mode="login")
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect_for_role(user["role"])
        return render_template("auth.html", mode="login")

    @app.route("/register", methods=["GET", "POST"])
    def register_view():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            role = request.form.get("role", "customer")
            phone = request.form.get("phone", "").strip()
            address = request.form.get("address", "").strip()
            vehicle_type = request.form.get("vehicle_type", "Scooter").strip() or "Scooter"

            if not name or not email or len(password) < 6:
                flash("Name, valid email, and a password of at least 6 characters are required.", "error")
                return render_template("auth.html", mode="register")
            if role not in ("customer", "restaurant", "delivery"):
                flash("Public registration only allows Customer, Restaurant, or Delivery Partner roles.", "error")
                return render_template("auth.html", mode="register")

            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                flash("An account with that email already exists.", "error")
                return render_template("auth.html", mode="register")

            cur = db.execute(
                """
                INSERT INTO users (name, email, password_hash, role, phone, address, is_active, is_available, vehicle_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (name, email, generate_password_hash(password), role, phone, address, vehicle_type, utc_now_iso()),
            )
            db.commit()
            session["user_id"] = cur.lastrowid
            flash(f"Account created! Welcome to QuickBite, {name}.", "success")
            return redirect_for_role(role)
        return render_template("auth.html", mode="register")

    @app.post("/logout")
    def logout_view():
        session.pop("user_id", None)
        flash("You have been signed out.", "info")
        return redirect(url_for("home_view"))

    # --- Restaurant Studio ---
    @app.get("/restaurant-dashboard")
    @login_required(["restaurant", "admin"])
    def restaurant_dashboard_view():
        db = get_db()
        if g.user["role"] == "admin":
            restaurants = db.execute("SELECT * FROM restaurants ORDER BY id DESC").fetchall()
        else:
            restaurants = db.execute(
                "SELECT * FROM restaurants WHERE owner_id = ? ORDER BY id DESC",
                (g.user["id"],),
            ).fetchall()

        selected_id = request.args.get("restaurant_id", type=int)
        if not selected_id and restaurants:
            selected_id = restaurants[0]["id"]

        active_restaurant = next((r for r in restaurants if r["id"] == selected_id), None)
        menu_items = []
        orders = []
        edit_item = None

        if active_restaurant:
            menu_items = db.execute(
                "SELECT * FROM menu_items WHERE restaurant_id = ? ORDER BY category ASC, name ASC",
                (active_restaurant["id"],),
            ).fetchall()
            order_rows = db.execute(
                """
                SELECT o.*, u.name AS customer_name, u.phone AS customer_phone
                FROM orders o
                JOIN users u ON u.id = o.customer_id
                WHERE o.restaurant_id = ?
                ORDER BY o.id DESC
                """,
                (active_restaurant["id"],),
            ).fetchall()
            orders = hydrate_orders(order_rows)

            edit_id = request.args.get("edit_item_id", type=int)
            if edit_id:
                edit_item = next((m for m in menu_items if m["id"] == edit_id), None)

        active_queue_count = sum(
            1 for o in orders if o["status"] in ("placed", "accepted", "preparing", "ready_for_pickup")
        )
        return render_template(
            "restaurant_dashboard.html",
            restaurants=restaurants,
            active_restaurant=active_restaurant,
            menu_items=menu_items,
            orders=orders,
            active_queue_count=active_queue_count,
            edit_item=edit_item,
        )

    @app.post("/restaurant-dashboard/restaurants")
    @login_required(["restaurant", "admin"])
    def create_restaurant_view():
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip()
        address = request.form.get("address", "").strip()
        description = request.form.get("description", "").strip()
        phone = request.form.get("phone", "").strip()
        delivery_fee = request.form.get("delivery_fee", type=float, default=2.49)
        min_order = request.form.get("min_order", type=float, default=10.0)
        delivery_time_min = request.form.get("delivery_time_min", type=int, default=30)

        if not name or not cuisine or not address:
            flash("Restaurant name, cuisine, and address are required.", "error")
            return redirect(url_for("restaurant_dashboard_view"))

        db = get_db()
        cur = db.execute(
            """
            INSERT INTO restaurants (
                owner_id, name, description, cuisine, address, phone,
                rating, delivery_time_min, delivery_fee, min_order, is_open, is_approved, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 4.5, ?, ?, ?, 1, 1, ?)
            """,
            (g.user["id"], name, description, cuisine, address, phone, delivery_time_min, delivery_fee, min_order, utc_now_iso()),
        )
        db.commit()
        flash(f"Created restaurant {name}.", "success")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=cur.lastrowid))

    def load_owned_restaurant(restaurant_id):
        rest = get_db().execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
        if not rest:
            return None
        if g.user["role"] != "admin" and rest["owner_id"] != g.user["id"]:
            return None
        return rest

    @app.post("/restaurant-dashboard/restaurants/<int:restaurant_id>/toggle-open")
    @login_required(["restaurant", "admin"])
    def toggle_restaurant_open_view(restaurant_id):
        rest = load_owned_restaurant(restaurant_id)
        if not rest:
            flash("Restaurant not found or unauthorized.", "error")
            return redirect(url_for("restaurant_dashboard_view"))
        new_open = 0 if rest["is_open"] else 1
        db = get_db()
        db.execute("UPDATE restaurants SET is_open = ? WHERE id = ?", (new_open, restaurant_id))
        db.commit()
        flash(f"{rest['name']} is now {'Open' if new_open else 'Closed'}.", "success")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=restaurant_id))

    @app.post("/restaurant-dashboard/orders/<int:order_id>/status")
    @login_required(["restaurant", "admin"])
    def restaurant_order_status_view(order_id):
        next_status = request.form.get("status", "")
        db = get_db()
        order = db.execute(
            """
            SELECT o.*, r.owner_id
            FROM orders o
            JOIN restaurants r ON r.id = o.restaurant_id
            WHERE o.id = ?
            """,
            (order_id,),
        ).fetchone()
        if not order or (g.user["role"] != "admin" and order["owner_id"] != g.user["id"]):
            flash("Order not found or unauthorized.", "error")
            return redirect(url_for("restaurant_dashboard_view"))

        allowed = RESTAURANT_TRANSITIONS.get(order["status"], ())
        if next_status not in allowed:
            flash(f"Cannot change order from {order['status']} to {next_status}.", "error")
            return redirect(url_for("restaurant_dashboard_view", restaurant_id=order["restaurant_id"]))

        new_pay = "refunded" if (next_status == "rejected" and order["payment_status"] == "paid") else order["payment_status"]
        now = utc_now_iso()
        db.execute(
            "UPDATE orders SET status = ?, payment_status = ?, updated_at = ? WHERE id = ?",
            (next_status, new_pay, now, order_id),
        )
        db.execute(
            "INSERT INTO order_status_history (order_id, status, note, updated_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_id, next_status, f"Updated by restaurant to {next_status.replace('_', ' ')}", g.user["id"], now),
        )
        db.commit()
        flash(f"Order {order['order_number']} updated to {next_status.replace('_', ' ')}.", "success")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=order["restaurant_id"]))

    @app.post("/restaurant-dashboard/restaurants/<int:restaurant_id>/menu")
    @login_required(["restaurant", "admin"])
    def add_menu_item_view(restaurant_id):
        rest = load_owned_restaurant(restaurant_id)
        if not rest:
            flash("Restaurant not found or unauthorized.", "error")
            return redirect(url_for("restaurant_dashboard_view"))

        name = request.form.get("name", "").strip()
        price = request.form.get("price", type=float)
        category = request.form.get("category", "Mains").strip() or "Mains"
        description = request.form.get("description", "").strip()
        is_veg = 1 if request.form.get("is_veg") == "1" else 0
        is_available = 1 if request.form.get("is_available", "1") == "1" else 0

        if not name or price is None or price < 0:
            flash("Valid dish name and non-negative price are required.", "error")
            return redirect(url_for("restaurant_dashboard_view", restaurant_id=restaurant_id))

        db = get_db()
        db.execute(
            """
            INSERT INTO menu_items (restaurant_id, name, description, price, category, is_veg, is_available, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (restaurant_id, name, description, round(price, 2), category, is_veg, is_available, utc_now_iso()),
        )
        db.commit()
        flash(f"Added {name} to menu.", "success")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=restaurant_id))

    @app.post("/restaurant-dashboard/menu/<int:item_id>/edit")
    @login_required(["restaurant", "admin"])
    def edit_menu_item_view(item_id):
        db = get_db()
        item = db.execute(
            """
            SELECT m.*, r.owner_id
            FROM menu_items m
            JOIN restaurants r ON r.id = m.restaurant_id
            WHERE m.id = ?
            """,
            (item_id,),
        ).fetchone()
        if not item or (g.user["role"] != "admin" and item["owner_id"] != g.user["id"]):
            flash("Menu item not found or unauthorized.", "error")
            return redirect(url_for("restaurant_dashboard_view"))

        name = request.form.get("name", "").strip() or item["name"]
        price = request.form.get("price", type=float)
        category = request.form.get("category", "Mains").strip() or "Mains"
        description = request.form.get("description", "").strip()
        is_veg = 1 if request.form.get("is_veg") == "1" else 0
        is_available = 1 if request.form.get("is_available") == "1" else 0

        if price is None or price < 0:
            flash("Price must be non-negative.", "error")
            return redirect(url_for("restaurant_dashboard_view", restaurant_id=item["restaurant_id"]))

        db.execute(
            """
            UPDATE menu_items
            SET name = ?, description = ?, price = ?, category = ?, is_veg = ?, is_available = ?
            WHERE id = ?
            """,
            (name, description, round(price, 2), category, is_veg, is_available, item_id),
        )
        db.commit()
        flash(f"Updated {name}.", "success")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=item["restaurant_id"]))

    @app.post("/restaurant-dashboard/menu/<int:item_id>/toggle")
    @login_required(["restaurant", "admin"])
    def toggle_menu_item_view(item_id):
        db = get_db()
        item = db.execute(
            "SELECT m.*, r.owner_id FROM menu_items m JOIN restaurants r ON r.id = m.restaurant_id WHERE m.id = ?",
            (item_id,),
        ).fetchone()
        if not item or (g.user["role"] != "admin" and item["owner_id"] != g.user["id"]):
            flash("Menu item not found.", "error")
            return redirect(url_for("restaurant_dashboard_view"))
        db.execute(
            "UPDATE menu_items SET is_available = ? WHERE id = ?",
            (0 if item["is_available"] else 1, item_id),
        )
        db.commit()
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=item["restaurant_id"]))

    @app.post("/restaurant-dashboard/menu/<int:item_id>/delete")
    @login_required(["restaurant", "admin"])
    def delete_menu_item_view(item_id):
        db = get_db()
        item = db.execute(
            "SELECT m.*, r.owner_id FROM menu_items m JOIN restaurants r ON r.id = m.restaurant_id WHERE m.id = ?",
            (item_id,),
        ).fetchone()
        if not item or (g.user["role"] != "admin" and item["owner_id"] != g.user["id"]):
            flash("Menu item not found.", "error")
            return redirect(url_for("restaurant_dashboard_view"))
        db.execute("DELETE FROM menu_items WHERE id = ?", (item_id,))
        db.commit()
        flash(f"Removed {item['name']}.", "info")
        return redirect(url_for("restaurant_dashboard_view", restaurant_id=item["restaurant_id"]))

    # --- Delivery Partner Hub ---
    @app.get("/delivery-dashboard")
    @login_required(["delivery", "admin"])
    def delivery_dashboard_view():
        db = get_db()
        avail_rows = db.execute(
            """
            SELECT o.*, r.name AS restaurant_name, r.address AS restaurant_address,
                   u.name AS customer_name
            FROM orders o
            JOIN restaurants r ON r.id = o.restaurant_id
            JOIN users u ON u.id = o.customer_id
            WHERE o.status = 'ready_for_pickup' AND o.delivery_partner_id IS NULL
            ORDER BY o.id ASC
            """
        ).fetchall()
        mine_rows = db.execute(
            """
            SELECT o.*, r.name AS restaurant_name, r.address AS restaurant_address,
                   u.name AS customer_name, u.phone AS customer_phone
            FROM orders o
            JOIN restaurants r ON r.id = o.restaurant_id
            JOIN users u ON u.id = o.customer_id
            WHERE o.delivery_partner_id = ?
            ORDER BY o.updated_at DESC
            """,
            (g.user["id"],),
        ).fetchall()

        available_jobs = hydrate_orders(avail_rows)
        my_deliveries = hydrate_orders(mine_rows)
        active_deliveries = [d for d in my_deliveries if d["status"] == "out_for_delivery"]
        completed_deliveries = [d for d in my_deliveries if d["status"] == "delivered"]

        return render_template(
            "delivery_dashboard.html",
            available_jobs=available_jobs,
            active_deliveries=active_deliveries,
            completed_deliveries=completed_deliveries,
        )

    @app.post("/delivery-dashboard/toggle-availability")
    @login_required(["delivery", "admin"])
    def toggle_delivery_availability_view():
        new_avail = 0 if g.user["is_available"] else 1
        db = get_db()
        db.execute("UPDATE users SET is_available = ? WHERE id = ?", (new_avail, g.user["id"]))
        db.commit()
        flash(
            "You are now Online and accepting deliveries." if new_avail else "You are now Offline.",
            "success",
        )
        return redirect(url_for("delivery_dashboard_view"))

    @app.post("/delivery-dashboard/jobs/<int:order_id>/accept")
    @login_required(["delivery"])
    def accept_delivery_job_view(order_id):
        if not g.user["is_available"]:
            flash("Switch your status to Online before accepting deliveries.", "error")
            return redirect(url_for("delivery_dashboard_view"))

        db = get_db()
        now = utc_now_iso()
        cur = db.execute(
            """
            UPDATE orders
            SET delivery_partner_id = ?, status = 'out_for_delivery', updated_at = ?
            WHERE id = ? AND status = 'ready_for_pickup' AND delivery_partner_id IS NULL
            """,
            (g.user["id"], now, order_id),
        )
        if cur.rowcount == 0:
            flash("This job is no longer available for pickup.", "error")
            return redirect(url_for("delivery_dashboard_view"))

        db.execute(
            """
            INSERT INTO order_status_history (order_id, status, note, updated_by, created_at)
            VALUES (?, 'out_for_delivery', ?, ?, ?)
            """,
            (order_id, f"Picked up by {g.user['name']} ({g.user['vehicle_type']})", g.user["id"], now),
        )
        db.commit()
        flash("Delivery accepted! Head to the customer address.", "success")
        return redirect(url_for("delivery_dashboard_view"))

    @app.post("/delivery-dashboard/jobs/<int:order_id>/deliver")
    @login_required(["delivery"])
    def complete_delivery_job_view(order_id):
        db = get_db()
        order = db.execute(
            "SELECT * FROM orders WHERE id = ? AND delivery_partner_id = ?",
            (order_id, g.user["id"]),
        ).fetchone()
        if not order or order["status"] != "out_for_delivery":
            flash("Active delivery not found.", "error")
            return redirect(url_for("delivery_dashboard_view"))

        new_pay = "paid" if order["payment_method"] == "cod" else order["payment_status"]
        now = utc_now_iso()
        db.execute(
            "UPDATE orders SET status = 'delivered', payment_status = ?, updated_at = ? WHERE id = ?",
            (new_pay, now, order_id),
        )
        db.execute(
            "INSERT INTO order_status_history (order_id, status, note, updated_by, created_at) VALUES (?, 'delivered', ?, ?, ?)",
            (order_id, f"Delivered by {g.user['name']}", g.user["id"], now),
        )
        db.commit()
        flash(f"Order {order['order_number']} marked as delivered!", "success")
        return redirect(url_for("delivery_dashboard_view"))

    # --- Admin Console ---
    @app.get("/admin-dashboard")
    @login_required(["admin"])
    def admin_dashboard_view():
        db = get_db()
        user_q = request.args.get("user_q", "").strip()
        order_status = request.args.get("order_status", "all")

        user_like = f"%{user_q}%"
        users = db.execute(
            """
            SELECT * FROM users
            WHERE (? = '' OR name LIKE ? OR email LIKE ?)
            ORDER BY id DESC
            """,
            (user_q, user_like, user_like),
        ).fetchall()

        restaurants = db.execute(
            """
            SELECT r.*, u.name AS owner_name
            FROM restaurants r
            JOIN users u ON u.id = r.owner_id
            ORDER BY r.id DESC
            """
        ).fetchall()

        orders = db.execute(
            """
            SELECT o.*, u.name AS customer_name, r.name AS restaurant_name,
                   d.name AS rider_name
            FROM orders o
            JOIN users u ON u.id = o.customer_id
            JOIN restaurants r ON r.id = o.restaurant_id
            LEFT JOIN users d ON d.id = o.delivery_partner_id
            WHERE (? = 'all' OR o.status = ?)
            ORDER BY o.id DESC
            """,
            (order_status, order_status),
        ).fetchall()

        all_orders = db.execute("SELECT * FROM orders").fetchall()
        all_users = db.execute("SELECT role FROM users").fetchall()
        users_by_role = {r: 0 for r in ("customer", "restaurant", "delivery", "admin")}
        for u in all_users:
            users_by_role[u["role"]] += 1

        orders_by_status = {s: 0 for s in ORDER_STATUSES}
        gross_revenue = 0.0
        delivered_revenue = 0.0
        online_count = 0
        cod_count = 0
        for o in all_orders:
            orders_by_status[o["status"]] += 1
            if o["status"] not in ("rejected", "cancelled"):
                gross_revenue += o["total_amount"]
            if o["status"] == "delivered":
                delivered_revenue += o["total_amount"]
            if o["payment_method"] == "online":
                online_count += 1
            else:
                cod_count += 1

        top_restaurants = db.execute(
            """
            SELECT r.id, r.name, r.cuisine, COUNT(o.id) AS orders_count,
                   COALESCE(SUM(o.total_amount), 0) AS revenue
            FROM restaurants r
            LEFT JOIN orders o ON o.restaurant_id = r.id AND o.status NOT IN ('rejected', 'cancelled')
            GROUP BY r.id
            ORDER BY revenue DESC, orders_count DESC
            """
        ).fetchall()

        summary = {
            "total_users": len(all_users),
            "users_by_role": users_by_role,
            "total_restaurants": len(restaurants),
            "open_restaurants": sum(1 for r in restaurants if r["is_open"] and r["is_approved"]),
            "total_orders": len(all_orders),
            "active_orders": sum(
                1 for o in all_orders if o["status"] in ("placed", "accepted", "preparing", "ready_for_pickup", "out_for_delivery")
            ),
            "gross_revenue": round(gross_revenue, 2),
            "delivered_revenue": round(delivered_revenue, 2),
            "online_count": online_count,
            "cod_count": cod_count,
            "orders_by_status": orders_by_status,
        }

        return render_template(
            "admin_dashboard.html",
            summary=summary,
            top_restaurants=top_restaurants,
            users=users,
            restaurants=restaurants,
            orders=orders,
            user_q=user_q,
            order_status=order_status,
            all_statuses=ORDER_STATUSES,
        )

    @app.post("/admin-dashboard/users/<int:user_id>/toggle")
    @login_required(["admin"])
    def admin_toggle_user_view(user_id):
        if user_id == g.user["id"]:
            flash("You cannot deactivate your own admin account.", "error")
            return redirect(url_for("admin_dashboard_view"))
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user:
            db.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if user["is_active"] else 1, user_id))
            db.commit()
            flash(f"Updated status for {user['name']}.", "success")
        return redirect(url_for("admin_dashboard_view"))

    @app.post("/admin-dashboard/restaurants/<int:restaurant_id>/toggle-approval")
    @login_required(["admin"])
    def admin_toggle_restaurant_view(restaurant_id):
        db = get_db()
        rest = db.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
        if rest:
            db.execute(
                "UPDATE restaurants SET is_approved = ? WHERE id = ?",
                (0 if rest["is_approved"] else 1, restaurant_id),
            )
            db.commit()
            flash(f"Updated approval for {rest['name']}.", "success")
        return redirect(url_for("admin_dashboard_view"))

    init_db(seed_if_empty=True)
    app.extensions["init_db"] = init_db
    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        debug=os.environ.get("FLASK_DEBUG") == "1",
        port=int(os.environ.get("PORT", 5000)),
    )
