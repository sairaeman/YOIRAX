import os
import re
import hmac
import time
import sqlite3
import secrets
import hashlib
import smtplib
from email.message import EmailMessage
from functools import wraps
from datetime import datetime, timedelta
from flask import (
    Flask, request, redirect, url_for, session, flash,
    render_template_string, abort, send_from_directory,
    get_flashed_messages
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from PIL import Image

# ============================================================
# YOIRAX - Flask developer community
# Existing database tables are retained; new tables/columns
# are added with safe, additive migrations.
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE_DIR, "yoirax_new.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "yoirax_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("YOIRAX_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    MAX_CONTENT_LENGTH=3 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("YOIRAX_HTTPS", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
)

CATEGORIES = ["Python", "Web Development", "AI", "Apps", "Open Source", "Other"]
ALLOWED_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}

STYLE = """
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#080e1d;color:#e8f1ff;font-family:Arial,sans-serif;line-height:1.55}
nav{background:#101a30;border-bottom:1px solid #263b5a;padding:14px 5%;display:flex;gap:15px;flex-wrap:wrap;align-items:center;position:sticky;top:0;z-index:5}
nav a{color:#65e9df;text-decoration:none;font-weight:600}
.brand{font-size:23px;color:#fff;margin-right:auto;letter-spacing:1px}
main{max-width:960px;margin:26px auto;padding:0 15px}
.card{background:#111d34;border:1px solid #263958;border-radius:14px;padding:19px;margin:15px 0;overflow-wrap:anywhere}
input,textarea,select{width:100%;padding:12px;margin:7px 0 13px;background:#091326;color:#fff;border:1px solid #344866;border-radius:8px;font:inherit}
textarea{min-height:110px;resize:vertical}
button,.btn{display:inline-block;background:#19d9ca;color:#07121f;padding:10px 15px;border:0;border-radius:8px;font-weight:bold;text-decoration:none;cursor:pointer;margin:4px 4px 4px 0}
button:hover,.btn:hover{filter:brightness(1.1)}
.danger{background:#e85e78;color:#fff}.secondary{background:#344766;color:#fff}
.muted,small{color:#9aabc5}.muted{font-size:14px}
a{color:#5ce4dc}h1,h2,h3{color:#fff;line-height:1.25}
.row{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.avatar{width:76px;height:76px;border-radius:50%;object-fit:cover;border:2px solid #43d9d0}
.flash{border-left:4px solid #19d9ca;padding:10px 14px;background:#172743;margin:10px 0;border-radius:6px}
.tag{display:inline-block;background:#203454;padding:3px 9px;border-radius:20px;font-size:12px;color:#9eece8}
hr{border:0;border-top:1px solid #2b3d5a;margin:18px 0}
.inline{display:inline}.inline button{margin:0}
footer{text-align:center;color:#8295b2;padding:30px}
"""


def now():
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def columns(c, table):
    return {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            bio TEXT DEFAULT '',
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS projects(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            category TEXT DEFAULT 'Other',
            created TEXT NOT NULL,
            FOREIGN KEY(owner) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS follows(
            follower INTEGER NOT NULL,
            followed INTEGER NOT NULL,
            UNIQUE(follower,followed)
        );
        CREATE TABLE IF NOT EXISTS stars(
            user_id INTEGER NOT NULL,
            project_id INTEGER NOT NULL,
            UNIQUE(user_id,project_id)
        );
        CREATE TABLE IF NOT EXISTS comments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            project_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rate_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT NOT NULL,
            created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tokens(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL,
            purpose TEXT NOT NULL,
            expires REAL NOT NULL,
            used INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS reactions(
            user_id INTEGER NOT NULL,
            project_id INTEGER NOT NULL,
            reaction TEXT NOT NULL,
            UNIQUE(user_id,project_id)
        );
        CREATE TABLE IF NOT EXISTS reports(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reporter INTEGER NOT NULL,
            project_id INTEGER,
            comment_id INTEGER,
            reason TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS notifications(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            link TEXT NOT NULL,
            seen INTEGER DEFAULT 0,
            created TEXT NOT NULL
        );
        """)
        user_cols = columns(c, "users")
        for col, decl in [
            ("email", "TEXT"),
            ("is_verified", "INTEGER DEFAULT 1"),
            ("avatar", "TEXT DEFAULT ''"),
            ("is_admin", "INTEGER DEFAULT 0"),
        ]:
            if col not in user_cols:
                c.execute(f"ALTER TABLE users ADD COLUMN {col} {decl}")
        project_cols = columns(c, "projects")
        if "updated" not in project_cols:
            c.execute("ALTER TABLE projects ADD COLUMN updated TEXT DEFAULT ''")
        admin_name = os.environ.get("YOIRAX_ADMIN_USERNAME", "").strip().lower()
        if admin_name:
            c.execute("UPDATE users SET is_admin=1 WHERE username=?", (admin_name,))
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL")
        c.execute("CREATE INDEX IF NOT EXISTS idx_projects_owner ON projects(owner)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_comments_project ON comments(project_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id)")


init_db()


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    with db() as c:
        return c.execute(
            "SELECT id,username,bio,email,is_verified,avatar,is_admin,created FROM users WHERE id=?",
            (uid,)
        ).fetchone()


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def csrf_field():
    return '<input type="hidden" name="_csrf" value="' + csrf_token() + '">'


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("_csrf", "")
        expected = session.get("_csrf", "")
        if not sent or not expected or not hmac.compare_digest(sent, expected):
            abort(400, "Invalid or expired form token. Refresh and try again.")


def limited(key, limit=8, seconds=300):
    cutoff = time.time() - seconds
    with db() as c:
        c.execute("DELETE FROM rate_events WHERE created < ?", (cutoff - 86400,))
        count = c.execute(
            "SELECT COUNT(*) FROM rate_events WHERE key=? AND created>=?",
            (key, cutoff)
        ).fetchone()[0]
        if count >= limit:
            return False
        c.execute("INSERT INTO rate_events(key,created) VALUES(?,?)", (key, time.time()))
    return True


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in first.")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        u = current_user()
        if not u or not u["is_admin"]:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def page(content, **kwargs):
    user = current_user()
    unread = 0
    if user:
        with db() as c:
            unread = c.execute(
                "SELECT COUNT(*) FROM notifications WHERE user_id=? AND seen=0",
                (user["id"],)
            ).fetchone()[0]
    template = """
    <!doctype html><html><head>
    <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>YOIRAX - Developer Community</title><style>""" + STYLE + """</style></head><body>
    <nav><a class="brand" href="/">YOIRAX</a>
    <a href="/">Home</a><a href="/explore">Explore</a>
    {% if user %}
      <a href="/create">Create</a><a href="/u/{{user.username}}">Profile</a>
      <a href="/notifications">Alerts{% if unread %} ({{unread}}){% endif %}</a>
      {% if user.is_admin %}<a href="/admin/reports">Admin</a>{% endif %}
      <form class="inline" method="post" action="/logout">""" + csrf_field() + """<button class="secondary">Logout</button></form>
    {% else %}<a href="/login">Login</a><a href="/signup">Sign up</a>{% endif %}
    </nav><main>
    {% for cat, msg in messages %}<div class="flash">{{msg}}</div>{% endfor %}
    """ + content + """</main><footer>YOIRAX · Build. Share. Connect.</footer></body></html>"""
    return render_template_string(
        template, user=user, unread=unread,
        messages=get_flashed_messages(with_categories=True), **kwargs
    )


def send_email(to, subject, body):
    host = os.environ.get("YOIRAX_SMTP_HOST")
    username = os.environ.get("YOIRAX_SMTP_USER")
    password = os.environ.get("YOIRAX_SMTP_PASSWORD")
    sender = os.environ.get("YOIRAX_FROM_EMAIL") or username
    if not all([host, username, password, sender]):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    msg.set_content(body)
    port = int(os.environ.get("YOIRAX_SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as server:
        server.starttls()
        server.login(username, password)
        server.send_message(msg)
    return True


def create_token(user_id, purpose, minutes=60):
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    with db() as c:
        c.execute("UPDATE tokens SET used=1 WHERE user_id=? AND purpose=? AND used=0",
                  (user_id, purpose))
        c.execute("INSERT INTO tokens(user_id,token_hash,purpose,expires) VALUES(?,?,?,?)",
                  (user_id, digest, purpose, time.time() + minutes * 60))
    return raw


def add_notification(user_id, message, link):
    with db() as c:
        c.execute("INSERT INTO notifications(user_id,message,link,created) VALUES(?,?,?,?)",
                  (user_id, message[:180], link[:300], now()))


def save_avatar(file_storage, uid):
    if not file_storage or not file_storage.filename:
        return None
    ext = os.path.splitext(secure_filename(file_storage.filename))[1].lower()
    if ext not in ALLOWED_IMAGE_EXT:
        return None
    with Image.open(file_storage.stream) as img:
        img = img.convert("RGB")
        img.thumbnail((320, 320))
        fname = f"avatar_{uid}_{secrets.token_hex(6)}.jpg"
        img.save(os.path.join(UPLOAD_DIR, fname), "JPEG", quality=85)
    return fname


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    safe = os.path.basename(filename)
    path = os.path.join(UPLOAD_DIR, safe)
    if not os.path.isfile(path):
        abort(404)
    return send_from_directory(UPLOAD_DIR, safe)


@app.route("/")
def home():
    with db() as c:
        projects = c.execute("""
        SELECT p.*,u.username,u.avatar,
        (SELECT COUNT(*) FROM stars s WHERE s.project_id=p.id) star_count,
        (SELECT COUNT(*) FROM comments cm WHERE cm.project_id=p.id) comment_count
        FROM projects p JOIN users u ON u.id=p.owner
        ORDER BY p.id DESC LIMIT 30
        """).fetchall()
    return page("""
    <section class="card"><h1>Build. Share. Connect.</h1>
    <p class="muted">A community for developers, makers and curious minds.</p>
    {% if not user %}<a class="btn" href="/signup">Join YOIRAX</a>{% else %}
    <a class="btn" href="/create">Share a project</a>{% endif %}</section>
    <h2>Latest projects</h2>
    {% for p in projects %}<div class="card">
      <h2><a href="/project/{{p.id}}">{{p.name}}</a></h2>
      <p>{{p.description}}</p><span class="tag">{{p.category}}</span>
      <p><small>by <a href="/u/{{p.username}}">@{{p.username}}</a> ·
      ⭐ {{p.star_count}} · comments {{p.comment_count}}</small></p>
    </div>{% else %}<div class="card">No projects yet. Be the first to publish one.</div>{% endfor %}
    """, projects=projects)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if not limited("signup:" + ip, 5, 3600):
            abort(429)
        username = request.form.get("username", "").strip().lower()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[a-z0-9_]{3,24}", username):
            flash("Username: 3-24 letters, numbers or underscores.")
            return redirect("/signup")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Enter a valid email address.")
            return redirect("/signup")
        if len(password) < 10 or len(password) > 128:
            flash("Password must be 10-128 characters.")
            return redirect("/signup")
        smtp_ready = all(os.environ.get(x) for x in
                         ["YOIRAX_SMTP_HOST", "YOIRAX_SMTP_USER", "YOIRAX_SMTP_PASSWORD"])
        verified = 0 if smtp_ready else 1
        try:
            with db() as c:
                c.execute("""INSERT INTO users(username,password,email,is_verified,created)
                VALUES(?,?,?,?,?)""",
                (username, generate_password_hash(password), email, verified, now()))
                uid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            if smtp_ready:
                raw = create_token(uid, "verify", 60)
                link = url_for("verify_email", token=raw, _external=True)
                try:
                    send_email(email, "Verify your YOIRAX account",
                               "Open this link within 60 minutes:\n" + link)
                    flash("Account created. Check your email for the verification link.")
                except Exception:
                    app.logger.exception("Verification email failed")
                    flash("Account created but email could not be sent. Contact the site administrator.")
            else:
                flash("Account created. Email verification is not configured on this host.")
            return redirect("/login")
        except sqlite3.IntegrityError:
            flash("Username or email already registered.")
    return page("""
    <div class="card"><h2>Create your YOIRAX account</h2>
    <form method="post">""" + csrf_field() + """
    <input name="username" placeholder="Username" required maxlength="24">
    <input type="email" name="email" placeholder="Email address" required maxlength="254">
    <input type="password" name="password" placeholder="Password (10+ characters)" required minlength="10">
    <button>Sign up</button></form></div>""")


@app.route("/verify/<token>")
def verify_email(token):
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row = c.execute("""SELECT * FROM tokens WHERE token_hash=? AND purpose='verify'
        AND used=0 AND expires>?""", (digest, time.time())).fetchone()
        if not row:
            flash("Verification link is invalid or expired.")
            return redirect("/login")
        c.execute("UPDATE users SET is_verified=1 WHERE id=?", (row["user_id"],))
        c.execute("UPDATE tokens SET used=1 WHERE id=?", (row["id"],))
    flash("Email verified. You can log in.")
    return redirect("/login")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if not limited("login:" + ip, 12, 600):
            abort(429)
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        with db() as c:
            u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u and check_password_hash(u["password"], password):
            if not u["is_verified"]:
                flash("Please verify your email before logging in.")
                return redirect("/login")
            session.clear()
            session.permanent = True
            session["uid"] = u["id"]
            flash("Welcome back!")
            return redirect("/")
        flash("Incorrect username or password.")
    return page("""
    <div class="card"><h2>Login</h2><form method="post">""" + csrf_field() + """
    <input name="username" placeholder="Username" required>
    <input type="password" name="password" placeholder="Password" required>
    <button>Login</button></form><p><a href="/forgot">Forgot password?</a></p></div>""")


@app.route("/forgot", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        with db() as c:
            u = c.execute("SELECT id,email FROM users WHERE email=?", (email,)).fetchone()
        if u:
            raw = create_token(u["id"], "reset", 30)
            link = url_for("reset_password", token=raw, _external=True)
            try:
                send_email(email, "YOIRAX password reset",
                           "This link expires in 30 minutes:\n" + link)
            except Exception:
                app.logger.exception("Password reset email failed")
        flash("If the account exists and email is configured, a reset link has been sent.")
        return redirect("/login")
    return page("""<div class="card"><h2>Reset password</h2>
    <form method="post">""" + csrf_field() + """
    <input type="email" name="email" placeholder="Account email" required>
    <button>Send reset link</button></form></div>""")


@app.route("/reset/<token>", methods=["GET", "POST"])
def reset_password(token):
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row = c.execute("""SELECT * FROM tokens WHERE token_hash=? AND purpose='reset'
        AND used=0 AND expires>?""", (digest, time.time())).fetchone()
    if not row:
        flash("Reset link is invalid or expired.")
        return redirect("/forgot")
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < 10 or len(password) > 128:
            flash("Password must be 10-128 characters.")
            return redirect(request.path)
        with db() as c:
                c.execute("UPDATE users SET password=? WHERE id=?",
                      (generate_password_hash(password), row["user_id"]))
            c.execute("UPDATE tokens SET used=1 WHERE id=?", (row["id"],))
        flash("Password updated. Please log in.")
        return redirect("/login")
    return page("""<div class="card"><h2>Choose a new password</h2>
    <form method="post">""" + csrf_field() + """
    <input type="password" name="password" minlength="10" maxlength="128" required>
    <button>Update password</button></form></div>""")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("Logged out.")
    return redirect("/")


@app.route("/create", methods=["GET", "POST"])
@login_required
def create():
    user = current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "Other")
        if not name or len(name) > 80:
            flash("Project name must be 1-80 characters.")
            return redirect("/create")
        if category not in CATEGORIES:
            category = "Other"
        with db() as c:
            c.execute("""INSERT INTO projects(owner,name,description,category,created,updated)
            VALUES(?,?,?,?,?,?)""",
            (user["id"], name, description[:2000], category, now(), now()))
            pid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        flash("Project published.")
        return redirect(url_for("project", pid=pid))
    return page("""
    <div class="card"><h2>Create project</h2><form method="post">""" + csrf_field() + """
    <input name="name" placeholder="Project name" maxlength="80" required>
    <textarea name="description" placeholder="Describe your project" maxlength="2000"></textarea>
    <select name="category">{% for cat in categories %}<option>{{cat}}</option>{% endfor %}</select>
    <button>Publish project</button></form></div>""", categories=CATEGORIES)


@app.route("/project/<int:pid>")
def project(pid):
    user = current_user()
    with db() as c:
        p = c.execute("""SELECT p.*,u.username,u.avatar FROM projects p
        JOIN users u ON u.id=p.owner WHERE p.id=?""", (pid,)).fetchone()
        if not p:
            abort(404)
        count = c.execute("SELECT COUNT(*) FROM stars WHERE project_id=?", (pid,)).fetchone()[0]
        starred = bool(user and c.execute(
            "SELECT 1 FROM stars WHERE project_id=? AND user_id=?", (pid, user["id"])
        ).fetchone())
        reactions = c.execute(
            "SELECT reaction,COUNT(*) n FROM reactions WHERE project_id=? GROUP BY reaction",
            (pid,)
        ).fetchall()
        comments = c.execute("""SELECT cm.*,u.username FROM comments cm
        JOIN users u ON u.id=cm.user_id WHERE cm.project_id=? ORDER BY cm.id DESC""",
        (pid,)).fetchall()
    return page("""
    <div class="card"><h1>{{p.name}}</h1><p>{{p.description}}</p>
    <span class="tag">{{p.category}}</span>
    <p><small>by <a href="/u/{{p.username}}">@{{p.username}}</a> · ⭐ {{count}}</small></p>
    {% if user %}<form class="inline" method="post" action="/project/{{p.id}}/star">""" + csrf_field() + """
    <button>{% if starred %}Unstar{% else %}Star project{% endif %}</button></form>
    <form class="inline" method="post" action="/project/{{p.id}}/react">""" + csrf_field() + """
    <select name="reaction"><option value="like">👍 Like</option><option value="useful">💡 Useful</option><option value="inspiring">🚀 Inspiring</option></select>
    <button>React</button></form>{% endif %}
    {% for r in reactions %}<span class="tag">{{r.reaction}}: {{r.n}}</span> {% endfor %}
    {% if user and user.id==p.owner %}
    <p><a class="btn" href="/project/{{p.id}}/edit">Edit project</a></p>{% endif %}
    {% if user and (user.id==p.owner or user.is_admin) %}
    <form class="inline" method="post" action="/project/{{p.id}}/delete" onsubmit="return confirm('Delete permanently?')">""" + csrf_field() + """
    <button class="danger">Delete project</button></form>{% endif %}
    {% if user and user.id!=p.owner %}
    <form method="post" action="/report/project/{{p.id}}">""" + csrf_field() + """
    <input name="reason" placeholder="Reason for report" maxlength="300" required>
    <button class="secondary">Report project</button></form>{% endif %}
    </div>
    <div class="card"><h2>Comments</h2>
    {% if user %}<form method="post" action="/project/{{p.id}}/comment">""" + csrf_field() + """
    <textarea name="body" maxlength="1000" placeholder="Write a comment..." required></textarea>
    <button>Comment</button></form>{% endif %}
    {% for cm in comments %}<p><b>@{{cm.username}}</b>: {{cm.body}}</p>
    {% if user and (user.id==cm.user_id or user.is_admin) %}
    <form class="inline" method="post" action="/comment/{{cm.id}}/delete">""" + csrf_field() + """
    <button class="danger">Delete</button></form>{% endif %}
    {% if user and user.id!=cm.user_id %}
    <form class="inline" method="post" action="/report/comment/{{cm.id}}">""" + csrf_field() + """
    <input type="hidden" name="reason" value="Inappropriate comment"><button class="secondary">Report</button></form>
    {% endif %}<hr>{% else %}<p>No comments yet.</p>{% endfor %}
    </div>""", p=p, count=count, starred=starred, comments=comments, reactions=reactions)


@app.route("/project/<int:pid>/edit", methods=["GET", "POST"])
@login_required
def edit_project(pid):
    user = current_user()
    with db() as c:
        p = c.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        abort(404)
    if p["owner"] != user["id"]:
        abort(403)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "Other")
        if not name or len(name) > 80:
            flash("Name must be 1-80 characters.")
            return redirect(request.path)
        if category not in CATEGORIES:
            category = "Other"
        with db() as c:
            c.execute("""UPDATE projects SET name=?,description=?,category=?,updated=?
            WHERE id=?""", (name, description[:2000], category, now(), pid))
        flash("Project updated.")
        return redirect(url_for("project", pid=pid))
    return page("""
    <div class="card"><h2>Edit project</h2><form method="post">""" + csrf_field() + """
    <input name="name" value="{{p.name}}" maxlength="80" required>
    <textarea name="description" maxlength="2000">{{p.description}}</textarea>
    <select name="category">{% for cat in categories %}
    <option value="{{cat}}" {% if p.category==cat %}selected{% endif %}>{{cat}}</option>
    {% endfor %}</select><button>Save changes</button></form></div>""",
    p=p, categories=CATEGORIES)


@app.route("/project/<int:pid>/delete", methods=["POST"])
@login_required
def delete_project(pid):
    user = current_user()
    with db() as c:
        p = c.execute("SELECT owner FROM projects WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        if p["owner"] != user["id"] and not user["is_admin"]:
            abort(403)
        c.execute("DELETE FROM stars WHERE project_id=?", (pid,))
        c.execute("DELETE FROM comments WHERE project_id=?", (pid,))
        c.execute("DELETE FROM reactions WHERE project_id=?", (pid,))
        c.execute("DELETE FROM reports WHERE project_id=?", (pid,))
        c.execute("DELETE FROM projects WHERE id=?", (pid,))
    flash("Project deleted.")
    next_url = request.form.get("next", "")
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(url_for("home"))


@app.route("/project/<int:pid>/star", methods=["POST"])
@login_required
def star(pid):
    user = current_user()
    with db() as c:
        p = c.execute("SELECT owner,name FROM projects WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        exists = c.execute("SELECT 1 FROM stars WHERE user_id=? AND project_id=?",
                           (user["id"], pid)).fetchone()
        if exists:
            c.execute("DELETE FROM stars WHERE user_id=? AND project_id=?", (user["id"], pid))
        else:
            c.execute("INSERT OR IGNORE INTO stars(user_id,project_id) VALUES(?,?)",
                      (user["id"], pid))
            if p["owner"] != user["id"]:
                add_notification(p["owner"], "@" + user["username"] + " starred " + p["name"],
                                 url_for("project", pid=pid))
    return redirect(url_for("project", pid=pid))


@app.route("/project/<int:pid>/react", methods=["POST"])
@login_required
def react(pid):
    user = current_user()
    reaction = request.form.get("reaction", "like")
    if reaction not in ["like", "useful", "inspiring"]:
        abort(400)
    with db() as c:
        if not c.execute("SELECT id FROM projects WHERE id=?", (pid,)).fetchone():
            abort(404)
        c.execute("""INSERT INTO reactions(user_id,project_id,reaction) VALUES(?,?,?)
        ON CONFLICT(user_id,project_id) DO UPDATE SET reaction=excluded.reaction""",
        (user["id"], pid, reaction))
    return redirect(url_for("project", pid=pid))


@app.route("/project/<int:pid>/comment", methods=["POST"])
@login_required
def comment(pid):
    user = current_user()
    body = request.form.get("body", "").strip()
    if not body or len(body) > 1000:
        flash("Comment must be 1-1000 characters.")
        return redirect(url_for("project", pid=pid))
    with db() as c:
        p = c.execute("SELECT owner,name FROM projects WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        c.execute("INSERT INTO comments(user_id,project_id,body,created) VALUES(?,?,?,?)",
                  (user["id"], pid, body, now()))
        if p["owner"] != user["id"]:
            add_notification(p["owner"], "@" + user["username"] + " commented on " + p["name"],
                             url_for("project", pid=pid))
    return redirect(url_for("project", pid=pid))@app.route("/comment/<int:cid>/delete", methods=["POST"])
@login_required
def delete_comment(cid):
    user = current_user()
    with db() as c:
        cm = c.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
        if not cm:
            abort(404)
        if cm["user_id"] != user["id"] and not user["is_admin"]:
            abort(403)
        pid = cm["project_id"]
        c.execute("DELETE FROM comments WHERE id=?", (cid,))
        c.execute("DELETE FROM reports WHERE comment_id=?", (cid,))
    return redirect(url_for("project", pid=pid))


@app.route("/explore")
def explore():
    q = request.args.get("q", "").strip()[:100]
    category = request.args.get("category", "")
    sql = """SELECT p.*,u.username,
    (SELECT COUNT(*) FROM stars s WHERE s.project_id=p.id) star_count
    FROM projects p JOIN users u ON u.id=p.owner WHERE
    (p.name LIKE ? OR p.description LIKE ? OR u.username LIKE ?)"""
    args = [f"%{q}%", f"%{q}%", f"%{q}%"]
    if category in CATEGORIES:
        sql += " AND p.category=?"
        args.append(category)
    sql += " ORDER BY p.id DESC LIMIT 60"
    with db() as c:
        projects = c.execute(sql, args).fetchall()
    return page("""
    <h1>Explore projects</h1><div class="card"><form method="get">
    <input name="q" placeholder="Search projects or developers" value="{{q}}">
    <select name="category"><option value="">All categories</option>
    {% for cat in categories %}<option {% if cat==category %}selected{% endif %}>{{cat}}</option>{% endfor %}</select>
    <button>Search</button></form></div>
    {% for p in projects %}<div class="card"><h2><a href="/project/{{p.id}}">{{p.name}}</a></h2>
    <p>{{p.description}}</p><small>{{p.category}} · @{{p.username}} · ⭐ {{p.star_count}}</small></div>
    {% else %}<p>No projects found.</p>{% endfor %}
    """, projects=projects, q=q, category=category, categories=CATEGORIES)


@app.route("/u/<username>", methods=["GET", "POST"])
def profile(username):
    viewer = current_user()
    if request.method == "POST":
        if not viewer or viewer["username"] != username.lower():
            abort(403)
        bio = request.form.get("bio", "").strip()[:300]
        avatar_name = save_avatar(request.files.get("avatar"), viewer["id"])
        with db() as c:
            if avatar_name:
                c.execute("UPDATE users SET bio=?, avatar=? WHERE id=?",
                          (bio, avatar_name, viewer["id"]))
            else:
                c.execute("UPDATE users SET bio=? WHERE id=?", (bio, viewer["id"]))
        flash("Profile updated.")
        return redirect(url_for("profile", username=viewer["username"]))

    with db() as c:
        person = c.execute("SELECT id,username,bio,created,avatar FROM users WHERE username=?",
                           (username.lower(),)).fetchone()
        if not person:
            abort(404)
        projects = c.execute("SELECT * FROM projects WHERE owner=? ORDER BY id DESC",
                             (person["id"],)).fetchall()
        followers = c.execute("SELECT COUNT(*) FROM follows WHERE followed=?",
                              (person["id"],)).fetchone()[0]
        following = c.execute("SELECT COUNT(*) FROM follows WHERE follower=?",
                              (person["id"],)).fetchone()[0]
        is_following = bool(viewer and c.execute(
            "SELECT 1 FROM follows WHERE follower=? AND followed=?",
            (viewer["id"], person["id"])
        ).fetchone())

    return page("""
    <div class="card row">
      {% if person.avatar %}<img class="avatar" src="/uploads/{{person.avatar}}" alt="avatar">{% endif %}
      <div>
        <h1>@{{person.username}}</h1>
        <p>{{person.bio or "No bio yet."}}</p>
        <p class="muted">{{followers}} followers · {{following}} following · joined {{person.created[:10]}}</p>
        {% if viewer and viewer.id != person.id %}
          <form method="post" action="/u/{{person.username}}/follow">""" + csrf_field() + """
            <button class="secondary">{% if is_following %}Unfollow{% else %}Follow{% endif %}</button>
          </form>
        {% endif %}
      </div>
    </div>
    {% if viewer and viewer.id == person.id %}
      <div class="card"><h3>Edit profile</h3>
      <form method="post" enctype="multipart/form-data">""" + csrf_field() + """
        <textarea name="bio" maxlength="300" placeholder="Your bio...">{{person.bio}}</textarea>
        <label class="muted">Avatar (PNG, JPG, WEBP, max 3MB)</label>
        <input type="file" name="avatar" accept=".png,.jpg,.jpeg,.webp">
        <button>Save profile</button>
      </form></div>
    {% endif %}
    <h2>Projects</h2>
    {% for p in projects %}<div class="card">
      <h3><a href="/project/{{p.id}}">{{p.name}}</a></h3>
      <p>{{p.description}}</p>
      <span class="tag">{{p.category}}</span>
      {% if viewer and (viewer.id == p.owner or viewer.is_admin) %}
        <div style="margin-top:10px">
          {% if viewer.id == p.owner %}<a class="btn" href="/project/{{p.id}}/edit">Edit</a>{% endif %}
          <form class="inline" method="post" action="/project/{{p.id}}/delete" onsubmit="return confirm('Delete permanently?')">""" + csrf_field() + """
            <input type="hidden" name="next" value="/u/{{person.username}}">
            <button class="danger">Delete</button>
          </form>
        </div>
      {% endif %}
    </div>{% else %}<div class="card">No projects yet.</div>{% endfor %}
    """, person=person, viewer=viewer, projects=projects,
    followers=followers, following=following, is_following=is_following)


@app.route("/u/<username>/follow", methods=["POST"])
@login_required
def toggle_follow(username):
    viewer = current_user()
    with db() as c:
        person = c.execute("SELECT id,username FROM users WHERE username=?",
                           (username.lower(),)).fetchone()
        if not person:
            abort(404)
        if person["id"] == viewer["id"]:
            return redirect(url_for("profile", username=person["username"]))
        exists = c.execute("SELECT 1 FROM follows WHERE follower=? AND followed=?",
                           (viewer["id"], person["id"])).fetchone()
        if exists:
            c.execute("DELETE FROM follows WHERE follower=? AND followed=?",
                      (viewer["id"], person["id"]))
        else:
            c.execute("INSERT OR IGNORE INTO follows(follower,followed) VALUES(?,?)",
                      (viewer["id"], person["id"]))
            add_notification(person["id"], "@" + viewer["username"] + " followed you",
                             url_for("profile", username=viewer["username"]))
    return redirect(url_for("profile", username=person["username"]))


@app.route("/report/project/<int:pid>", methods=["POST"])
@login_required
def report_project(pid):
    user = current_user()
    reason = request.form.get("reason", "").strip()[:300]
    if not reason:
        flash("Reason is required.")
        return redirect(url_for("project", pid=pid))
    with db() as c:
        if not c.execute("SELECT id FROM projects WHERE id=?", (pid,)).fetchone():
            abort(404)
        c.execute("INSERT INTO reports(reporter,project_id,reason,created) VALUES(?,?,?,?)",
                  (user["id"], pid, reason, now()))
    flash("Report submitted.")
    return redirect(url_for("project", pid=pid))


@app.route("/report/comment/<int:cid>", methods=["POST"])
@login_required
def report_comment(cid):
    user = current_user()
    reason = request.form.get("reason", "").strip()[:300] or "Inappropriate comment"
    with db() as c:
        cm = c.execute("SELECT project_id FROM comments WHERE id=?", (cid,)).fetchone()
        if not cm:
            abort(404)
        c.execute("INSERT INTO reports(reporter,comment_id,reason,created) VALUES(?,?,?,?)",
                  (user["id"], cid, reason, now()))
    flash("Comment reported.")
    return redirect(url_for("project", pid=cm["project_id"]))


@app.route("/notifications")
@login_required
def notifications():
    user = current_user()
    with db() as c:
        items = c.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50",
            (user["id"],)
        ).fetchall()
        c.execute("UPDATE notifications SET seen=1 WHERE user_id=?", (user["id"],))
    return page("""
    <h1>Notifications</h1>
    {% for n in items %}<div class="card">
      <a href="{{n.link}}">{{n.message}}</a>
      <div class="muted"><small>{{n.created}}</small></div>
    </div>{% else %}<div class="card">No notifications yet.</div>{% endfor %}
    """, items=items)


@app.route("/admin/reports")
@admin_required
def admin_reports():
    with db() as c:
        rows = c.execute("""
        SELECT r.*, u.username AS reporter_name
        FROM reports r JOIN users u ON u.id=r.reporter
        ORDER BY r.id DESC LIMIT 100
        """).fetchall()
    return page("""
    <h1>Reports</h1>
    {% for r in rows %}<div class="card">
      <p><b>Status:</b> {{r.status}} · <b>By:</b> @{{r.reporter_name}} · <small>{{r.created}}</small></p>
      <p>{{r.reason}}</p>
      {% if r.project_id %}<p><a href="/project/{{r.project_id}}">Open project #{{r.project_id}}</a></p>{% endif %}
      <form class="inline" method="post" action="/admin/reports/{{r.id}}/resolve">""" + csrf_field() + """
        <button class="secondary">Mark resolved</button>
      </form>
    </div>{% else %}<div class="card">No reports.</div>{% endfor %}
    """, rows=rows)


@app.route("/admin/reports/<int:rid>/resolve", methods=["POST"])
@admin_required
def resolve_report(rid):
    with db() as c:
        c.execute("UPDATE reports SET status='resolved' WHERE id=?", (rid,))
    flash("Report resolved.")
    return redirect(url_for("admin_reports"))

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=os.environ.get("YOIRAX_DEBUG", "0") == "1",
    )
