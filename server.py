import os, re, json, sqlite3, secrets, datetime
import requests
from flask import Flask, request, jsonify, g, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
DB = os.environ.get("DB_PATH", os.path.join(BASE, "easydm.db"))
MODEL = os.environ.get("MODEL", CFG["model"])
app = Flask(__name__, static_folder=None)

SYSTEM = """Tu es EasyDm. Tu aides quelqu'un à répondre à un message (DM, SMS, mail).
Tu réponds UNIQUEMENT avec un objet JSON, sans texte autour ni balises.
Règles de fidélité :
- Chaque réponse doit s'appuyer sur ce qui a VRAIMENT été dit dans la conversation : reprends ses mots, ses détails, son ton, ses emojis, sa façon d'écrire.
- N'invente aucun fait, aucun lieu, aucune histoire commune qui n'apparaît pas dans la conversation.
- Si la conversation est courte ou pauvre, reste simple plutôt que d'inventer.
- Le champ "ancrage" cite mot pour mot (12 mots max) le passage auquel la réponse répond.
- Même langue que la conversation. Vouvoiement si la conversation vouvoie. Réponses courtes, naturelles, prêtes à envoyer.
- Jamais de manipulation, de culpabilisation ni de mensonge : intrigue et charme oui, pression non.
Format : {"intention":"2-3 mots","score":0-100 (intérêt/ouverture de l'autre),"decodage":"1-2 phrases : ce que le message veut vraiment dire","reponses":[{"style":"...","texte":"...","ancrage":"..."}]}
Écris 4 réponses, réparties entre les styles demandés."""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close(_):
    d = g.pop("db", None)
    if d:
        d.close()


def init():
    c = sqlite3.connect(DB)
    c.executescript(open(os.path.join(BASE, "schema.sql"), encoding="utf-8").read())
    c.commit()
    c.close()


init()


def today():
    return datetime.date.today().isoformat()


def used(uid):
    r = db().execute("SELECT n FROM usage WHERE user_id=? AND day=?", (uid, today())).fetchone()
    return r["n"] if r else 0


def current_user():
    t = request.headers.get("Authorization", "").replace("Bearer ", "")
    return db().execute(
        "SELECT u.id, u.email FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (t,)
    ).fetchone()


def new_session(uid):
    t = secrets.token_urlsafe(32)
    db().execute("INSERT INTO sessions(token, user_id) VALUES(?,?)", (t, uid))
    db().commit()
    return t


def err(msg, code):
    return jsonify(error=msg), code


def creds():
    d = request.get_json(silent=True) or {}
    return str(d.get("email", "")).strip().lower(), str(d.get("password", ""))


@app.get("/api/config")
def config():
    return jsonify(limit=CFG["daily_limit"], contexts=CFG["contexts"], styles=list(CFG["styles"]))


@app.post("/api/register")
def register():
    email, pw = creds()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return err("Email invalide.", 400)
    if len(pw) < 8:
        return err("Mot de passe : 8 caractères minimum.", 400)
    try:
        cur = db().execute("INSERT INTO users(email, pw) VALUES(?,?)", (email, generate_password_hash(pw)))
        db().commit()
    except sqlite3.IntegrityError:
        return err("Un compte existe déjà avec cet email.", 409)
    return jsonify(token=new_session(cur.lastrowid), email=email)


@app.post("/api/login")
def login():
    email, pw = creds()
    u = db().execute("SELECT id, pw FROM users WHERE email=?", (email,)).fetchone()
    if not u or not check_password_hash(u["pw"], pw):
        return err("Email ou mot de passe incorrect.", 401)
    return jsonify(token=new_session(u["id"]), email=email)


@app.get("/api/me")
def me():
    u = current_user()
    if not u:
        return err("Connecte-toi.", 401)
    return jsonify(email=u["email"], left=max(0, CFG["daily_limit"] - used(u["id"])), limit=CFG["daily_limit"])


@app.post("/api/generate")
def generate():
    u = current_user()
    if not u:
        return err("Connecte-toi.", 401)
    if used(u["id"]) >= CFG["daily_limit"]:
        return err("Tu as utilisé tes %d essais du jour. Reviens demain." % CFG["daily_limit"], 429)
    d = request.get_json(silent=True) or {}
    conv = str(d.get("conversation", ""))[:5000].strip()
    img = d.get("image")
    ctx = d.get("context") if d.get("context") in CFG["contexts"] else CFG["contexts"][0]
    styles = [s for s in d.get("styles", []) if s in CFG["styles"]][:3]
    if not styles:
        return err("Choisis au moins 1 style.", 400)
    if not conv and not img:
        return err("Colle un message ou ajoute une capture.", 400)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return err("Serveur non configuré (clé API manquante).", 500)
    content = []
    if img:
        m = re.match(r"data:(image/(?:jpeg|png|webp));base64,(.+)$", str(img), re.S)
        if not m or len(m.group(2)) > CFG["max_image_mb"] * 1.4e6:
            return err("Image invalide ou trop lourde.", 400)
        content.append({"type": "image", "source": {"type": "base64", "media_type": m.group(1), "data": m.group(2)}})
    brief = "Je réponds à : %s.\nStyles demandés :\n%s\n\nConversation :\n%s" % (
        ctx, "\n".join("- %s : %s" % (s, CFG["styles"][s]) for s in styles), conv or "(voir la capture d'écran)")
    content.append({"type": "text", "text": brief})
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": MODEL, "max_tokens": 1200, "system": SYSTEM, "messages": [{"role": "user", "content": content}]},
            timeout=60,
        )
        r.raise_for_status()
        txt = "".join(b.get("text", "") for b in r.json()["content"])
        txt = re.sub(r"^```(?:json)?|```$", "", txt.strip()).strip()
        out = json.loads(txt)
    except Exception:
        return err("La génération a échoué. Réessaie.", 502)
    db().execute(
        "INSERT INTO usage(user_id, day, n) VALUES(?,?,1) ON CONFLICT(user_id, day) DO UPDATE SET n=n+1",
        (u["id"], today()),
    )
    db().commit()
    out["left"] = max(0, CFG["daily_limit"] - used(u["id"]))
    return jsonify(out)


@app.get("/")
def home():
    return send_from_directory(BASE, "index.html")


@app.get("/<path:f>")
def files(f):
    if f in ("style.css", "app.js"):
        return send_from_directory(BASE, f)
    return err("Introuvable.", 404)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
