from __future__ import annotations

import calendar as month_calendar
import os
import re
import secrets
import sys
import time as time_module
from collections import OrderedDict
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pymysql
from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for
from markupsafe import Markup, escape
from pymysql.cursors import DictCursor
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
MYSQL_HOST = os.environ.get("CARBOOKING_DB_HOST", os.environ.get("DB_HOST", "127.0.0.1"))
MYSQL_PORT = int(os.environ.get("CARBOOKING_DB_PORT", os.environ.get("DB_PORT", "3307")))
MYSQL_USER = os.environ.get("CARBOOKING_DB_USER", os.environ.get("DB_USER", "root"))
MYSQL_PASSWORD = os.environ.get("CARBOOKING_DB_PASSWORD", os.environ.get("DB_PASS", ""))
MYSQL_DATABASE = os.environ.get("CARBOOKING_DB_NAME", "carbooking")
APP_NAME = "ระบบจองรถบริษัท"
CSRF_FIELD = "_csrf_token"
CSRF_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
ACTIVE_BOOKING_STATUS = "approved"
VEHICLE_360_FRAME_COUNT = 16

THAI_MONTHS_FULL = ["", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
THAI_DAYS_SHORT = ["อา.", "จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส."]
THAI_DAYS_FULL_ISO = ["", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
LEGACY_PHP_ROUTES = {
    "/index.php": "/",
    "/login.php": "/login",
    "/logout.php": "/logout",
    "/register.php": "/register",
    "/booking.php": "/booking",
    "/calendar.php": "/calendar",
    "/day-detail.php": "/day-detail",
    "/my_bookings.php": "/my_bookings",
    "/profile.php": "/profile",
    "/admin.php": "/admin",
    "/api/check_conflict.php": "/api/check_conflict",
    "/api/realtime_version.php": "/api/realtime_version",
    "/api/cancel_booking.php": "/api/cancel_booking",
}

app = Flask(__name__, static_folder="assets", static_url_path="/assets")
app.config.update(
    SECRET_KEY=os.environ.get("CARBOOKING_SECRET_KEY", "dev-carbooking-change-me"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
app.permanent_session_lifetime = timedelta(hours=8)


def mysql_connect(database: str | None = MYSQL_DATABASE, autocommit: bool = True):
    return pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=database,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=autocommit,
    )


def db():
    conn = getattr(g, "db_conn", None)
    if conn is None or not getattr(conn, "open", False):
        conn = mysql_connect()
        g.db_conn = conn
    return conn


@app.teardown_request
def close_request_db(_exc=None) -> None:
    conn = getattr(g, "db_conn", None)
    if conn is not None:
        conn.close()
        g.db_conn = None


def sql_params(sql: str) -> str:
    return sql.replace("?", "%s")


def query_all(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with db().cursor() as cur:
        cur.execute(sql_params(sql), tuple(params))
        return list(cur.fetchall())


def query_one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    with db().cursor() as cur:
        cur.execute(sql_params(sql), tuple(params))
        return cur.fetchone()


def scalar(sql: str, params: tuple | list = (), default=0):
    row = query_one(sql, params)
    if not row:
        return default
    return next(iter(row.values()))


def execute(sql: str, params: tuple | list = ()) -> int:
    with db().cursor() as cur:
        cur.execute(sql_params(sql), tuple(params))
        return int(cur.lastrowid or cur.rowcount or 0)


def now_dt() -> datetime:
    return datetime.now().replace(second=0, microsecond=0)


def to_db(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            pass
    raise ValueError(f"Invalid datetime: {value}")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return as_datetime(value)
    except ValueError:
        return None


def dt_input(value: str | datetime | None) -> str:
    if not value:
        return ""
    return as_datetime(value).strftime("%Y-%m-%dT%H:%M")


def day_bounds(value: date) -> tuple[str, str]:
    start = datetime(value.year, value.month, value.day)
    return to_db(start), to_db(start + timedelta(days=1))


def add_months(base: date, offset: int) -> date:
    month = base.month - 1 + offset
    year = base.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def vehicle_slug(vehicle: dict) -> str:
    return str(vehicle.get("image_file") or "sedan.png").replace(".png", "")


def csrf_token() -> str:
    token = session.get(CSRF_FIELD)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_FIELD] = token
    return str(token)


def csrf_field() -> Markup:
    return Markup(f'<input type="hidden" name="{CSRF_FIELD}" value="{escape(csrf_token())}">')


@app.before_request
def load_current_user() -> None:
    g.current_user = None
    uid = session.get("user_id")
    if not uid:
        return
    last_activity = float(session.get("last_activity") or 0)
    if last_activity and time_module.time() - last_activity > 8 * 60 * 60:
        session.clear()
        return
    row = query_one("SELECT id,name,email,department,phone,role,is_active FROM users WHERE id=? LIMIT 1", (uid,))
    if not row or int(row.get("is_active") or 0) != 1:
        session.clear()
        return
    session["last_activity"] = time_module.time()
    g.current_user = row


@app.before_request
def enforce_csrf() -> None:
    if request.method not in CSRF_METHODS or request.endpoint == "static":
        return None
    expected = session.get(CSRF_FIELD)
    supplied = request.headers.get("X-CSRF-Token") or request.form.get(CSRF_FIELD)
    if expected and supplied and secrets.compare_digest(str(expected), str(supplied)):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": "Invalid CSRF token"}), 400
    abort(400, "Invalid CSRF token")


@app.after_request
def add_response_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint == "static":
        response.cache_control.public = True
        response.cache_control.max_age = 86400
    elif request.path.startswith("/api/") or session.get("user_id"):
        response.cache_control.no_store = True
    return response


def get_current_user() -> dict | None:
    return getattr(g, "current_user", None)


def is_logged_in() -> bool:
    return get_current_user() is not None


def is_admin() -> bool:
    user = get_current_user()
    return bool(user and user.get("role") == "admin")


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            return redirect(url_for("login", redirect=request.full_path.rstrip("?")))
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if not is_admin():
            return redirect(url_for("dashboard", error="forbidden"))
        return fn(*args, **kwargs)
    return wrapper


def safe_redirect(target: str | None, fallback: str = "/") -> str:
    if not target:
        return fallback
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc:
        return fallback
    if target.startswith("/"):
        return LEGACY_PHP_ROUTES.get(parsed.path, parsed.path) + (f"?{parsed.query}" if parsed.query else "")
    return fallback


@app.context_processor
def inject_globals():
    current_path = request.path.strip("/").replace(".php", "") or "index"
    return {
        "APP_NAME": APP_NAME,
        "current_user": get_current_user(),
        "is_logged_in": is_logged_in,
        "is_admin": is_admin,
        "now": now_dt,
        "current_year": now_dt().year,
        "current_path": current_path,
        "csrf_token": csrf_token,
        "csrf_field": csrf_field,
        "thai_dt": thai_dt,
        "vehicle_360_frame_count": VEHICLE_360_FRAME_COUNT,
    }


@app.template_filter("time")
def filter_time(value) -> str:
    return as_datetime(value).strftime("%H:%M")


@app.template_filter("date")
def filter_date(value) -> str:
    return as_datetime(value).strftime("%d/%m/%Y")


@app.template_filter("thai_date")
def filter_thai_date(value) -> str:
    if isinstance(value, datetime):
        d = value.date()
    elif isinstance(value, date):
        d = value
    else:
        d = as_datetime(value).date()
    return f"{d.day} {THAI_MONTHS_FULL[d.month]} {d.year + 543}"


def thai_dt(value: str | datetime | None) -> str:
    if not value:
        return "-"
    return as_datetime(value).strftime("%d/%m/%Y %H:%M")


@app.template_filter("duration")
def filter_duration(minutes) -> str:
    minutes = int(minutes or 0)
    h, m = divmod(minutes, 60)
    if h and m:
        return f"{h} ชม. {m} นาที"
    if h:
        return f"{h} ชม."
    return f"{m} นาที"


def active_vehicles() -> list[dict]:
    return query_all("SELECT * FROM vehicles WHERE is_active=1 ORDER BY model")


def has_conflict(vehicle_id: int, start: datetime, end: datetime, exclude_id: int = 0) -> bool:
    row = query_one(
        """
        SELECT id FROM bookings
        WHERE vehicle_id=? AND status='approved'
          AND id != ?
          AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (vehicle_id, exclude_id, to_db(end), to_db(start)),
    )
    return row is not None


def get_realtime_state(now: datetime | None = None) -> dict:
    now = now or now_dt()
    row = query_one("SELECT COUNT(*) AS total, MAX(updated_at) AS max_updated FROM bookings") or {}
    transition = query_one(
        """
        SELECT MIN(next_at) AS next_transition FROM (
            SELECT MIN(start_time) AS next_at FROM bookings WHERE status='approved' AND start_time > ?
            UNION ALL
            SELECT MIN(end_time) AS next_at FROM bookings WHERE status='approved' AND end_time > ?
        ) AS upcoming WHERE next_at IS NOT NULL
        """,
        (to_db(now), to_db(now)),
    ) or {}
    max_updated = row.get("max_updated")
    version_ts = int(as_datetime(max_updated).timestamp()) if max_updated else 0
    next_transition = transition.get("next_transition")
    if next_transition:
        next_transition = as_datetime(next_transition).isoformat(timespec="seconds")
    return {
        "version": f"{int(row.get('total') or 0)}:{version_ts}",
        "next_transition": next_transition,
        "server_time": now.isoformat(timespec="seconds"),
        "poll_ms": 15000,
    }


def realtime_context(now: datetime | None = None) -> dict:
    state = get_realtime_state(now)
    return {
        "enable_realtime": True,
        "realtime_version": state["version"],
        "next_transition": state["next_transition"],
        "realtime_poll_ms": state["poll_ms"],
    }


@app.route("/health")
@app.route("/health/live")
def health_live():
    return {"status": "ok", "app": "carbooking"}


@app.route("/health/ready")
def health_ready():
    scalar("SELECT COUNT(*) AS c FROM vehicles")
    return {"status": "ready", "database": MYSQL_DATABASE, "host": MYSQL_HOST, "port": MYSQL_PORT}


@app.route("/index")
@app.route("/")
def dashboard():
    now = now_dt()
    vehicles = active_vehicles()
    today_start = datetime(now.year, now.month, now.day)
    tomorrow = today_start + timedelta(days=1)
    current_rows = query_all(
        """
        SELECT b.*, u.name AS user_name FROM bookings b
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved' AND b.start_time <= ? AND b.end_time > ?
        ORDER BY b.start_time
        """,
        (to_db(now), to_db(now)),
    )
    next_rows = query_all(
        """
        SELECT b.*, u.name AS user_name FROM bookings b
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved' AND b.start_time > ?
        ORDER BY b.start_time
        """,
        (to_db(now),),
    )
    current = {int(row["vehicle_id"]): row for row in current_rows}
    upcoming = {}
    for row in next_rows:
        upcoming.setdefault(int(row["vehicle_id"]), row)
    stats = {
        "total": len(vehicles),
        "free": sum(1 for vehicle in vehicles if int(vehicle["id"]) not in current),
        "today": int(scalar("SELECT COUNT(*) AS c FROM bookings WHERE status='approved' AND start_time >= ? AND start_time < ?", (to_db(today_start), to_db(tomorrow)))),
    }
    my_count = 0
    if is_logged_in():
        my_count = int(scalar("SELECT COUNT(*) AS c FROM bookings WHERE user_id=? AND status='approved' AND end_time > ?", (get_current_user()["id"], to_db(now))))
    recent = query_all(
        """
        SELECT b.*, v.model, v.plate_no, v.image_file, v.color, u.name AS user_name
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved'
        ORDER BY b.start_time DESC
        LIMIT 8
        """
    )
    for row in recent:
        row["start_time"] = as_datetime(row["start_time"])
        row["end_time"] = as_datetime(row["end_time"])

    today_per_page_options = [5, 10, 15, 20]
    today_per_page = int(request.args.get("today_per_page") or 5)
    if today_per_page not in today_per_page_options:
        today_per_page = 5
    today_bookings = stats["today"]
    today_total_pages = max(1, (today_bookings + today_per_page - 1) // today_per_page)
    today_page = max(1, min(int(request.args.get("today_page") or 1), today_total_pages))
    today_offset = (today_page - 1) * today_per_page
    today_list = query_all(
        """
        SELECT b.*, v.model AS room_name, v.color AS room_color, v.plate_no, u.name AS user_name, u.department
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved' AND b.start_time >= ? AND b.start_time < ?
        ORDER BY b.start_time ASC, b.id ASC
        LIMIT ? OFFSET ?
        """,
        (to_db(today_start), to_db(tomorrow), today_per_page, today_offset),
    )
    for row in today_list:
        row["start_time"] = as_datetime(row["start_time"])
        row["end_time"] = as_datetime(row["end_time"])

    rooms = []
    for vehicle in vehicles:
        mapped = dict(vehicle)
        mapped["name"] = vehicle["model"]
        mapped["capacity"] = vehicle["seats"]
        mapped["facilities"] = f"{vehicle['plate_no']} · {vehicle['type']} · {vehicle['fuel']}"
        rooms.append(mapped)

    return render_template(
        "dashboard.html",
        vehicles=vehicles,
        rooms=rooms,
        current=current,
        upcoming=upcoming,
        room_status=current,
        room_next=upcoming,
        stats=stats,
        total_rooms=stats["total"],
        free_now=stats["free"],
        today_bookings=today_bookings,
        my_bookings=my_count,
        my_count=my_count,
        recent=recent,
        today_list=today_list,
        today_per_page=today_per_page,
        today_page=today_page,
        today_total_pages=today_total_pages,
        today_page_size_options=today_per_page_options,
        today_showing_from=today_offset + 1 if today_bookings else 0,
        today_showing_to=min(today_bookings, today_offset + len(today_list)),
        now=now,
        **realtime_context(now),
    )


@app.route("/<path:legacy_path>.php", methods=["GET", "POST"])
def legacy_php(legacy_path: str):
    target = LEGACY_PHP_ROUTES.get(f"/{legacy_path}.php", f"/{legacy_path}")
    if request.query_string:
        target += "?" + request.query_string.decode("utf-8", "ignore")
    return redirect(target)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = query_one("SELECT * FROM users WHERE email=? AND is_active=1", (email,))
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["last_activity"] = time_module.time()
            csrf_token()
            return redirect(safe_redirect(request.args.get("redirect") or request.args.get("next"), url_for("dashboard")))
        return render_template("login.html", error="อีเมลหรือรหัสผ่านไม่ถูกต้อง")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("dashboard"))


@app.route("/register", methods=["GET", "POST"])
def register():
    errors: list[str] = []
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", password)
        if not name or not email:
            errors.append("กรุณากรอกชื่อและอีเมล")
        if len(password) < 6:
            errors.append("รหัสผ่านต้องมีอย่างน้อย 6 ตัวอักษร")
        if password != confirm:
            errors.append("ยืนยันรหัสผ่านไม่ตรงกัน")
        if query_one("SELECT id FROM users WHERE email=?", (email,)):
            errors.append("อีเมลนี้มีผู้ใช้งานแล้ว")
        if not errors:
            uid = execute(
                "INSERT INTO users (name,email,department,phone,password_hash) VALUES (?,?,?,?,?)",
                (name, email, department, phone, generate_password_hash(password)),
            )
            session["user_id"] = uid
            session["last_activity"] = time_module.time()
            csrf_token()
            return redirect(url_for("dashboard"))
    return render_template("register.html", errors=errors)


@app.route("/booking", methods=["GET", "POST"])
@login_required
def booking():
    edit_id = int(request.args.get("edit") or 0)
    existing = None
    if edit_id:
        existing = query_one("SELECT * FROM bookings WHERE id=?", (edit_id,))
        if not existing or (existing["user_id"] != get_current_user()["id"] and not is_admin()):
            abort(403)

    default_start = now_dt() + timedelta(hours=1)
    if request.args.get("date") and re.match(r"^\d{4}-\d{2}-\d{2}$", request.args["date"]):
        selected_date = datetime.strptime(request.args["date"], "%Y-%m-%d")
        default_start = selected_date.replace(hour=max(now_dt().hour + 1, 9), minute=0)
    default_end = default_start + timedelta(hours=1)
    values = {
        "vehicle_id": request.args.get("vehicle", ""),
        "title": "",
        "destination": "",
        "passengers": 1,
        "start_time": dt_input(default_start),
        "end_time": dt_input(default_end),
        "notes": "",
    }
    if existing:
        for key in ("vehicle_id", "title", "destination", "passengers", "notes"):
            values[key] = existing[key]
        values["start_time"] = dt_input(existing["start_time"])
        values["end_time"] = dt_input(existing["end_time"])

    errors: list[str] = []
    if request.method == "POST":
        values = {key: request.form.get(key, "").strip() for key in ["vehicle_id", "title", "destination", "passengers", "start_time", "end_time", "notes"]}
        start = parse_dt(values.get("start_time"))
        end = parse_dt(values.get("end_time"))
        try:
            vehicle_id = int(values["vehicle_id"])
            passengers = max(1, int(values["passengers"] or 1))
        except ValueError:
            vehicle_id = 0
            passengers = 1
            errors.append("ข้อมูลรถหรือจำนวนผู้โดยสารไม่ถูกต้อง")
        vehicle = query_one("SELECT * FROM vehicles WHERE id=? AND is_active=1", (vehicle_id,)) if vehicle_id else None
        if not vehicle:
            errors.append("ไม่พบรถที่เลือกหรือรถถูกปิดใช้งาน")
        elif passengers > int(vehicle["seats"]):
            errors.append(f"จำนวนผู้โดยสารเกินจำนวนที่นั่งของ {vehicle['model']}")
        if not start or not end or end <= start:
            errors.append("ช่วงเวลาไม่ถูกต้อง")
        elif not existing and start < now_dt():
            errors.append("ไม่สามารถจองย้อนหลังได้")
        if not values["title"] or not values["destination"]:
            errors.append("กรุณากรอกวัตถุประสงค์และปลายทาง")
        if start and end and not errors and has_conflict(vehicle_id, start, end, edit_id):
            errors.append("รถคันนี้ถูกจองในช่วงเวลาดังกล่าวแล้ว")
        if not errors and start and end:
            if existing:
                execute(
                    """
                    UPDATE bookings
                    SET vehicle_id=?, title=?, destination=?, passengers=?, start_time=?, end_time=?, notes=?, updated_at=CURRENT_TIMESTAMP
                    WHERE id=?
                    """,
                    (vehicle_id, values["title"], values["destination"], passengers, to_db(start), to_db(end), values["notes"], edit_id),
                )
                return redirect(url_for("dashboard", success="updated"))
            execute(
                """
                INSERT INTO bookings (vehicle_id,user_id,title,destination,passengers,start_time,end_time,status,notes)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (vehicle_id, get_current_user()["id"], values["title"], values["destination"], passengers, to_db(start), to_db(end), ACTIVE_BOOKING_STATUS, values["notes"]),
            )
            return redirect(url_for("dashboard", success="booked"))

    return render_template("booking.html", vehicles=active_vehicles(), values=values, errors=errors, edit_id=edit_id, is_edit=bool(edit_id), now_local=dt_input(now_dt()))


@app.route("/calendar")
def calendar_view():
    month_offset = int(request.args.get("month") or 0)
    selected_month = add_months(date(now_dt().year, now_dt().month, 1), month_offset)
    first_weekday, days_in_month = month_calendar.monthrange(selected_month.year, selected_month.month)
    sunday_offset = (first_weekday + 1) % 7
    month_start = datetime(selected_month.year, selected_month.month, 1)
    month_end = datetime(add_months(selected_month, 1).year, add_months(selected_month, 1).month, 1)
    rows = query_all(
        """
        SELECT b.*, v.id AS room_id, v.model AS room_name, v.plate_no, v.color AS room_color,
               u.name AS user_name, u.department
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved' AND b.start_time >= ? AND b.start_time < ?
        ORDER BY b.start_time
        """,
        (to_db(month_start), to_db(month_end)),
    )
    booking_map: dict[int, list[dict]] = {}
    for row in rows:
        start = as_datetime(row["start_time"])
        row["start_time"] = start
        row["end_time"] = as_datetime(row["end_time"])
        booking_map.setdefault(start.day, []).append(row)
    today = now_dt().date()
    cells = [{"empty": True} for _ in range(sunday_offset)]
    for day_num in range(1, days_in_month + 1):
        cell_date = date(selected_month.year, selected_month.month, day_num)
        cells.append({
            "empty": False,
            "day": day_num,
            "date": cell_date,
            "is_today": cell_date == today,
            "is_past": cell_date < today,
            "is_sunday": cell_date.weekday() == 6,
            "bookings": booking_map.get(day_num, []),
        })
    while len(cells) % 7:
        cells.append({"empty": True})
    return render_template("calendar.html", page_title="ตารางจองรถ", month_offset=month_offset, month=selected_month.month, year=selected_month.year, thai_month=THAI_MONTHS_FULL[selected_month.month], thai_days=THAI_DAYS_SHORT, cells=cells, rooms=active_vehicles(), vehicles=active_vehicles(), **realtime_context())


@app.route("/day-detail")
def day_detail():
    date_param = request.args.get("date") or now_dt().date().isoformat()
    if date_param == "today" or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_param):
        date_param = now_dt().date().isoformat()
    selected = datetime.strptime(date_param, "%Y-%m-%d").date()
    selected_start, selected_end = day_bounds(selected)
    rows = query_all(
        """
        SELECT b.*, v.model, v.plate_no, v.color, v.location, v.seats, v.id AS vehicle_id,
               u.name AS user_name, u.department
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        JOIN users u ON u.id=b.user_id
        WHERE b.status='approved' AND b.start_time >= ? AND b.start_time < ?
        ORDER BY b.start_time
        """,
        (selected_start, selected_end),
    )
    by_vehicle: OrderedDict[int, dict] = OrderedDict()
    for row in rows:
        row["start_time"] = as_datetime(row["start_time"])
        row["end_time"] = as_datetime(row["end_time"])
        vid = int(row["vehicle_id"])
        if vid not in by_vehicle:
            by_vehicle[vid] = {"info": {"name": row["model"], "color": row["color"], "location": row["location"], "capacity": row["seats"], "plate_no": row["plate_no"]}, "bookings": []}
        by_vehicle[vid]["bookings"].append(row)
    today = now_dt().date()
    display_date = f"วัน{THAI_DAYS_FULL_ISO[selected.isoweekday()]}ที่ {selected.day} {THAI_MONTHS_FULL[selected.month]} {selected.year + 543}"
    return render_template("day_detail.html", date_param=date_param, selected=selected, display_date=display_date, bookings=rows, by_room=list(by_vehicle.values()), prev_date=(selected - timedelta(days=1)).isoformat(), next_date=(selected + timedelta(days=1)).isoformat(), month_offset=(selected.year - today.year) * 12 + (selected.month - today.month), now=now_dt(), **realtime_context())


@app.route("/my_bookings")
@app.route("/my-bookings")
@login_required
def my_bookings():
    filter_value = request.args.get("filter", "upcoming")
    if filter_value not in {"upcoming", "past", "cancelled", "all"}:
        filter_value = "upcoming"
    now = now_dt()
    sql = """
        SELECT b.*, v.model AS room_name, v.color AS room_color, v.location, v.plate_no, v.image_file
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        WHERE b.user_id=?
    """
    params: list = [get_current_user()["id"]]
    if filter_value == "cancelled":
        sql += " AND b.status='cancelled'"
    elif filter_value == "all":
        sql += " AND b.status IN ('approved','cancelled')"
    else:
        sql += " AND b.status='approved'"
    if filter_value == "upcoming":
        sql += " AND b.end_time > ?"
        params.append(to_db(now))
    elif filter_value == "past":
        sql += " AND b.end_time <= ?"
        params.append(to_db(now))
    sql += " ORDER BY b.start_time " + ("DESC" if filter_value in {"past", "all", "cancelled"} else "ASC")
    rows = query_all(sql, params)
    for row in rows:
        row["start_time"] = as_datetime(row["start_time"])
        row["end_time"] = as_datetime(row["end_time"])
    cancelled_count = int(scalar("SELECT COUNT(*) AS c FROM bookings WHERE user_id=? AND status='cancelled'", (get_current_user()["id"],)))
    return render_template("my_bookings.html", filter_value=filter_value, bookings=rows, cancelled_count=cancelled_count, now=now, **realtime_context(now))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    msg = ""
    msg_type = "success"
    user = get_current_user()
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "update_profile":
            name = request.form.get("name", "").strip()
            department = request.form.get("department", "").strip()
            phone = request.form.get("phone", "").strip()
            if name:
                execute("UPDATE users SET name=?, department=?, phone=? WHERE id=?", (name, department, phone, user["id"]))
                msg = "อัปเดตข้อมูลโปรไฟล์เรียบร้อยแล้ว"
        elif action == "change_password":
            old = request.form.get("old_password", "")
            new = request.form.get("new_password", "")
            confirm = request.form.get("confirm_password", "")
            row = query_one("SELECT password_hash FROM users WHERE id=?", (user["id"],))
            if not row or not check_password_hash(row["password_hash"], old):
                msg, msg_type = "รหัสผ่านเดิมไม่ถูกต้อง", "error"
            elif len(new) < 6:
                msg, msg_type = "รหัสผ่านใหม่ต้องมีอย่างน้อย 6 ตัวอักษร", "error"
            elif new != confirm:
                msg, msg_type = "ยืนยันรหัสผ่านใหม่ไม่ตรงกัน", "error"
            else:
                execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), user["id"]))
                msg = "เปลี่ยนรหัสผ่านเรียบร้อยแล้ว"
    user_data = query_one("SELECT * FROM users WHERE id=?", (user["id"],))
    return render_template("profile.html", user_data=user_data, msg=msg, msg_type=msg_type)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "vehicle_toggle":
            execute("UPDATE vehicles SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?", (int(request.form.get("vehicle_id") or 0),))
        elif action == "vehicle_save":
            vehicle_id = int(request.form.get("vehicle_id") or 0)
            data = (
                request.form.get("model", "").strip(),
                request.form.get("plate_no", "").strip(),
                request.form.get("type", "").strip(),
                int(request.form.get("seats") or 4),
                request.form.get("fuel", "").strip(),
                request.form.get("location", "").strip(),
                request.form.get("image_file", "").strip() or "sedan.png",
                request.form.get("color", "").strip() or "#2563eb",
            )
            if vehicle_id:
                execute("UPDATE vehicles SET model=?, plate_no=?, type=?, seats=?, fuel=?, location=?, image_file=?, color=? WHERE id=?", data + (vehicle_id,))
            else:
                execute("INSERT INTO vehicles (model,plate_no,type,seats,fuel,location,image_file,color) VALUES (?,?,?,?,?,?,?,?)", data)
        return redirect(url_for("admin"))
    bookings = query_all(
        """
        SELECT b.*, v.model, v.plate_no, v.image_file, u.name AS user_name, u.department
        FROM bookings b
        JOIN vehicles v ON v.id=b.vehicle_id
        JOIN users u ON u.id=b.user_id
        ORDER BY b.created_at DESC
        LIMIT 120
        """
    )
    vehicles = query_all("SELECT * FROM vehicles ORDER BY model")
    users = query_all("SELECT id,name,email,department,phone,role,is_active,created_at FROM users ORDER BY name")
    start_today = datetime.combine(date.today(), datetime.min.time())
    end_today = start_today + timedelta(days=1)
    admin_stats = {
        "total_vehicles": scalar("SELECT COUNT(*) FROM vehicles"),
        "active_vehicles": scalar("SELECT COUNT(*) FROM vehicles WHERE is_active=1"),
        "active_bookings": scalar("SELECT COUNT(*) FROM bookings WHERE status='approved' AND end_time > ?", (to_db(now_dt()),)),
        "today_bookings": scalar(
            "SELECT COUNT(*) FROM bookings WHERE status='approved' AND start_time < ? AND end_time > ?",
            (to_db(end_today), to_db(start_today)),
        ),
        "total_users": scalar("SELECT COUNT(*) FROM users"),
        "active_users": scalar("SELECT COUNT(*) FROM users WHERE is_active=1"),
    }
    return render_template(
        "admin.html",
        bookings=bookings,
        vehicles=vehicles,
        users=users,
        admin_stats=admin_stats,
        now=now_dt(),
        **realtime_context(),
    )


@app.route("/api/check_conflict")
@app.route("/api/check-conflict")
def api_check_conflict():
    try:
        vehicle_id = int(request.args.get("vehicle_id") or request.args.get("room_id") or 0)
        start = parse_dt(request.args.get("start") or "")
        end = parse_dt(request.args.get("end") or "")
        exclude = int(request.args.get("exclude") or 0)
    except ValueError:
        return jsonify({"checked": False, "conflict": False})
    if not vehicle_id or not start or not end:
        return jsonify({"checked": False, "conflict": False})
    return jsonify({"checked": True, "conflict": has_conflict(vehicle_id, start, end, exclude)})


@app.route("/api/realtime_version")
def api_realtime_version():
    return jsonify(get_realtime_state())


@app.route("/api/cancel_booking", methods=["POST"])
@login_required
def api_cancel_booking():
    payload = request.get_json(silent=True) or {}
    booking_id = int(request.form.get("id") or request.form.get("booking_id") or payload.get("id") or payload.get("booking_id") or 0)
    booking = query_one("SELECT * FROM bookings WHERE id=?", (booking_id,))
    if not booking or (booking["user_id"] != get_current_user()["id"] and not is_admin()):
        return jsonify({"success": False, "error": "forbidden"}), 403
    execute("UPDATE bookings SET status='cancelled', updated_at=CURRENT_TIMESTAMP WHERE id=?", (booking_id,))
    return jsonify({"success": True})


@app.post("/cancel/<int:booking_id>")
@login_required
def cancel_booking(booking_id: int):
    booking = query_one("SELECT * FROM bookings WHERE id=?", (booking_id,))
    if not booking or (booking["user_id"] != get_current_user()["id"] and not is_admin()):
        abort(403)
    execute("UPDATE bookings SET status='cancelled', updated_at=CURRENT_TIMESTAMP WHERE id=?", (booking_id,))
    return redirect(request.referrer or url_for("my_bookings"))


def ensure_column(cur, table: str, column: str, definition: str) -> None:
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema=%s AND table_name=%s AND column_name=%s LIMIT 1
        """,
        (MYSQL_DATABASE, table, column),
    )
    if not cur.fetchone():
        cur.execute(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {definition}")


def ensure_index(cur, table: str, name: str, columns: str) -> None:
    cur.execute(
        """
        SELECT 1 FROM information_schema.statistics
        WHERE table_schema=%s AND table_name=%s AND index_name=%s LIMIT 1
        """,
        (MYSQL_DATABASE, table, name),
    )
    if not cur.fetchone():
        cur.execute(f"ALTER TABLE `{table}` ADD INDEX `{name}` ({columns})")


def init_db() -> None:
    server = mysql_connect(database=None)
    with server.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    server.close()
    conn = mysql_connect()
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL UNIQUE,
                department VARCHAR(255) NOT NULL DEFAULT '',
                phone VARCHAR(50) NOT NULL DEFAULT '',
                role VARCHAR(50) NOT NULL DEFAULT 'user',
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                password_hash VARCHAR(255) NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicles (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                model VARCHAR(255) NOT NULL,
                plate_no VARCHAR(100) NOT NULL UNIQUE,
                type VARCHAR(100) NOT NULL,
                seats INT NOT NULL DEFAULT 4,
                fuel VARCHAR(100) NOT NULL DEFAULT '',
                location VARCHAR(255) NOT NULL DEFAULT '',
                image_file VARCHAR(255) NOT NULL DEFAULT '',
                color VARCHAR(20) NOT NULL DEFAULT '#2563eb',
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                vehicle_id INT NOT NULL,
                user_id INT NOT NULL,
                title VARCHAR(255) NOT NULL,
                destination VARCHAR(255) NOT NULL,
                passengers INT NOT NULL DEFAULT 1,
                start_time DATETIME NOT NULL,
                end_time DATETIME NOT NULL,
                status VARCHAR(50) NOT NULL DEFAULT 'approved',
                notes TEXT NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                FOREIGN KEY(vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
        ensure_column(cur, "users", "phone", "VARCHAR(50) NOT NULL DEFAULT ''")
        ensure_column(cur, "users", "is_active", "TINYINT(1) NOT NULL DEFAULT 1")
        ensure_index(cur, "bookings", "idx_vehicle_status_time", "vehicle_id, status, start_time, end_time")
        ensure_index(cur, "bookings", "idx_user_status_end", "user_id, status, end_time")
        ensure_index(cur, "bookings", "idx_updated_at", "updated_at")
        cur.execute("UPDATE bookings SET status='approved' WHERE status='pending'")

        cur.execute("SELECT 1 FROM users WHERE email=%s", ("admin@company.com",))
        if not cur.fetchone():
            cur.execute(
                "INSERT INTO users (name,email,department,role,password_hash) VALUES (%s,%s,%s,%s,%s)",
                ("ผู้ดูแลระบบ", "admin@company.com", "Admin", "admin", generate_password_hash("Admin@1234")),
            )
        vehicles = [
            ("Toyota Corolla Altis", "กง 1001", "Sedan", 4, "Hybrid", "อาคาร A", "sedan.png", "#2563eb"),
            ("Honda CR-V", "ขร 2020", "SUV", 5, "Benzine", "อาคาร A", "suv.png", "#059669"),
            ("Toyota Commuter", "นข 3030", "Van", 12, "Diesel", "ลานจอด B", "van.png", "#d97706"),
            ("BYD Dolphin", "อว 4040", "EV", 4, "Electric", "สถานีชาร์จ", "ev.png", "#7c3aed"),
        ]
        for vehicle in vehicles:
            cur.execute("SELECT id FROM vehicles WHERE model=%s", (vehicle[0],))
            existing = cur.fetchone()
            if existing:
                cur.execute(
                    """
                    UPDATE vehicles
                    SET plate_no=%s, type=%s, seats=%s, fuel=%s, location=%s, image_file=%s, color=%s
                    WHERE id=%s
                    """,
                    (vehicle[1], vehicle[2], vehicle[3], vehicle[4], vehicle[5], vehicle[6], vehicle[7], existing["id"]),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO vehicles (model,plate_no,type,seats,fuel,location,image_file,color)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    vehicle,
                )
        for model, *_rest in vehicles:
            cur.execute("SELECT id FROM vehicles WHERE model=%s ORDER BY id", (model,))
            rows = list(cur.fetchall())
            if len(rows) > 1:
                keep_id = rows[0]["id"]
                duplicate_ids = [row["id"] for row in rows[1:]]
                for duplicate_id in duplicate_ids:
                    cur.execute("UPDATE bookings SET vehicle_id=%s WHERE vehicle_id=%s", (keep_id, duplicate_id))
                    cur.execute("DELETE FROM vehicles WHERE id=%s", (duplicate_id,))
    conn.close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "initdb":
        init_db()
        print(f"Initialized MySQL database {MYSQL_DATABASE} on {MYSQL_HOST}:{MYSQL_PORT}")
    else:
        init_db()
        app.run(host=os.environ.get("FLASK_HOST", "127.0.0.1"), port=int(os.environ.get("FLASK_PORT", "5002")), debug=True)
