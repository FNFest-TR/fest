"""
FNFest Yonetim Paneli (tam yetki) - Oracle sunucusunda calisir.

Arayuz: arayuz.html (tek sayfa). Bu dosya JSON API + giris/kurulum.
Ayarlar: /opt/fest-panel/config.json (izin 600)
"""
import base64
import io
import json
import zipfile
import os
import secrets
import shutil
import subprocess
import threading
import time
from datetime import timedelta
from functools import wraps

import requests
from flask import Flask, Response, jsonify, request, send_file, session
from nacl import encoding, public
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

BURASI = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get("PANEL_CONFIG", "/opt/fest-panel/config.json")
REPO = os.environ.get("PANEL_REPO", "FNFest-TR/fest")
RAW = f"https://raw.githubusercontent.com/{REPO}/{os.environ.get('PANEL_DAL', 'main')}/panel"
GH = "https://api.github.com"
ACC = "https://account-public-service-prod.ol.epicgames.com/account/api"
SWITCH = base64.b64encode(b"98f7e42c2e3a4f86a74eb43fbb41ed39:0a2449a2-001a-451e-afec-3e812901c4d7").decode()
ANDROID = base64.b64encode(b"3f69e56c7649492c8cc29f1af08a8a12:b51ee9cb12234f50a69efa67ef53812e").decode()
HESAPLAR = {
    "EPIC_DEVICE_AUTH": "1. hesap: Gitar, Pro Gitar, Pro Vokal, sezon ve setlist",
    "EPIC_DEVICE_AUTH_1": "2. hesap: Bass, Pro Bass",
    "EPIC_DEVICE_AUTH_2": "3. hesap: Bateri, Pro Bateri",
    "EPIC_DEVICE_AUTH_3": "4. hesap: Vokal, Pro Zil",
}

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


# ================= ayarlar =================
def load_cfg():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cfg():
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


cfg = load_cfg()
if "flask_secret" not in cfg:
    cfg["flask_secret"] = secrets.token_hex(32)
    save_cfg()
app.secret_key = cfg["flask_secret"]
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.environ.get("PANEL_HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
)


def kurulu():
    return bool(cfg.get("password_hash") and cfg.get("github_token"))


class Hata(Exception):
    def __init__(self, mesaj, kod=400):
        super().__init__(mesaj)
        self.kod = kod


@app.errorhandler(Hata)
def _hata(e):
    return jsonify(hata=str(e)), e.kod


def api(f):
    """Giris + CSRF kontrolu (sadece kendi arayuzumuzden gelen JSON istekleri)."""
    @wraps(f)
    def w(*a, **k):
        if not session.get("ok"):
            return jsonify(hata="Giris gerekli"), 401
        if request.method != "GET" and request.headers.get("X-Panel") != "1":
            return jsonify(hata="Gecersiz istek"), 403
        return f(*a, **k)
    return w


def govde():
    return request.get_json(silent=True) or {}


# ================= giris / kurulum =================
denemeler = {}  # ip -> [sayi, kilit_bitis]


@app.get("/")
def index():
    return send_file(os.path.join(BURASI, "arayuz.html"))


@app.get("/manifest.webmanifest")
def manifest():
    return jsonify(name="FNFest Panel", short_name="FNFest", start_url="/", scope="/", display="standalone",
                   background_color="#061521", theme_color="#061521",
                   icons=[{"src": "/ikon-192.png", "sizes": "192x192", "type": "image/png"},
                          {"src": "/ikon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}])


@app.get("/ikon-<int:n>.png")
def ikon(n):
    if n not in (192, 512):
        return "", 404
    return send_file(os.path.join(BURASI, f"ikon-{n}.png"), max_age=86400)


@app.get("/sw.js")
def sw():
    # Sadece "uygulama olarak yukle" icin gerekli; veri onbelleklenmez
    return Response("self.addEventListener('fetch', () => {});", mimetype="application/javascript")


@app.get("/api/durum")
def durum():
    return jsonify(kurulu=kurulu(), giris=bool(session.get("ok")), repo=REPO)


@app.post("/api/kurulum")
def kurulum():
    if kurulu():
        raise Hata("Panel zaten kurulu", 403)
    b = govde()
    sifre, token = b.get("sifre", ""), (b.get("token") or "").strip()
    if len(sifre) < 8:
        raise Hata("Sifre en az 8 karakter olsun.")
    cfg["github_token"] = token
    if gh("GET", f"/repos/{REPO}/actions/secrets/public-key").status_code != 200:
        cfg.pop("github_token", None)
        raise Hata("GitHub token calismadi. Actions, Secrets, Contents, Workflows yetkilerini kontrol et.")
    cfg["password_hash"] = generate_password_hash(sifre)
    save_cfg()
    session.permanent = True
    session["ok"] = True
    return jsonify(ok=True)


@app.post("/api/giris")
def giris():
    ip = request.remote_addr or "?"
    sayi, kilit = denemeler.get(ip, [0, 0])
    if time.time() < kilit:
        raise Hata(f"Cok fazla hatali deneme. {int(kilit - time.time()) // 60 + 1} dk sonra tekrar dene.", 429)
    if check_password_hash(cfg.get("password_hash", "x:x$x"), govde().get("sifre", "")):
        denemeler.pop(ip, None)
        session.permanent = True
        session["ok"] = True
        return jsonify(ok=True)
    sayi += 1
    denemeler[ip] = [sayi, time.time() + 900 if sayi >= 5 else 0]
    time.sleep(1)
    raise Hata("Sifre yanlis.", 401)


@app.post("/api/cikis")
def cikis():
    session.clear()
    return jsonify(ok=True)


@app.put("/api/ayarlar/sifre")
@api
def sifre_degistir():
    b = govde()
    if not check_password_hash(cfg["password_hash"], b.get("eski", "")):
        raise Hata("Mevcut sifre yanlis.", 401)
    if len(b.get("yeni", "")) < 8:
        raise Hata("Yeni sifre en az 8 karakter olsun.")
    cfg["password_hash"] = generate_password_hash(b["yeni"])
    cfg["flask_secret"] = secrets.token_hex(32)  # diger tum oturumlari dusur
    save_cfg()
    app.secret_key = cfg["flask_secret"]
    return jsonify(ok=True)


@app.put("/api/ayarlar/token")
@api
def token_degistir():
    eski = cfg.get("github_token")
    cfg["github_token"] = (govde().get("token") or "").strip()
    if gh("GET", f"/repos/{REPO}").status_code != 200:
        cfg["github_token"] = eski
        raise Hata("Token calismadi.")
    save_cfg()
    return jsonify(ok=True)


# ================= GitHub =================
def gh(method, path, **kw):
    url = path if path.startswith("http") else f"{GH}{path}"
    return requests.request(method, url, timeout=60, headers={
        "Authorization": f"Bearer {cfg.get('github_token', '')}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }, **kw)


def ghj(method, path, **kw):
    r = gh(method, path, **kw)
    if not r.ok:
        try:
            m = r.json().get("message", r.text[:200])
        except ValueError:
            m = r.text[:200]
        raise Hata(f"GitHub {r.status_code}: {m}", 502 if r.status_code >= 500 else 400)
    return r.json() if r.content else {}


def secret_kaydet(name, value):
    k = ghj("GET", f"/repos/{REPO}/actions/secrets/public-key")
    box = public.SealedBox(public.PublicKey(k["key"].encode(), encoding.Base64Encoder()))
    enc = base64.b64encode(box.encrypt(value.encode())).decode()
    ghj("PUT", f"/repos/{REPO}/actions/secrets/{name}", json={"encrypted_value": enc, "key_id": k["key_id"]})


@app.get("/api/ozet")
@api
def ozet():
    repo = ghj("GET", f"/repos/{REPO}")
    runs = ghj("GET", f"/repos/{REPO}/actions/runs", params={"per_page": 6}).get("workflow_runs", [])
    return jsonify(
        boyut_mb=round(repo.get("size", 0) / 1024),
        dal=repo.get("default_branch"),
        url=repo.get("html_url"),
        sezon=sezon_oku()[0],
        calismalar=[run_ozet(r) for r in runs],
    )


def run_ozet(r):
    return {k: r.get(k) for k in ("id", "name", "status", "conclusion", "created_at", "event", "html_url",
                                  "run_number", "head_branch", "display_title", "workflow_id")}


# --- is akislari ---
@app.get("/api/workflows")
@api
def workflows():
    w = ghj("GET", f"/repos/{REPO}/actions/workflows", params={"per_page": 100}).get("workflows", [])
    return jsonify([{k: x.get(k) for k in ("id", "name", "path", "state")} for x in w])


@app.post("/api/workflows/<int:wid>/<islem>")
@api
def workflow_islem(wid, islem):
    if islem == "calistir":
        ghj("POST", f"/repos/{REPO}/actions/workflows/{wid}/dispatches",
            json={"ref": govde().get("ref") or "main"})
    elif islem in ("enable", "disable"):
        ghj("PUT", f"/repos/{REPO}/actions/workflows/{wid}/{islem}")
    else:
        raise Hata("Bilinmeyen islem")
    return jsonify(ok=True)


@app.get("/api/runs")
@api
def runs():
    wid = request.args.get("workflow")
    yol = f"/repos/{REPO}/actions/workflows/{wid}/runs" if wid else f"/repos/{REPO}/actions/runs"
    r = ghj("GET", yol, params={"per_page": 30})
    return jsonify([run_ozet(x) for x in r.get("workflow_runs", [])])


@app.post("/api/runs/<int:rid>/<islem>")
@api
def run_islem(rid, islem):
    yol = {"iptal": "cancel", "tekrar": "rerun", "hatalilari": "rerun-failed-jobs"}.get(islem)
    if not yol:
        raise Hata("Bilinmeyen islem")
    ghj("POST", f"/repos/{REPO}/actions/runs/{rid}/{yol}")
    return jsonify(ok=True)


@app.delete("/api/runs/<int:rid>")
@api
def run_sil(rid):
    ghj("DELETE", f"/repos/{REPO}/actions/runs/{rid}")
    return jsonify(ok=True)


@app.get("/api/runs/<int:rid>/jobs")
@api
def run_jobs(rid):
    j = ghj("GET", f"/repos/{REPO}/actions/runs/{rid}/jobs", params={"per_page": 50}).get("jobs", [])
    return jsonify([{
        "id": x["id"], "name": x["name"], "status": x["status"], "conclusion": x["conclusion"],
        "steps": [{"name": s["name"], "conclusion": s.get("conclusion"), "status": s["status"]}
                  for s in x.get("steps", [])],
    } for x in j])


@app.get("/api/jobs/<int:jid>/log")
@api
def job_log(jid):
    r = gh("GET", f"/repos/{REPO}/actions/jobs/{jid}/logs", allow_redirects=True)
    if not r.ok:
        raise Hata("Bu işin logu iş bitince görünür." if r.status_code == 404 else f"Log alınamadı ({r.status_code}).")
    metin = r.text
    return jsonify(log=metin[-300_000:], kirpildi=len(metin) > 300_000)


# --- dosyalar / kod ---
METIN_UZANTILARI = (".py", ".yml", ".yaml", ".json", ".md", ".txt", ".sh", ".bat", ".html", ".css", ".js",
                    ".ini", ".toml", ".cfg", ".gitignore", ".backup", ".csv", ".xml", ".ts")


@app.get("/api/dosyalar")
@api
def dosyalar():
    yol = request.args.get("yol", "").strip("/")
    ref = request.args.get("ref") or None
    r = ghj("GET", f"/repos/{REPO}/contents/{yol}", params={"ref": ref} if ref else None)
    if isinstance(r, list):
        r.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
        return jsonify(tur="klasor", yol=yol, ogeler=[{"ad": x["name"], "yol": x["path"], "tur": x["type"],
                                                         "boyut": x.get("size", 0)} for x in r][:2000])
    icerik, ikili = None, False
    if r.get("encoding") == "base64" and r.get("content"):
        ham = base64.b64decode(r["content"])
    elif r.get("size", 0) > 0:
        blob = ghj("GET", f"/repos/{REPO}/git/blobs/{r['sha']}")
        ham = base64.b64decode(blob.get("content", ""))
    else:
        ham = b""
    try:
        icerik = ham.decode("utf-8")
    except UnicodeDecodeError:
        ikili = True
    return jsonify(tur="dosya", yol=r["path"], sha=r["sha"], boyut=r.get("size", 0),
                   icerik=icerik, ikili=ikili, html_url=r.get("html_url"))


@app.put("/api/dosyalar")
@api
def dosya_kaydet():
    b = govde()
    yol = (b.get("yol") or "").strip("/")
    if not yol:
        raise Hata("Dosya yolu bos")
    body = {"message": b.get("mesaj") or f"Panel: {yol}",
            "content": base64.b64encode((b.get("icerik") or "").encode("utf-8")).decode()}
    if b.get("sha"):
        body["sha"] = b["sha"]
    r = ghj("PUT", f"/repos/{REPO}/contents/{yol}", json=body)
    return jsonify(ok=True, sha=r.get("content", {}).get("sha"))


@app.delete("/api/dosyalar")
@api
def dosya_sil():
    b = govde()
    ghj("DELETE", f"/repos/{REPO}/contents/{b.get('yol', '').strip('/')}",
        json={"message": b.get("mesaj") or f"Panel: sil {b.get('yol')}", "sha": b.get("sha")})
    return jsonify(ok=True)


# --- skor tablosu (sifreli leaderboards dosyalarini coz) ---
ZORLUK = {0: "Kolay", 1: "Orta", 2: "Zor", 3: "Uzman"}


def fernet_al():
    from cryptography.fernet import Fernet
    k = cfg.get("veri_anahtari")
    if not k:
        raise Hata("Veri anahtarı girilmemiş. Sunucu sekmesinden DATA_ENCRYPTION_KEY değerini gir.", 409)
    return Fernet(k.encode())


@app.put("/api/ayarlar/veri-anahtari")
@api
def veri_anahtari():
    from cryptography.fernet import Fernet
    k = (govde().get("anahtar") or "").strip()
    try:
        Fernet(k.encode())
    except (ValueError, TypeError):
        raise Hata("Bu geçerli bir şifreleme anahtarı değil (44 karakter, = ile biter).")
    cfg["veri_anahtari"] = k
    save_cfg()
    return jsonify(ok=True)


def skor_dosyasi(f, yol):
    from cryptography.fernet import InvalidToken
    r = gh("GET", f"/repos/{REPO}/contents/{yol}")
    if r.status_code == 404:
        return None
    if not r.ok:
        raise Hata(f"GitHub {r.status_code}")
    j = r.json()
    ham = base64.b64decode(j["content"]) if j.get("content") else \
        base64.b64decode(ghj("GET", f"/repos/{REPO}/git/blobs/{j['sha']}")["content"])
    try:
        return json.loads(f.decrypt(ham))
    except InvalidToken:
        raise Hata("Dosya çözülemedi: veri anahtarı yanlış.", 409)


@app.get("/api/skor")
@api
def skor():
    """leaderboards/seasonX/sarki/Enstruman_N.json -> o enstrumanin tum sayfalari tek tablo."""
    from concurrent.futures import ThreadPoolExecutor
    yol = request.args.get("yol", "").strip("/")
    parca = yol.split("/")
    if len(parca) != 4 or parca[0] != "leaderboards" or not parca[3].endswith(".json"):
        raise Hata("Skor dosyası değil")
    enstruman = parca[3].rsplit("_", 1)[0]
    klasor = "/".join(parca[:3])
    f = fernet_al()
    with ThreadPoolExecutor(5) as ex:
        sayfalar = list(ex.map(lambda n: skor_dosyasi(f, f"{klasor}/{enstruman}_{n}.json"), range(5)))
    satirlar = []
    for s in sayfalar:
        for e in (s or {}).get("entries", []):
            b = e.get("best_run") or {}
            satirlar.append({"sira": e.get("rank"), "oyuncu": e.get("userName"), "skor": b.get("score"),
                             "dogruluk": b.get("accuracy"), "yildiz": b.get("stars"), "fc": b.get("fullcombo"),
                             "zorluk": ZORLUK.get(b.get("difficulty"), b.get("difficulty"))})
    satirlar.sort(key=lambda x: (x["sira"] is None, x["sira"] or 0))
    return jsonify(sezon=parca[1], sarki=parca[2], enstruman=enstruman, satirlar=satirlar)


# --- secret'lar + Epic anahtari ---
@app.get("/api/secrets")
@api
def secret_liste():
    s = ghj("GET", f"/repos/{REPO}/actions/secrets", params={"per_page": 100}).get("secrets", [])
    adlar = cfg.get("hesap_adlari", {})
    var = {x["name"]: x["updated_at"] for x in s}
    return jsonify(
        secrets=[{"ad": x["name"], "guncelleme": x["updated_at"]} for x in s],
        hesaplar=[{"ad": a, "aciklama": d, "guncelleme": var.get(a), "hesap": adlar.get(a),
                   "is": isler.get(a)} for a, d in HESAPLAR.items()],
    )


@app.put("/api/secrets/<ad>")
@api
def secret_yaz(ad):
    if not ad.replace("_", "").isalnum() or ad[0].isdigit() or ad.upper().startswith("GITHUB_"):
        raise Hata("Gecersiz secret adi (harf, rakam, _ ; GITHUB_ ile baslayamaz)")
    secret_kaydet(ad.upper(), govde().get("deger", ""))
    return jsonify(ok=True)


@app.delete("/api/secrets/<ad>")
@api
def secret_sil(ad):
    ghj("DELETE", f"/repos/{REPO}/actions/secrets/{ad}")
    return jsonify(ok=True)


isler = {}  # secret_adi -> {"durum", "link", "mesaj"}


def epic(url, auth, form=None, method="POST", as_json=False):
    h = {"Authorization": auth}
    if as_json:
        r = requests.request(method, url, headers=h, json={}, timeout=30)
    else:
        r = requests.request(method, url, headers=h, data=form or {}, timeout=30)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def anahtar_uret(secret_adi):
    is_ = isler[secret_adi]
    try:
        st, cc = epic(f"{ACC}/oauth/token", f"basic {SWITCH}", {"grant_type": "client_credentials"})
        if st != 200:
            raise RuntimeError(f"Epic'e baglanilamadi ({st})")
        st, dev = epic(f"{ACC}/oauth/deviceAuthorization", f"bearer {cc['access_token']}")
        if st != 200:
            raise RuntimeError(f"Giris linki alinamadi ({st})")
        is_.update(durum="bekliyor", link=dev["verification_uri_complete"],
                   mesaj="Linke dokun ve bu hesapla Epic'e giris yap.")
        bitis = time.time() + int(dev.get("expires_in", 600))
        while True:
            if time.time() > bitis:
                raise RuntimeError("Sure doldu, tekrar dene.")
            time.sleep(max(10, int(dev.get("interval", 10))))
            st, tok = epic(f"{ACC}/oauth/token", f"basic {SWITCH}",
                           {"grant_type": "device_code", "device_code": dev["device_code"]})
            if st == 200:
                break
            hata = tok.get("errorCode", "")
            if hata.endswith("authorization_pending") or hata.endswith("not_found"):
                continue
            if hata.endswith("corrective_action_required"):
                raise RuntimeError("Epic hesapta onay istiyor (dogum tarihi/sozlesme). "
                                   "epicgames.com'a bu hesapla girip onayla, sonra tekrar dene.")
            raise RuntimeError(f"Giris hatasi: {hata or st}")
        is_.update(durum="isleniyor", link=None, mesaj="Giris tamam, anahtar olusturuluyor...")
        _, ex = epic(f"{ACC}/oauth/exchange", f"bearer {tok['access_token']}", method="GET")
        st, an = epic(f"{ACC}/oauth/token", f"basic {ANDROID}",
                      {"grant_type": "exchange_code", "exchange_code": ex["code"]})
        if st != 200:
            raise RuntimeError(f"Hesap dogrulanamadi ({st})")
        st, da = epic(f"{ACC}/public/account/{an['account_id']}/deviceAuth",
                      f"bearer {an['access_token']}", as_json=True)
        if st != 200:
            raise RuntimeError(f"Anahtar olusturulamadi ({st})")
        secret_kaydet(secret_adi, json.dumps(
            {"account_id": da["accountId"], "device_id": da["deviceId"], "secret": da["secret"]}))
        hesap = an.get("displayName") or da["accountId"]
        cfg.setdefault("hesap_adlari", {})[secret_adi] = hesap
        save_cfg()
        is_.update(durum="tamam", mesaj=f"Kaydedildi: {hesap}")
    except Exception as e:
        is_.update(durum="hata", link=None, mesaj=str(e))


@app.route("/api/anahtar/<ad>", methods=["GET", "POST"])
@api
def anahtar(ad):
    if ad not in HESAPLAR:
        raise Hata("Bilinmeyen hesap", 404)
    if request.method == "POST":
        m = isler.get(ad)
        if not m or m["durum"] in ("tamam", "hata"):
            isler[ad] = {"durum": "basliyor", "link": None, "mesaj": "Epic giris linki hazirlaniyor..."}
            threading.Thread(target=anahtar_uret, args=(ad,), daemon=True).start()
    return jsonify(isler.get(ad) or {"durum": "yok"})


# --- sezon ---
def sezon_oku():
    r = gh("GET", f"/repos/{REPO}/contents/season.json")
    if not r.ok:
        return {}, None
    j = r.json()
    try:
        return json.loads(base64.b64decode(j["content"])), j["sha"]
    except (ValueError, KeyError):
        return {}, j.get("sha")


@app.put("/api/sezon")
@api
def sezon_yaz():
    try:
        n = int(govde().get("sezon"))
    except (TypeError, ValueError):
        raise Hata("Sezon bir sayi olmali")
    veri, sha = sezon_oku()
    veri["seasons"], veri["keep"] = [n], [n]
    body = {"message": f"Sezon {n} (panel)",
            "content": base64.b64encode((json.dumps(veri, indent=2) + "\n").encode()).decode()}
    if sha:
        body["sha"] = sha
    ghj("PUT", f"/repos/{REPO}/contents/season.json", json=body)
    return jsonify(ok=True)


# ================= android uygulamasi =================
ANDROID_WF = "android.yml"


def imza_hazirla():
    """Ilk seferde APK imza anahtari uretir ve GitHub secret'ina koyar (guncellemeler ayni imzayla gelsin)."""
    var = {x["name"] for x in ghj("GET", f"/repos/{REPO}/actions/secrets", params={"per_page": 100}).get("secrets", [])}
    if {"ANDROID_KEYSTORE", "ANDROID_KEYSTORE_PASS"} <= var:
        return
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    import datetime
    anahtar = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ad = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "FNFest Panel")])
    simdi = datetime.datetime.now(datetime.timezone.utc)
    sertifika = (x509.CertificateBuilder().subject_name(ad).issuer_name(ad).public_key(anahtar.public_key())
                 .serial_number(x509.random_serial_number()).not_valid_before(simdi)
                 .not_valid_after(simdi + datetime.timedelta(days=365 * 30)).sign(anahtar, hashes.SHA256()))
    sifre = secrets.token_urlsafe(24)
    p12 = pkcs12.serialize_key_and_certificates(b"fnfest", anahtar, sertifika, None,
                                                serialization.BestAvailableEncryption(sifre.encode()))
    yedek = os.path.join(os.path.dirname(CONFIG_PATH), "android-imza.p12")
    with open(yedek, "wb") as f:
        f.write(p12)
    os.chmod(yedek, 0o600)
    cfg["android_imza_sifre"] = sifre
    save_cfg()
    secret_kaydet("ANDROID_KEYSTORE", base64.b64encode(p12).decode())
    secret_kaydet("ANDROID_KEYSTORE_PASS", sifre)


def son_apk():
    a = ghj("GET", f"/repos/{REPO}/actions/artifacts", params={"name": "fnfest-panel-apk", "per_page": 1})
    a = [x for x in a.get("artifacts", []) if not x.get("expired")]
    return a[0] if a else None


@app.get("/api/android")
@api
def android_durum():
    r = gh("GET", f"/repos/{REPO}/actions/workflows/{ANDROID_WF}/runs", params={"per_page": 1})
    if r.status_code == 404:
        raise Hata("android.yml iş akışı repoda yok. Güncel dosyaları repoya yükle.")
    runs = r.json().get("workflow_runs", []) if r.ok else []
    apk = son_apk()
    return jsonify(calisma=run_ozet(runs[0]) if runs else None,
                   apk={"tarih": apk["created_at"], "boyut": apk["size_in_bytes"]} if apk else None)


@app.post("/api/android/derle")
@api
def android_derle():
    imza_hazirla()
    ghj("POST", f"/repos/{REPO}/actions/workflows/{ANDROID_WF}/dispatches", json={"ref": "main"})
    return jsonify(ok=True)


@app.get("/indir/android.apk")
def android_indir():
    if not session.get("ok"):
        return "Giris gerekli", 401
    apk = son_apk()
    if not apk:
        return "APK yok, once panelden derle.", 404
    r = gh("GET", f"/repos/{REPO}/actions/artifacts/{apk['id']}/zip", allow_redirects=True)
    if not r.ok:
        return f"APK indirilemedi ({r.status_code})", 502
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        ad = next(n for n in z.namelist() if n.endswith(".apk"))
        veri = z.read(ad)
    return Response(veri, mimetype="application/vnd.android.package-archive",
                    headers={"Content-Disposition": 'attachment; filename="FNFest-Panel.apk"'})


# ================= sunucu =================
def _oku(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


@app.get("/api/sunucu")
@api
def sunucu():
    mem = {}
    for satir in _oku("/proc/meminfo").splitlines():
        k, _, v = satir.partition(":")
        mem[k] = int(v.split()[0]) * 1024 if v.split() else 0
    disk = shutil.disk_usage("/")
    up = float((_oku("/proc/uptime") or "0").split()[0])
    try:
        yuk = os.getloadavg()
    except OSError:
        yuk = (0, 0, 0)
    servisler = {}
    for s in ("fest-panel", "caddy"):
        try:
            servisler[s] = subprocess.run(["systemctl", "is-active", s], capture_output=True,
                                          text=True, timeout=5).stdout.strip() or "?"
        except (OSError, subprocess.TimeoutExpired):
            servisler[s] = "?"
    return jsonify(
        host=os.uname().nodename, cekirdek=os.cpu_count(), yuk=[round(x, 2) for x in yuk],
        ram_toplam=mem.get("MemTotal", 0), ram_bos=mem.get("MemAvailable", 0),
        disk_toplam=disk.total, disk_bos=disk.free, uptime_sn=int(up), servisler=servisler,
        terminal_dizin=terminal["dizin"],
        veri_anahtari=bool(cfg.get("veri_anahtari")),
    )


terminal = {"dizin": os.path.expanduser("~") if os.path.isdir(os.path.expanduser("~")) else "/"}
terminal_kilit = threading.Lock()


@app.post("/api/terminal")
@api
def terminal_calistir():
    """Komutu root olarak calistirir (kurulumda verilen sudo yetkisiyle). Tam yetki."""
    komut = (govde().get("komut") or "").strip()
    if not komut:
        raise Hata("Komut bos")
    isaret = f"__PANEL_DIZIN_{secrets.token_hex(4)}__"
    betik = (f"exec 2>&1\ncd {json.dumps(terminal['dizin'])} 2>/dev/null || cd /\n{komut}\n"
             f"__k=$?\necho; echo {isaret}; pwd; exit $__k")
    arg = ["bash", "-c", betik]
    if os.geteuid() != 0 and shutil.which("sudo"):
        arg = ["sudo", "-n", "-H"] + arg
    zaman = min(int(govde().get("zaman_asimi") or 120), 3600)
    with terminal_kilit:
        try:
            p = subprocess.run(arg, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=zaman,
                               env={**os.environ, "TERM": "dumb"})
            cikti, kod = p.stdout.decode("utf-8", "replace"), p.returncode
        except subprocess.TimeoutExpired as e:
            cikti, kod = (e.stdout or b"").decode("utf-8", "replace") + "\n[zaman asimi]", -1
        if isaret in cikti:
            cikti, _, sonra = cikti.rpartition(isaret)
            cikti = cikti[:-1] if cikti.endswith("\n\n") else cikti
            if sonra.strip():
                terminal["dizin"] = sonra.strip().splitlines()[0]
    return jsonify(cikti=cikti[-200_000:], kod=kod, dizin=terminal["dizin"])


@app.post("/api/panel/guncelle")
@api
def panel_guncelle():
    """panel.py ve arayuz.html'i repodan indirip servisi yeniden baslatir."""
    dosyalar = ("panel.py", "arayuz.html", "ikon-192.png", "ikon-512.png")
    for ad in dosyalar:
        r = requests.get(f"{RAW}/{ad}", timeout=30)
        if r.status_code != 200:
            raise Hata(f"{ad} indirilemedi ({r.status_code})")
        if ad == "panel.py":
            compile(r.text, ad, "exec")  # bozuk dosyayla servisi dusurme
        with open(os.path.join(BURASI, ad + ".yeni"), "wb") as f:
            f.write(r.content)
    for ad in dosyalar:
        os.replace(os.path.join(BURASI, ad + ".yeni"), os.path.join(BURASI, ad))
    yeniden_baslat()
    return jsonify(ok=True)


@app.post("/api/panel/yeniden-baslat")
@api
def panel_yeniden():
    yeniden_baslat()
    return jsonify(ok=True)


def yeniden_baslat():
    def _r():
        time.sleep(1)
        subprocess.run(["sudo", "-n", "systemctl", "restart", "fest-panel"], check=False)
    threading.Thread(target=_r, daemon=True).start()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PANEL_PORT", "8080")))
