#!/usr/bin/env bash
# FNFest Panel - tek komutla kurulum (Oracle Ubuntu / Oracle Linux)
#   curl -fsSL https://raw.githubusercontent.com/FNFest-TR/fest/main/panel/kur.sh | sudo bash
set -euo pipefail

PORT="${PANEL_PORT:-8080}"
DIR=/opt/fest-panel
RAW=https://raw.githubusercontent.com/FNFest-TR/fest/main/panel/panel.py

[ "$(id -u)" -eq 0 ] || { echo "sudo ile calistir"; exit 1; }

echo "==> Paketler kuruluyor"
if command -v apt-get >/dev/null; then
  apt-get update -qq && apt-get install -y -qq python3 python3-venv curl >/dev/null
else
  dnf install -y -q python3 curl >/dev/null
fi

echo "==> Panel indiriliyor"
mkdir -p "$DIR"
curl -fsSL "$RAW" -o "$DIR/panel.py"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q flask requests pynacl waitress

id fest-panel >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin -d "$DIR" fest-panel
chown -R fest-panel: "$DIR"

echo "==> Servis olusturuluyor"
cat > /etc/systemd/system/fest-panel.service <<EOF
[Unit]
Description=FNFest Panel
After=network-online.target

[Service]
User=fest-panel
WorkingDirectory=$DIR
Environment=PANEL_CONFIG=$DIR/config.json
ExecStart=$DIR/venv/bin/waitress-serve --host=0.0.0.0 --port=$PORT --threads=8 panel:app
Restart=always

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now fest-panel
systemctl restart fest-panel

echo "==> Sunucu guvenlik duvari aciliyor ($PORT)"
if command -v firewall-cmd >/dev/null && systemctl is-active -q firewalld; then
  firewall-cmd -q --permanent --add-port=$PORT/tcp && firewall-cmd -q --reload
elif command -v iptables >/dev/null; then
  iptables -C INPUT -p tcp --dport $PORT -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp --dport $PORT -j ACCEPT
  command -v netfilter-persistent >/dev/null && netfilter-persistent save >/dev/null 2>&1 || true
fi

IP=$(curl -fsS https://api.ipify.org || echo "SUNUCU_IP")
echo
echo "✅ Panel kuruldu:  http://$IP:$PORT"
echo "   Acilmazsa Oracle Cloud'da: Networking > VCN > Security List > Ingress Rule ekle: 0.0.0.0/0, TCP, port $PORT"
