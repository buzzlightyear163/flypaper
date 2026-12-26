#!/bin/bash
# FLYPAPER server. Fill in the three lines below, then paste ALL of this into "Cloud config" when you create the server.
HELIUS_API_KEY="PASTE-HELIUS-KEY-HERE"
JUPITER_API_KEY="PASTE-JUPITER-KEY-HERE"
BOT_PRIVATE_KEY="PASTE-THE-FLY-WALLETS-PRIVATE-KEY-HERE"
# ------------------------------ nothing to change below this line ------------------------------
ARENA_URL="https://eubbnwnrtwbtjljottdq.supabase.co/functions/v1/ingest"
ARENA_TOKEN="__TOKEN__"
umask 077
printf 'HELIUS_API_KEY=%s\nJUPITER_API_KEY=%s\nBOT_PRIVATE_KEY=%s\nARENA_URL=%s\nARENA_TOKEN=%s\n' "$HELIUS_API_KEY" "$JUPITER_API_KEY" "$BOT_PRIVATE_KEY" "$ARENA_URL" "$ARENA_TOKEN" > /etc/flypaper.env
umask 022
export DEBIAN_FRONTEND=noninteractive
until apt-get update && apt-get install -y docker.io docker-compose-v2 docker-buildx git; do sleep 10; done
until [ -d /opt/flypaper/.git ] || git clone https://github.com/buzzlightyear163/flypaper.git /opt/flypaper; do sleep 30; done
cat > /usr/local/bin/flypaper-update <<'EOF'
#!/bin/bash
# starts the arena, and rebuilds it when the bot's code on GitHub has changed
exec 9>/run/flypaper.lock; flock -n 9 || exit 0
# no container may read the server's start-up text, which holds the keys
iptables -C DOCKER-USER -d 169.254.169.254 -j DROP 2>/dev/null || iptables -I DOCKER-USER -d 169.254.169.254 -j DROP
cd /opt/flypaper || exit 1
git fetch -q origin main && NEW=$(git rev-parse origin/main:bot)
if [ -n "$NEW" ] && [ "$NEW" != "$(cat /var/lib/flypaper.built 2>/dev/null)" ]; then
  git reset -q --hard origin/main && cd bot && docker compose up -d --build && echo "$NEW" > /var/lib/flypaper.built && docker image prune -f >/dev/null
fi
EOF
chmod 755 /usr/local/bin/flypaper-update
printf '[Unit]\nDescription=FLYPAPER update\nAfter=docker.service network-online.target\n[Service]\nType=oneshot\nTimeoutStartSec=3600\nExecStart=/usr/local/bin/flypaper-update\n' > /etc/systemd/system/flypaper.service
printf '[Unit]\nDescription=FLYPAPER update every 3 minutes\n[Timer]\nOnBootSec=20\nOnUnitInactiveSec=180\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/flypaper.timer
systemctl daemon-reload; systemctl enable --now docker flypaper.timer
rm -f /var/lib/cloud/instance/user-data.txt* /var/lib/cloud/instance/scripts/part-001
