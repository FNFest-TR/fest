#!/usr/bin/env bash
# FNFest Panel - tek komutla kurulum (Oracle Ubuntu / Oracle Linux, x86 veya ARM)
#   curl -fsSL https://raw.githubusercontent.com/FNFest-TR/fest/main/panel/kur.sh | sudo bash
#
# Kurar: panel (Python), Caddy (otomatik HTTPS sertifikasi), systemd servisleri.
# Adres: https://<sunucu-ip-tireli>.sslip.io  (alan adin varsa: PANEL_ALAN=panel.ornek.com)
set -euo pipefail

DIR=/opt/fest-panel
RAW=https://raw.githubusercontent.com/FNFest-TR/fest/${PANEL_DAL:-main}/panel
PORT=8080

[ "$(id -u)" -eq 0 ] || { echo "Bu komutu sudo ile calistir."; exit 1; }

echo "==> Paketler kuruluyor"
if command -v apt-get >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv curl iptables-persistent >/dev/null || \
    apt-get install -y -qq python3 python3-venv curl >/dev/null
else
  dnf install -y -q python3 curl >/dev/null
fi

echo "==> Panel indiriliyor"
mkdir -p "$DIR"
curl -fsSL "$RAW/panel.py" -o "$DIR/panel.py"
curl -fsSL "$RAW/arayuz.html" -o "$DIR/arayuz.html"
for f in ikon-192.png ikon-512.png; do curl -fsSL "$RAW/$f" -o "$DIR/$f"; done
[ -d "$DIR/venv" ] || python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q flask requests pynacl waitress cryptography

id fest-panel >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin -d "$DIR" fest-panel
chown -R fest-panel: "$DIR"
# Tam yetki: panel terminali ve "yeniden baslat" root olarak calisabilsin
echo "fest-panel ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/fest-panel
chmod 440 /etc/sudoers.d/fest-panel

echo "==> Panel servisi"
cat > /etc/systemd/system/fest-panel.service <<EOF
[Unit]
Description=FNFest Panel
After=network-online.target

[Service]
User=fest-panel
WorkingDirectory=$DIR
Environment=PANEL_CONFIG=$DIR/config.json
Environment=PANEL_HTTPS=1
ExecStart=$DIR/venv/bin/waitress-serve --host=127.0.0.1 --port=$PORT --threads=8 panel:app
Restart=always

[Install]
WantedBy=multi-user.target
EOF

echo "==> Caddy (HTTPS) kuruluyor"
case "$(uname -m)" in aarch64|arm64) ARCH=arm64 ;; *) ARCH=amd64 ;; esac
if ! command -v caddy >/dev/null; then
  curl -fsSL "https://caddyserver.com/api/download?os=linux&arch=$ARCH" -o /usr/local/bin/caddy
  chmod +x /usr/local/bin/caddy
fi
id caddy >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin -d /var/lib/caddy -m caddy

IP=$(curl -fsS -4 https://api.ipify.org)
ALAN="${PANEL_ALAN:-${IP//./-}.sslip.io}"
mkdir -p /etc/caddy
cat > /etc/caddy/Caddyfile <<EOF
$ALAN {
  encode gzip
  reverse_proxy 127.0.0.1:$PORT
  header Strict-Transport-Security "max-age=31536000"
}
EOF
cat > /etc/systemd/system/caddy.service <<EOF
[Unit]
Description=Caddy
After=network-online.target

[Service]
User=caddy
ExecStart=/usr/local/bin/caddy run --config /etc/caddy/Caddyfile
ExecReload=/usr/local/bin/caddy reload --config /etc/caddy/Caddyfile
AmbientCapabilities=CAP_NET_BIND_SERVICE
Environment=XDG_DATA_HOME=/var/lib/caddy
Restart=always

[Install]
WantedBy=multi-user.target
EOF

echo "==> Guvenlik duvari (80, 443)"
if command -v firewall-cmd >/dev/null && systemctl is-active -q firewalld; then
  firewall-cmd -q --permanent --add-service=http --add-service=https && firewall-cmd -q --reload
elif command -v iptables >/dev/null; then
  for p in 80 443; do
    iptables -C INPUT -p tcp --dport $p -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp --dport $p -j ACCEPT
  done
  if command -v netfilter-persistent >/dev/null; then netfilter-persistent save >/dev/null 2>&1 || true; fi
fi

systemctl daemon-reload
systemctl enable -q fest-panel caddy
systemctl restart fest-panel caddy

echo
echo "✅ Panel kuruldu:  https://$ALAN"
echo
echo "Sayfa acilmazsa Oracle Cloud'da tek seferlik su ayari yap:"
echo "  Networking > Virtual Cloud Networks > (agin) > Security Lists > Default"
echo "  Add Ingress Rules: Source 0.0.0.0/0, TCP, Destination Port 80,443"
echo "Kurduktan hemen sonra adresi ac ve sifreni belirle."
