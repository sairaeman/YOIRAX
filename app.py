
from flask import *
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3, json, uuid, secrets

app = Flask(__name__)
KEY = Path(__file__).parent / "yoirax_secret.key"
if KEY.exists():
    app.secret_key = KEY.read_bytes()
else:
    app.secret_key = secrets.token_bytes(32)
    KEY.write_bytes(app.secret_key)

DB = "accounts.db"
DATA = Path("yoirax_data.json")


def conn():
    return sqlite3.connect(DB)


with conn() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE,email TEXT UNIQUE,
    password TEXT,bio TEXT DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS follows(
    follower_id INTEGER,followed_id INTEGER,
    UNIQUE(follower_id,followed_id))""")
    if "bio" not in [x[1] for x in c.execute("PRAGMA table_info(users)")]:
        c.execute("ALTER TABLE users ADD COLUMN bio TEXT DEFAULT ''")


def load():
    if not DATA.exists():
        DATA.write_text('{"repos":[]}')
    return json.loads(DATA.read_text())


def save(d):
    DATA.write_text(json.dumps(d, indent=2))


def me():
    if not session.get("uid"):
        return None
    with conn() as c:
        return c.execute("SELECT * FROM users WHERE id=?",
                         (session["uid"],)).fetchone()


STYLE = """
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}
body{margin:0;background:#080d18;color:#edf4ff;font-family:Arial}
header{padding:18px;background:#111d30;display:flex;justify-content:space-between}
.logo{font-size:25px;font-weight:bold}
span,small{color:#36e6cf}
nav a,a{color:#36e6cf;text-decoration:none;margin:5px}
main{max-width:800px;margin:auto;padding:20px}
.card{background:linear-gradient(140deg,#172941,#101827);
border:1px solid #30445c;border-radius:16px;padding:22px;margin:16px 0}
h1{font-size:36px}
p{color:#aab9cc;line-height:1.5}
input,textarea{width:100%;padding:13px;margin:9px 0;
background:#091321;border:1px solid #35465e;color:white;border-radius:9px}
button,.btn{background:linear-gradient(100deg,#36e6cf,#9a8cff);
color:#07141c;border:0;border-radius:9px;padding:12px 17px;
font-weight:bold;display:inline-block;margin:5px;cursor:pointer}
.alt{background:#20344b;color:#36e6cf}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px}
.stat{text-align:center;background:#0a1728;padding:15px;border-radius:10px}
.comment{border-bottom:1px solid #30445c;padding:12px 0}
</style>
"""


HTML = """
<!DOCTYPE html><html><head><title>YOIRAX</title>
""" + STYLE + """
</head><body>
<header><div class="logo">YOIRA<span>X</span></div>
<nav><a href="/">Home</a>
{% if user %}<a href="/profile">Profile</a><a href="/logout">Logout</a>
{% else %}<a href="/login">Login</a><a href="/signup">Signup</a>{% endif %}
</nav></header><main>

{% if page=="auth" %}
<div class="card"><h1>{{heading}}</h1>
<p>{{error}}</p>
<form method="post">
{% if signup %}<input name="username" placeholder="Username" required>{% endif %}
<input name="email" type="email" placeholder="Signup Email" required>
<input name="password" type="password" placeholder="Password (8+ characters)" required minlength="8">
<button>{{heading}}</button></form>
{% if not signup and heading=="Login" %}
<a href="/reset">Forgot Password?</a>
{% endif %}
</div>

{% elif page=="profile" %}
<div class="card" style="text-align:center">
<div style="font-size:55px">👩‍💻</div>
<small>YOIRAX DEVELOPER</small>
<h1>{{profile[1]}}</h1>
<p>{{profile[4] or "Building ideas through code."}}</p>
<div class="grid">
<div class="stat"><h2>{{followers}}</h2><small>Followers</small></div>
<div class="stat"><h2>{{following}}</h2><small>Following</small></div>
<div class="stat"><h2>{{projects|length}}</h2><small>Projects</small></div>
</div>
{% if own %}
<form method="post">
<textarea name="bio" placeholder="Your bio">{{profile[4]}}</textarea>
<button>Update Bio</button></form>
{% elif user %}
<form action="/follow/{{profile[0]}}" method="post">
<button class="alt">{{"Unfollow" if following_you else "+ Follow"}}</button>
</form>{% endif %}
</div>
{% for r in projects %}
<div class="card"><h3>{{r.name}}</h3><a href="/repo/{{r.id}}">Open →</a></div>
{% endfor %}

{% elif page=="repo" %}
<div class="card"><small>REPOSITORY</small>
<h1>{{repo.name}}</h1><p>{{repo.description}}</p>
<p>⭐ {{repo.stars}} Stars</p>
<form action="/star/{{repo.id}}" method="post"><button>⭐ Star</button></form>
</div>
<div class="card"><h2>💬 Comments</h2>
{% if user %}
<form action="/comment/{{repo.id}}" method="post">
<textarea name="text" placeholder="Write a comment..." required></textarea>
<button>Post Comment</button></form>
{% else %}<a href="/login">Login to comment</a>{% endif %}
{% for x in repo.comments|reverse %}
<div class="comment"><b>{{x.username}}</b><p>{{x.text}}</p>
{% for e in ["❤️","🔥","🚀","👍"] %}
<form style="display:inline" action="/react/{{repo.id}}/{{x.id}}" method="post">
<button class="alt" name="emoji" value="{{e}}">{{e}} {{x.reactions.get(e,[])|length}}</button>
</form>{% endfor %}
{% if user and x.owner==user[0] %}
<form action="/delete/{{repo.id}}/{{x.id}}" method="post">
<button class="alt">Delete my comment</button></form>{% endif %}
</div>{% endfor %}
</div>

{% else %}
<div class="card"><small>WELCOME TO YOIRAX</small>
<h1>Dream Big.<br><span>Code Bigger.</span></h1>
<p>Build projects, share ideas and connect through code.</p>
{% if user %}<p>Welcome {{user[1]}}!</p>
{% else %}<a class="btn" href="/signup">Join YOIRAX</a>{% endif %}
</div>
<form method="get"><input name="q" placeholder="Search projects"><button>Search</button></form>
{% for r in repos %}
<div class="card"><h3>{{r.name}}</h3><p>{{r.description}}</p>
<small>⭐ {{r.stars}}</small><br><a class="btn" href="/repo/{{r.id}}">Open Project</a>
</div>{% endfor %}
{% if user %}
<div class="card"><h2>Create Project</h2>
<form action="/create" method="post">
<input name="name" placeholder="Project name" required>
<input name="description" placeholder="Description">
<button>Create +</button></form></div>
{% endif %}
{% endif %}
</main></body></html>
"""


def show(**kw):
    return render_template_string(HTML, user=me(), **kw)


@app.route("/")
def home():
    d = load()
    q = request.args.get("q", "").lower()
    repos = [r for r in d["repos"] if q in r["name"].lower()]
    return show(page="home", repos=repos)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = ""
    if request.method == "POST":
        name = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if len(password) < 8:
            error = "Password needs 8 characters."
        else:
            try:
                with conn() as c:
                    c.execute("INSERT INTO users(username,email,password) VALUES(?,?,?)",
                    (name, email, generate_password_hash(password)))
                    session["uid"] = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                return redirect("/profile")
            except sqlite3.IntegrityError:
                error = "Username or email already exists."
    return show(page="auth", heading="Signup", signup=True, error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = "Password reset successful!" if request.args.get("reset") else ""
    if request.method == "POST":
        with conn() as c:
            u = c.execute("SELECT * FROM users WHERE email=?",
                          (request.form["email"].strip().lower(),)).fetchone()
        if u and check_password_hash(u[3], request.form["password"]):
            session.clear()
            session["uid"] = u[0]
            return redirect("/")
        error = "Incorrect email or password."
    return show(page="auth", heading="Login", signup=False, error=error)


# LOCAL PASSWORD RESET
@app.route("/reset", methods=["GET", "POST"])
def reset():
    error = "Enter your signup email and new password."
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if len(password) < 8:
            error = "Password must be at least 8 characters."
        else:
            with conn() as c:
                u = c.execute("SELECT id FROM users WHERE lower(email)=?",
                              (email,)).fetchone()
                if u:
                    c.execute("UPDATE users SET password=? WHERE id=?",
                    (generate_password_hash(password), u[0]))
                    return redirect("/login?reset=success")
                error = "Account not found."
    return show(page="auth", heading="Reset Password",
                signup=False, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/profile", methods=["GET", "POST"])
def profile():
    u = me()
    if not u:
        return redirect("/login")
    if request.method == "POST":
        with conn() as c:
            c.execute("UPDATE users SET bio=? WHERE id=?",
                      (request.form["bio"][:250], u[0]))
        return redirect("/profile")
    return profile_page(u, True)


@app.route("/user/<int:uid>")
def public_profile(uid):
    with conn() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        return "User not found", 404
    return profile_page(u, False)


def profile_page(u, own):
    user = me()
    with conn() as c:
        followers = c.execute("SELECT COUNT(*) FROM follows WHERE followed_id=?",
                              (u[0],)).fetchone()[0]
        following = c.execute("SELECT COUNT(*) FROM follows WHERE follower_id=?",
                              (u[0],)).fetchone()[0]
        following_you = bool(user and c.execute(
            "SELECT 1 FROM follows WHERE follower_id=? AND followed_id=?",
            (user[0], u[0])).fetchone())
    projects = [r for r in load()["repos"] if r.get("owner") == u[0]]
    return show(page="profile", profile=u, own=own,
                followers=followers, following=following,
                following_you=following_you, projects=projects)


@app.route("/follow/<int:uid>", methods=["POST"])
def follow(uid):
    u = me()
    if not u:
        return redirect("/login")
    if u[0] != uid:
        with conn() as c:
            exists = c.execute("SELECT 1 FROM follows WHERE follower_id=? AND followed_id=?",
                               (u[0], uid)).fetchone()
            if exists:
                c.execute("DELETE FROM follows WHERE follower_id=? AND followed_id=?",
                          (u[0], uid))
            else:
                c.execute("INSERT OR IGNORE INTO follows VALUES(?,?)", (u[0], uid))
    return redirect("/user/" + str(uid))


@app.route("/create", methods=["POST"])
def create():
    if not me():
        return redirect("/login")
    d = load()
    d["repos"].append(dict(id=uuid.uuid4().hex[:8],
        name=request.form["name"][:60],
        description=request.form.get("description", "")[:200],
        owner=me()[0], stars=0, comments=[]))
    save(d)
    return redirect("/")


@app.route("/repo/<rid>")
def repo(rid):
    d = load()
    r = next((x for x in d["repos"] if x["id"] == rid), None)
    if not r:
        return "Project not found", 404
    r.setdefault("comments", [])
    r.setdefault("stars", 0)
    for x in r["comments"]:
        x.setdefault("reactions", {})
    return show(page="repo", repo=r)


@app.route("/star/<rid>", methods=["POST"])
def star(rid):
    if not me():
        return redirect("/login")
    d = load()
    for r in d["repos"]:
        if r["id"] == rid:
            r["stars"] = r.get("stars", 0) + 1
    save(d)
    return redirect("/repo/" + rid)


@app.route("/comment/<rid>", methods=["POST"])
def comment(rid):
    u = me()
    if not u:
        return redirect("/login")
    d = load()
    for r in d["repos"]:
        if r["id"] == rid:
            r.setdefault("comments", []).append(dict(
                id=uuid.uuid4().hex[:8], owner=u[0],
                username=u[1], text=request.form["text"][:500],
                reactions={}))
    save(d)
    return redirect("/repo/" + rid)


@app.route("/react/<rid>/<cid>", methods=["POST"])
def react(rid, cid):
    if not me():
        return redirect("/login")
    d = load()
    emoji = request.form["emoji"]
    if emoji not in ["❤️", "🔥", "🚀", "👍"]:
        return "Invalid reaction", 400
    for r in d["repos"]:
        if r["id"] == rid:
            for x in r.get("comments", []):
                if x["id"] == cid:
                    users = x.setdefault("reactions", {}).setdefault(emoji, [])
                    uid = me()[0]
                    if uid in users:
                        users.remove(uid)
                    else:
                        users.append(uid)
    save(d)
    return redirect("/repo/" + rid)


@app.route("/delete/<rid>/<cid>", methods=["POST"])
def delete(rid, cid):
    if not me():
        return redirect("/login")
    d = load()
    for r in d["repos"]:
        if r["id"] == rid:
            r["comments"] = [x for x in r.get("comments", [])
                if not (x["id"] == cid and x.get("owner") == me()[0])]
    save(d)
    return redirect("/repo/" + rid)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
    