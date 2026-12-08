@echo off
cd /d "%~dp0"
if exist inbox\*.pdf (
  python tools\import_pdf.py --inbox || echo import des PDF ignore : pip install -r requirements.txt
)
echo http://localhost:8080
python -m http.server 8080
