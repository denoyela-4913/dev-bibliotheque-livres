#!/usr/bin/env sh
# Importe les PDF déposés dans inbox/ (si pdfplumber est installé), puis lance un petit serveur sur http://localhost:8080
cd "$(dirname "$0")"
if ls inbox/*.pdf >/dev/null 2>&1; then
  python3 tools/import_pdf.py --inbox || echo "(import des PDF ignoré : pip install -r requirements.txt)"
fi
echo "→ http://localhost:8080" && python3 -m http.server 8080
