#!/bin/sh
# FLYPAPER's container: the schema, the brain's wiring, the wallet-skill table (checked against its pinned hash), the arena.
set -e
cd /app
until pg_isready -d "$DATABASE_URL" >/dev/null 2>&1; do sleep 2; done
fly-trader init-db
mkdir -p data/brain/connectome data/corpus/wallet_skill
cp -n models/connectome/* data/brain/connectome/ 2>/dev/null || true
cp -n models/wallet_skill/*.json data/corpus/wallet_skill/ 2>/dev/null || true
T=$(cat models/wallet_skill/TABLE); WANT=$(cat models/wallet_skill/TABLE.sha256)
if [ ! -e "data/corpus/wallet_skill/$T" ]; then
  if curl -fsSL --retry 5 -o "data/corpus/wallet_skill/$T.part" "https://huggingface.co/bryceweiner/fly-trader/resolve/main/models/wallet_skill/$T" \
     && [ "$(sha256sum "data/corpus/wallet_skill/$T.part" | cut -d' ' -f1)" = "$WANT" ]; then
    mv "data/corpus/wallet_skill/$T.part" "data/corpus/wallet_skill/$T"
  else
    rm -f "data/corpus/wallet_skill/$T.part"; echo "arena: the wallet-skill table did not match; its inputs read as zero"
  fi
fi
exec python -m fly_trader.arena
