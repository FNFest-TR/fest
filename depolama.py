"""
Akilli depolama: yeni indirilen skor dosyalarini depoya kopyalar ama
icerigi DEGISMEYEN dosyalara dokunmaz.

Neden: Fernet her sifrelemede farkli cikti uretir. Eskiden ayni skorlar bile
her gece "yeni dosya" olarak ~1.3 GB yeniden yukleniyordu. Artik sadece
gercekten degisen sayfalar yuklenir.

Kullanim: python depolama.py <yeni_klasor> <depo_leaderboards_klasoru>
"""
import json
import os
import shutil
import sys

from cryptography.fernet import Fernet, InvalidToken


def icerik(fernet, path):
    """Dosyayi coz, her calismada degisen 'time' alanini at."""
    try:
        with open(path, "rb") as f:
            data = json.loads(fernet.decrypt(f.read()))
    except (InvalidToken, ValueError, OSError):
        return None
    for e in data.get("entries", []):
        for s in e.get("sessions", []):
            s.pop("time", None)
    return data


def main(yeni, depo):
    fernet = Fernet(os.environ["DATA_ENCRYPTION_KEY"].encode())
    ayni = degisen = 0
    for kok, _, dosyalar in os.walk(yeni):
        for ad in dosyalar:
            kaynak = os.path.join(kok, ad)
            hedef = os.path.join(depo, os.path.relpath(kaynak, yeni))
            if os.path.exists(hedef) and icerik(fernet, kaynak) == icerik(fernet, hedef) is not None:
                ayni += 1
                continue
            os.makedirs(os.path.dirname(hedef), exist_ok=True)
            shutil.copyfile(kaynak, hedef)
            degisen += 1
    print(f"Degisen/yeni: {degisen} | Ayni kaldigi icin atlanan: {ayni}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
