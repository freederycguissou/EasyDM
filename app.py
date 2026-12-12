import os, json, re, sqlite3, secrets, datetime
from flask import Flask, request, jsonify, g
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import anthropic

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "styles.json"), encoding="utf-8"))
DB = os.environ.get("DB_PATH", os.path.join(BASE, "easydm.db"))
MODEL = os.environ.get("MODEL", "claude-sonnet-5-5")
app = Flask(__name__)
CORS(app, origins=os.environ.get("ALLOWED_ORIGIN", "*"))
client = anthropic.Anthropic()  # lit ANTHROPIC_API_KEY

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

with sqlite3.connect(DB) as c:
    c.executescript(open(os.path.join(BASE, "schema.sql"), encoding="utf-8").read())

def today():
    return datetime.datetime.utcnow().strftime("%Y-%m-%d")

def used(uid):
    r = db().execute("SELECT count FROM usage WHERE user_id=? AND day=?", (uid, today())).fetchone()
    return r["count"] if r else 0

def new_token(uid):
    t = secrets.token_urlsafe(32)
    db().execute("INSERT INTO tokens(token,user_id) VALUES(?,?)", (t, uid))
    db().commit()
    return t

def current_user():
    t = request.headers.get("Authorization", "").replace("Bearer ", "")
    return db().execute("SELECT u.* FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token=?", (t,)).fetchone()

@app.get("/api/config")
def config():
    return jsonify({k: CFG[k] for k in ("credit", "max_per_day", "max_replies", "max_styles", "contexts", "styles")})

def creds():
    d = request.get_json(silent=True) or {}
    return str(d.get("email", "")).strip().lower(), str(d.get("password", ""))

@app.post("/api/register")
def register():
    email, pw = creds()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(pw) < 8:
        return jsonify(error="Email invalide ou mot de passe trop court (8 caractères min)."), 400
    try:
        cur = db().execute("INSERT INTO users(email,password_hash) VALUES(?,?)", (email, generate_password_hash(pw)))
        db().commit()
    except sqlite3.IntegrityError:
        return jsonify(error="Cet email a déjà un compte."), 409
    return jsonify(token=new_token(cur.lastrowid), email=email, left=CFG["max_per_day"])

@app.post("/api/login")
def login():
    email, pw = creds()
    u = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not u or not check_password_hash(u["password_hash"], pw):
        return jsonify(error="Email ou mot de passe incorrect."), 401
    return jsonify(token=new_token(u["id"]), email=email, left=CFG["max_per_day"] - used(u["id"]))

@app.get("/api/me")
def me():
    u = current_user()
    if not u:
        return jsonify(error="Connexion requise."), 401
    return jsonify(email=u["email"], left=CFG["max_per_day"] - used(u["id"]))

@app.post("/api/generate")
def generate():
    u = current_user()
    if not u:
        return jsonify(error="Connexion requise."), 401
    if used(u["id"]) >= CFG["max_per_day"]:
        return jsonify(error="Tes 10 essais du jour sont utilisés. Reviens demain !"), 429
    d = request.get_json(silent=True) or {}
    text = str(d.get("text", ""))[:4000].strip()
    styles = [s for s in d.get("styles", []) if s in CFG["styles"]][:CFG["max_styles"]]
    imgs = [i for i in d.get("images", []) if isinstance(i, str) and i.startswith("data:image/")][:3]
    first = d.get("mode") == "first"
    nb = max(2, min(CFG["max_replies"], int(d.get("nb", 4))))
    ctx = d.get("context") if d.get("context") in CFG["contexts"] else "Crush"
    if not styles or not (text or (imgs and not first)):
        return jsonify(error="Ajoute un message (ou une capture) et choisis 1 à 3 styles."), 400
    p = "Tu es EasyDm, assistant qui aide à répondre à des messages (DM, SMS). Réponds en JSON uniquement.\n"
    p += f"La personne s’adresse à : {ctx}.\nStyles choisis :\n" + "\n".join(f"- {s} : {CFG['styles'][s]}" for s in styles) + "\n\n"
    if first:
        p += "MODE PREMIER MESSAGE : pas encore de conversation. La personne vient de récupérer un contact et veut écrire le tout premier message. Ce qu’elle sait :\n" + text + "\nS’appuie UNIQUEMENT sur ces infos. decodage = conseil court pour bien lancer (quand écrire, quel ton), intention = « Premier message », score = 50, appui = l’info utilisée.\n\n"
    else:
        p += ("Des captures de la conversation sont jointes : lis-les attentivement.\n" if imgs else "") + ("Conversation collée :\n" + text + "\n\n" if text else "")
    p += CFG["rules"] + f"\nÉcris exactement {nb} réponses réparties entre les styles choisis.\n"
    p += 'Format : {"intention":"2-3 mots","score":0-100,"decodage":"1-2 phrases sur ce que le message veut vraiment dire","reponses":[{"style":"...","texte":"...","appui":"courte citation exacte du message auquel ça répond"}]}'
    content = []
    if not first:
        for i in imgs:
            m = re.match(r"data:(image/(?:jpeg|png|webp|gif));base64,(.+)", i, re.S)
            if m:
                content.append({"type": "image", "source": {"type": "base64", "media_type": m.group(1), "data": m.group(2)}})
    content.append({"type": "text", "text": p})
    try:
        r = client.messages.create(model=MODEL, max_tokens=1500, messages=[{"role": "user", "content": content}])
        raw = "".join(b.text for b in r.content if b.type == "text")
        out = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
    except Exception:
        return jsonify(error="Génération impossible pour le moment. Réessaie."), 502
    db().execute("INSERT INTO usage(user_id,day,count) VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET count=count+1", (u["id"], today()))
    db().commit()
    out["left"] = CFG["max_per_day"] - used(u["id"])
    return jsonify(out)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
