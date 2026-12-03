#!/usr/bin/env bash
# ---- Vastgoedchecker (zelf-updatend) op macOS/Linux ----
cd "$(dirname "$0")"
BASE=https://raw.githubusercontent.com/Stokkie481/vastgoedchecker/main
echo "=== Vastgoedchecker ===  nieuwste versie ophalen..."
mkdir -p web/static
if curl -fsS "$BASE/web/static/app-online.html?t=$RANDOM" -o web/static/app-online.html.new; then
  mv -f web/static/app-online.html.new web/static/app-online.html; echo "  app-online.html bijgewerkt"
else
  echo "  geen update (offline?) - huidige versie wordt gebruikt"
fi
curl -fsS "$BASE/serve.py?t=$RANDOM" -o serve.py.new && mv -f serve.py.new serve.py || true
echo "Server op http://localhost:8750"
( sleep 1; python3 -m webbrowser "http://localhost:8750" >/dev/null 2>&1 ) &
python3 serve.py 8750
