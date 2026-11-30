"""
FNFest Yonetim Paneli - Oracle sunucusunda calisir.

- Son calismalari gosterir, "Simdi Calistir" ile gece isini elle baslatir
- Epic hesaplari icin kalici anahtari (device auth) uretir ve GitHub secret'ina KENDISI kaydeder
- season.json'u duzenler, depo boyutunu gosterir

Ayarlar: /opt/fest-panel/config.json (ilk acilista panelden girilir)
"""
import base64
import json
import os
import secrets
import threading
import time
from functools import wraps

import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session, url_for
from nacl import encoding, public
from werkzeug.security import check_password_hash, generate_password_hash

CONFIG_PATH = os.environ.get("PANEL_CONFIG", "/opt/fest-panel/config.json")
REPO = os.environ.get("PANEL_REPO", "FNFest-TR/fest")
WORKFLOW = "main.yml"
GH = "https://api.github.com"
ACC = "https://account-public-service-prod.ol.epicgames.com/account/api"
SWITCH = base64.b64encode(b"98f7e42c2e3a4f86a74eb43fbb41ed39:0a2449a2-001a-451e-afec-3e812901c4d7").decode()
ANDROID = base64.b64encode(b"3f69e56c7649492c8cc29f1af08a8a12:b51ee9cb12234f50a69efa67ef53812e").decode()
HESAPLAR = [
    ("EPIC_DEVICE_AUTH", "1. hesap (Gitar, Bass, Bateri + sezon/setlist)"),
    ("EPIC_DEVICE_AUTH_1", "2. hesap (Vokal, Pro Gitar, Pro Bass)"),
    ("EPIC_DEVICE_AUTH_2", "3. hesap (Pro Bateri, Pro Zil, Pro Vokal)"),
]

app = Flask(__name__)


# ---------------- ayarlar ----------------
def load_cfg():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cfg(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)


cfg = load_cfg()
if "flask_secret" not in cfg:
    cfg["flask_secret"] = secrets.token_hex(32)
    save_cfg(cfg)
app.secret_key = cfg["flask_secret"]


def giris_gerekli(f):
    @wraps(f)
    def w(*a, **k):
        if not cfg.get("password_hash") or not cfg.get("github_token"):
            return redirect(url_for("kurulum"))
        if not session.get("ok"):
            return redirect(url_for("giris"))
        return f(*a, **k)
    return w


# ---------------- GitHub ----------------
def gh(method, path, **kw):
    r = requests.request(method, f"{GH}{path}", timeout=30, headers={
        "Authorization": f"Bearer {cfg.get('github_token', '')}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }, **kw)
    return r


def secret_kaydet(name, value):
    key = gh("GET", f"/repos/{REPO}/actions/secrets/public-key")
    key.raise_for_status()
    k = key.json()
    box = public.SealedBox(public.PublicKey(k["key"].encode(), encoding.Base64Encoder()))
    enc = base64.b64encode(box.encrypt(value.encode())).decode()
    r = gh("PUT", f"/repos/{REPO}/actions/secrets/{name}", json={"encrypted_value": enc, "key_id": k["key_id"]})
    r.raise_for_status()


# ---------------- Epic device auth (arka planda) ----------------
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
    """Epic giris linki olusturur, kullanici giris yapinca anahtari uretip GitHub'a kaydeder."""
    is_ = isler[secret_adi]
    try:
        st, cc = epic(f"{ACC}/oauth/token", f"basic {SWITCH}", {"grant_type": "client_credentials"})
        if st != 200:
            raise RuntimeError(f"Epic'e baglanilamadi ({st})")
        st, dev = epic(f"{ACC}/oauth/deviceAuthorization", f"bearer {cc['access_token']}")
        if st != 200:
            raise RuntimeError(f"Giris linki alinamadi ({st})")
        is_.update(durum="bekliyor", link=dev["verification_uri_complete"],
                   mesaj="Linke tikla ve bu hesapla Epic'e giris yap.")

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

        is_.update(durum="isleniyor", mesaj="Giris tamam, anahtar olusturuluyor...")
        _, ex = epic(f"{ACC}/oauth/exchange", f"bearer {tok['access_token']}", method="GET")
        st, an = epic(f"{ACC}/oauth/token", f"basic {ANDROID}",
                      {"grant_type": "exchange_code", "exchange_code": ex["code"]})
        if st != 200:
            raise RuntimeError(f"Hesap dogrulanamadi ({st})")
        st, da = epic(f"{ACC}/public/account/{an['account_id']}/deviceAuth",
                      f"bearer {an['access_token']}", as_json=True)
        if st != 200:
            raise RuntimeError(f"Anahtar olusturulamadi ({st})")

        deger = json.dumps({"account_id": da["accountId"], "device_id": da["deviceId"], "secret": da["secret"]})
        secret_kaydet(secret_adi, deger)
        hesap = an.get("displayName") or da["accountId"]
        cfg.setdefault("hesap_adlari", {})[secret_adi] = hesap
        save_cfg(cfg)
        is_.update(durum="tamam", link=None, mesaj=f"Kaydedildi: {hesap}")
    except Exception as e:  # kullaniciya goster
        is_.update(durum="hata", link=None, mesaj=str(e))


# ---------------- sayfalar ----------------
SAYFA = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FNFest Panel</title><style>
:root{--bg:#0f1115;--kart:#181b22;--yazi:#e8eaf0;--soluk:#8b91a1;--ana:#7c5cff;--iyi:#2ecc71;--kotu:#ff5c5c;--sari:#f5b942}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--yazi)}
main{max-width:760px;margin:auto;padding:16px}h1{font-size:20px;margin:8px 0 16px}h2{font-size:15px;margin:0 0 12px;color:var(--soluk);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.kart{background:var(--kart);border-radius:14px;padding:16px;margin-bottom:14px}
.satir{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:9px 0;border-top:1px solid #23272f}.satir:first-of-type{border-top:0}
button,.btn{background:var(--ana);color:#fff;border:0;border-radius:10px;padding:10px 14px;font-size:14px;cursor:pointer;text-decoration:none;display:inline-block}
button.ikincil{background:#2a2f3a}input,textarea{width:100%;background:#0f1115;color:var(--yazi);border:1px solid #2a2f3a;border-radius:10px;padding:10px;font-size:14px}
.soluk{color:var(--soluk);font-size:13px}.iyi{color:var(--iyi)}.kotu{color:var(--kotu)}.sari{color:var(--sari)}
.ust{display:flex;justify-content:space-between;align-items:center}.mesaj{padding:10px;border-radius:10px;background:#23272f;margin-bottom:14px}
a{color:#a99bff}
</style></head><body><main>{{ icerik|safe }}</main></body></html>"""


def sayfa(html, **kw):
    return render_template_string(SAYFA, icerik=render_template_string(html, **kw))


@app.route("/kurulum", methods=["GET", "POST"])
def kurulum():
    if cfg.get("password_hash") and cfg.get("github_token") and not session.get("ok"):
        return redirect(url_for("giris"))
    hata = None
    if request.method == "POST":
        sifre, token = request.form.get("sifre", ""), request.form.get("token", "").strip()
        if len(sifre) < 6:
            hata = "Sifre en az 6 karakter olsun."
        else:
            cfg["github_token"] = token
            r = gh("GET", f"/repos/{REPO}/actions/secrets/public-key")
            if r.status_code != 200:
                cfg.pop("github_token", None)
                hata = f"GitHub token calismadi ({r.status_code}). Yetkileri kontrol et."
            else:
                cfg["password_hash"] = generate_password_hash(sifre)
                save_cfg(cfg)
                session["ok"] = True
                return redirect(url_for("ana"))
    return sayfa("""
<h1>FNFest Panel · Ilk Kurulum</h1>
{% if hata %}<div class="mesaj kotu">{{hata}}</div>{% endif %}
<form method="post" class="kart">
<h2>1 · GitHub anahtari</h2>
<p class="soluk">GitHub'da <a href="https://github.com/settings/personal-access-tokens/new" target="_blank">yeni token</a> olustur:
Repository access → <b>{{repo}}</b>; Permissions → <b>Actions</b>, <b>Secrets</b>, <b>Contents</b>: Read and write. Olusan tokeni buraya yapistir.</p>
<input name="token" placeholder="github_pat_..." required>
<h2 style="margin-top:18px">2 · Panel sifresi</h2>
<input name="sifre" type="password" placeholder="Panel sifren" required>
<p><button>Kaydet</button></p></form>""", hata=hata, repo=REPO)


@app.route("/giris", methods=["GET", "POST"])
def giris():
    hata = None
    if request.method == "POST":
        if check_password_hash(cfg.get("password_hash", ""), request.form.get("sifre", "")):
            session["ok"] = True
            session.permanent = True
            return redirect(url_for("ana"))
        time.sleep(1)
        hata = "Sifre yanlis."
    return sayfa("""<h1>FNFest Panel</h1>{% if hata %}<div class="mesaj kotu">{{hata}}</div>{% endif %}
<form method="post" class="kart"><input name="sifre" type="password" placeholder="Sifre" autofocus>
<p><button>Giris</button></p></form>""", hata=hata)


@app.route("/cikis")
def cikis():
    session.clear()
    return redirect(url_for("giris"))


def durum_rengi(run):
    if run["status"] != "completed":
        return "sari", "Calisiyor"
    return ("iyi", "Basarili") if run["conclusion"] == "success" else ("kotu", run["conclusion"] or "Hata")


@app.route("/")
@giris_gerekli
def ana():
    mesaj = session.pop("mesaj", None)
    repo = gh("GET", f"/repos/{REPO}")
    boyut = f"{repo.json().get('size', 0) / 1024:.0f} MB" if repo.ok else "?"
    runs = gh("GET", f"/repos/{REPO}/actions/workflows/{WORKFLOW}/runs", params={"per_page": 8})
    calismalar = []
    for r in (runs.json().get("workflow_runs", []) if runs.ok else []):
        renk, yazi = durum_rengi(r)
        calismalar.append({"renk": renk, "yazi": yazi, "zaman": r["created_at"].replace("T", " ")[:16],
                           "link": r["html_url"], "tetik": "elle" if r["event"] == "workflow_dispatch" else "gece"})
    sec = gh("GET", f"/repos/{REPO}/actions/secrets", params={"per_page": 100})
    var = {s["name"]: s["updated_at"][:10] for s in (sec.json().get("secrets", []) if sec.ok else [])}
    hesaplar = [{"ad": a, "aciklama": d, "var": var.get(a), "hesap": cfg.get("hesap_adlari", {}).get(a),
                 "is": isler.get(a)} for a, d in HESAPLAR]
    sezon = sezon_oku()[0]
    return sayfa("""
<div class="ust"><h1>FNFest Panel</h1><a href="/cikis" class="soluk">Cikis</a></div>
{% if mesaj %}<div class="mesaj">{{mesaj}}</div>{% endif %}

<div class="kart"><h2>Durum</h2>
<div class="satir"><span>Depo boyutu</span><b>{{boyut}}</b></div>
<div class="satir"><span>Taranan sezon</span><b>{{sezon.get('seasons')}}</b></div>
<div class="satir"><span>Gece isi</span>
<form method="post" action="/calistir"><button>Simdi Calistir</button></form></div></div>

<div class="kart"><h2>Son calismalar</h2>
{% for c in calismalar %}<div class="satir"><span>{{c.zaman}} <span class="soluk">({{c.tetik}})</span></span>
<a class="{{c.renk}}" href="{{c.link}}" target="_blank">{{c.yazi}}</a></div>
{% else %}<p class="soluk">Kayit yok.</p>{% endfor %}</div>

<div class="kart"><h2>Epic hesaplari (kalici anahtar)</h2>
{% for h in hesaplar %}<div class="satir" id="{{h.ad}}"><div>
<b>{{h.ad}}</b><div class="soluk">{{h.aciklama}}</div>
<div class="soluk">{% if h.var %}<span class="iyi">Kayitli</span> · {{h.var}}{% if h.hesap %} · {{h.hesap}}{% endif %}{% else %}<span class="kotu">Yok</span>{% endif %}</div>
<div class="durum soluk"></div></div>
<button class="ikincil" onclick="uret('{{h.ad}}')">{% if h.var %}Yenile{% else %}Olustur{% endif %}</button></div>{% endfor %}
<p class="soluk">Oynadigin ana hesabi kullanma; bu hesaplar sadece veri cekmek icin olsun.</p></div>

<div class="kart"><h2>Sezon</h2>
<p class="soluk">Yeni sezon acilinca kendiliginden guncellenir. Elle degistirmek istersen:</p>
<form method="post" action="/sezon" style="display:flex;gap:8px">
<input name="sezon" value="{{ (sezon.get('seasons') or [''])[0] }}" inputmode="numeric" style="max-width:120px">
<button class="ikincil">Kaydet</button></form></div>

<script>
function goster(ad, j){
  const d=document.querySelector('#'+ad+' .durum');
  let h=j.mesaj||'';
  if(j.link) h+=' <a href="'+j.link+'" target="_blank"><b>Epic girisini ac</b></a>';
  d.innerHTML=h; d.className='durum '+(j.durum=='hata'?'kotu':j.durum=='tamam'?'iyi':'sari');
  if(j.durum=='tamam') setTimeout(()=>location.reload(),1500);
  else if(j.durum!='hata') setTimeout(()=>takip(ad),3000);
}
function takip(ad){fetch('/anahtar/'+ad).then(r=>r.json()).then(j=>goster(ad,j))}
function uret(ad){fetch('/anahtar/'+ad,{method:'POST'}).then(r=>r.json()).then(j=>goster(ad,j))}
{% for h in hesaplar %}{% if h.is and h.is.durum in ['basliyor','bekliyor','isleniyor'] %}takip('{{h.ad}}');{% endif %}{% endfor %}
</script>""", boyut=boyut, calismalar=calismalar, hesaplar=hesaplar, sezon=sezon, mesaj=mesaj)


@app.route("/calistir", methods=["POST"])
@giris_gerekli
def calistir():
    r = gh("POST", f"/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches", json={"ref": "main"})
    session["mesaj"] = "Baslatildi, birkac saniye icinde listede gorunur." if r.status_code == 204 \
        else f"Baslatilamadi ({r.status_code}): {r.text[:200]}"
    return redirect(url_for("ana"))


@app.route("/anahtar/<ad>", methods=["GET", "POST"])
@giris_gerekli
def anahtar(ad):
    if ad not in dict(HESAPLAR):
        return jsonify(durum="hata", mesaj="Bilinmeyen hesap"), 404
    if request.method == "POST":
        mevcut = isler.get(ad)
        if not mevcut or mevcut["durum"] in ("tamam", "hata"):
            isler[ad] = {"durum": "basliyor", "link": None, "mesaj": "Epic giris linki hazirlaniyor..."}
            threading.Thread(target=anahtar_uret, args=(ad,), daemon=True).start()
    return jsonify(isler.get(ad) or {"durum": "yok"})


def sezon_oku():
    r = gh("GET", f"/repos/{REPO}/contents/season.json")
    if not r.ok:
        return {}, None
    j = r.json()
    try:
        return json.loads(base64.b64decode(j["content"])), j["sha"]
    except (ValueError, KeyError):
        return {}, j.get("sha")


@app.route("/sezon", methods=["POST"])
@giris_gerekli
def sezon():
    try:
        n = int(request.form["sezon"])
    except (KeyError, ValueError):
        session["mesaj"] = "Sezon bir sayi olmali."
        return redirect(url_for("ana"))
    veri, sha = sezon_oku()
    veri["seasons"], veri["keep"] = [n], [n]
    icerik = base64.b64encode((json.dumps(veri, indent=2) + "\n").encode()).decode()
    body = {"message": f"Sezon {n} (panel)", "content": icerik}
    if sha:
        body["sha"] = sha
    r = gh("PUT", f"/repos/{REPO}/contents/season.json", json=body)
    session["mesaj"] = f"Sezon {n} kaydedildi." if r.ok else f"Kaydedilemedi ({r.status_code})"
    return redirect(url_for("ana"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PANEL_PORT", "8080")))
