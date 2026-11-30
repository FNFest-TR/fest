"""
Epic hesabi icin KALICI giris anahtari (device auth) olusturur.
Bir kere calistir, cikan degeri GitHub Secret olarak kaydet; bir daha token yenilemen gerekmez.
(Anahtar sadece Epic sifreni degistirirsen veya anahtari iptal edersen gecersiz olur.)

Sadece Python standart kutuphanesi kullanir, ek kurulum gerekmez.
"""
import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

ACC = "https://account-public-service-prod.ol.epicgames.com/account/api"
SWITCH = base64.b64encode(b"98f7e42c2e3a4f86a74eb43fbb41ed39:0a2449a2-001a-451e-afec-3e812901c4d7").decode()
# fortniteAndroidGameClient: DeviceAuthGenerator ve rebootpy de bunu kullaniyor
ANDROID = base64.b64encode(b"3f69e56c7649492c8cc29f1af08a8a12:b51ee9cb12234f50a69efa67ef53812e").decode()
REPO_SECRETS = "https://github.com/FNFest-TR/fest/settings/secrets/actions"


def call(url, auth, form=None, method="POST", as_json=False):
    if as_json:
        data, ctype = b"{}", "application/json"
    else:
        data = urllib.parse.urlencode(form or {}).encode() if method == "POST" else None
        ctype = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": auth,
        "Content-Type": ctype,
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def main():
    # 1) Cihaz kodu al
    st, cc = call(f"{ACC}/oauth/token", f"basic {SWITCH}", {"grant_type": "client_credentials"})
    if st != 200:
        sys.exit(f"Epic'e baglanilamadi ({st}): {cc}")
    st, dev = call(f"{ACC}/oauth/deviceAuthorization", f"bearer {cc['access_token']}")
    if st != 200:
        sys.exit(f"Giris linki alinamadi ({st}): {dev}")

    link = dev["verification_uri_complete"]
    print("\nTarayicida Epic giris sayfasi aciliyor. Hangi hesap icin anahtar istiyorsan onunla giris yap.")
    print(f"Acilmazsa bu linki ac: {link}\n")
    webbrowser.open(link)

    # 2) Kullanici giris yapana kadar bekle
    deadline = time.time() + int(dev.get("expires_in", 600))
    tok = None
    while time.time() < deadline:
        time.sleep(max(10, int(dev.get("interval", 10))))
        st, tok = call(f"{ACC}/oauth/token", f"basic {SWITCH}",
                       {"grant_type": "device_code", "device_code": dev["device_code"]})
        if st == 200:
            break
        hata = tok.get("errorCode", "")
        if hata.endswith("authorization_pending") or hata.endswith("not_found"):
            print("  giris bekleniyor...", end="\r")
            continue
        if hata.endswith("corrective_action_required"):
            sys.exit("Epic hesabinda onay bekleyen bir islem var (dogum tarihi / sozlesme). "
                     "epicgames.com'a bu hesapla girip onayla, sonra tekrar calistir.")
        sys.exit(f"Giris hatasi ({st}): {tok}")
    else:
        sys.exit("Sure doldu, tekrar calistir.")

    # 3) iOS istemcisine gec ve kalici anahtari olustur
    st, ex = call(f"{ACC}/oauth/exchange", f"bearer {tok['access_token']}", method="GET")
    st, ios = call(f"{ACC}/oauth/token", f"basic {ANDROID}", {"grant_type": "exchange_code", "exchange_code": ex["code"]})
    if st != 200:
        sys.exit(f"Hesap dogrulanamadi ({st}): {ios}")
    st, da = call(f"{ACC}/public/account/{ios['account_id']}/deviceAuth", f"bearer {ios['access_token']}", as_json=True)
    if st != 200:
        sys.exit(f"Anahtar olusturulamadi ({st}): {da}")

    value = json.dumps({"account_id": da["accountId"], "device_id": da["deviceId"], "secret": da["secret"]})
    name = ios.get("displayName") or da["accountId"]
    with open(f"device_auth_{name}.json", "w", encoding="utf-8") as f:
        f.write(value)

    copied = False
    if sys.platform == "win32":
        try:
            subprocess.run("clip", input=value.encode("utf-16"), check=True)
            copied = True
        except Exception:
            pass

    print(f"\n\nTAMAM! Hesap: {name}")
    print("Secret degeri" + (" panoya kopyalandi" if copied else "") + ":\n")
    print(value)
    print("\nGitHub'da 'New repository secret' > isim: EPIC_DEVICE_AUTH (2. hesap _1, 3. hesap _2, 4. hesap _3) > Ctrl+V > Kaydet.")
    print(f"Ayrica device_auth_{name}.json dosyasina kaydedildi (kimseyle paylasma, repoya yukleme).")
    webbrowser.open(REPO_SECRETS)


if __name__ == "__main__":
    try:
        main()
    finally:
        if sys.platform == "win32":
            input("\nKapatmak icin Enter...")
