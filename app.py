import os
import time
from functools import wraps

import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, Response, jsonify, redirect, render_template, request, url_for

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCHEMA_FILE = os.path.join(BASE_DIR, "init.sql")


def get_db_connection():
    """Return a PostgreSQL connection.

    ``DATABASE_URL`` takes priority (used by Render and other PaaS providers).
    Otherwise the individual ``DB_*`` variables are used (used by Docker Compose
    and local development).
    """
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return psycopg2.connect(database_url, cursor_factory=RealDictCursor)
    return psycopg2.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ.get("DB_NAME", "atlas_university"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ.get("DB_PASSWORD", ""),
        cursor_factory=RealDictCursor,
    )


def init_database(max_attempts=30, delay_seconds=2):
    """Create the schema and seed data, retrying while PostgreSQL starts up.

    The statements in ``init.sql`` are idempotent, so this is safe to run on
    every container start. A PostgreSQL advisory lock serialises the two
    Gunicorn workers (and any other instance) so the schema is created once.
    """
    with open(SCHEMA_FILE, "r", encoding="utf-8") as schema_file:
        statements = [s.strip() for s in schema_file.read().split(";") if s.strip()]

    last_error = None
    for attempt in range(1, max_attempts + 1):
        conn = None
        try:
            conn = get_db_connection()
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_lock(72130456);")
                for statement in statements:
                    cur.execute(statement)
            conn.commit()
            app.logger.info("Database schema ready.")
            return True
        except psycopg2.OperationalError as exc:
            last_error = exc
            if conn is not None:
                conn.rollback()
            if attempt < max_attempts:
                app.logger.warning(
                    "Database not ready (attempt %s/%s): %s",
                    attempt,
                    max_attempts,
                    exc,
                )
                time.sleep(delay_seconds)
        except Exception:
            app.logger.exception("Unexpected error while initialising the database.")
            return False
        finally:
            if conn is not None:
                conn.close()

    app.logger.error("Could not initialise the database: %s", last_error)
    return False


def check_auth(username, password):
    expected_user = os.environ.get("ADMIN_USER", "admin")
    expected_pass = os.environ.get("ADMIN_PASS", "changeme")
    return username == expected_user and password == expected_pass


def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return Response(
                "Authentication required.",
                401,
                {"WWW-Authenticate": 'Basic realm="University Admin"'},
            )
        return f(*args, **kwargs)

    return decorated


def read_announcement_form():
    return (
        request.form.get("title", "").strip(),
        request.form.get("category", "").strip(),
        request.form.get("message", "").strip(),
    )


@app.route("/")
def home():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT announcement_id, title, category, message, created_at "
                "FROM announcement "
                "ORDER BY created_at DESC, announcement_id DESC LIMIT 3;"
            )
            recent_announcements = cur.fetchall()
            cur.execute("SELECT COUNT(*) AS total FROM department;")
            dept_count = cur.fetchone()["total"]
    finally:
        conn.close()

    return render_template(
        "webapp.html",
        recent_announcements=recent_announcements,
        dept_count=dept_count,
    )


@app.route("/departments")
def departments():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT department_id, department_name, description "
                "FROM department ORDER BY department_id ASC;"
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    return render_template("departments.html", departments=rows)


@app.route("/announcements")
def announcements():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT announcement_id, title, category, message, created_at "
                "FROM announcement "
                "ORDER BY created_at DESC, announcement_id DESC;"
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    return render_template("announcements.html", announcements=rows)


@app.route("/admin")
@requires_auth
def admin():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT announcement_id, title, category, message, created_at "
                "FROM announcement "
                "ORDER BY created_at DESC, announcement_id DESC;"
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    return render_template("admin.html", announcements=rows)


@app.route("/admin/add", methods=["POST"])
@requires_auth
def add_announcement():
    title, category, message = read_announcement_form()

    if title and category and message:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO announcement (title, category, message) "
                    "VALUES (%s, %s, %s);",
                    (title, category, message),
                )
            conn.commit()
        finally:
            conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/edit/<int:ann_id>", methods=["POST"])
@requires_auth
def edit_announcement(ann_id):
    title, category, message = read_announcement_form()

    if title and category and message:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE announcement SET title = %s, category = %s, message = %s "
                    "WHERE announcement_id = %s;",
                    (title, category, message, ann_id),
                )
            conn.commit()
        finally:
            conn.close()

    return redirect(url_for("admin"))


@app.route("/admin/delete/<int:ann_id>", methods=["POST"])
@requires_auth
def delete_announcement(ann_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM announcement WHERE announcement_id = %s;",
                (ann_id,),
            )
        conn.commit()
    finally:
        conn.close()

    return redirect(url_for("admin"))


@app.route("/health")
def health():
    try:
        conn = get_db_connection()
        conn.close()
        return jsonify(status="ok", database="up"), 200
    except psycopg2.Error:
        return jsonify(status="degraded", database="down"), 503


@app.errorhandler(psycopg2.Error)
def handle_database_error(error):
    app.logger.exception("Database error: %s", error)
    return (
        render_template(
            "error.html",
            message="The database is currently unavailable. Please try again.",
        ),
        500,
    )


if os.environ.get("SKIP_DB_INIT") != "1":
    init_database()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
