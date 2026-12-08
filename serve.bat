@echo off
cd /d "%~dp0"
if exist inbox\*.pdf (
  python tools\import_pdf.py --inbox || echo import des PDF ignore : pip install -r requirements.txt
)
python tools\serve.py 8080
