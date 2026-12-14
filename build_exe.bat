@echo off
REM Gera dist\conciliador.exe (rode no Windows, com Python 3.10+ instalado)
python -m pip install -r requirements-dev.txt || exit /b 1
python -m pytest -q tests || exit /b 1
python -m PyInstaller --noconfirm --clean --onefile --console --name conciliador ^
  --collect-all pdfplumber --collect-all pdfminer --collect-all pypdfium2 ^
  --add-data "conciliador/assets;conciliador/assets" ^
  run_conciliador.py || exit /b 1
copy /Y config.exemplo.json dist\config.exemplo.json
echo.
echo Pronto: dist\conciliador.exe
