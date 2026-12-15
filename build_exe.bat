@echo off
REM Gera dist\conciliador.exe (janela) e dist\conciliador-cli.exe (console). Rode no Windows.
REM Python: o CI testa e builda com 3.12 (versao garantida); outras versoes nao sao verificadas.
REM Fonte unica do build: conciliador.spec e conciliador-cli.spec (os mesmos usados no CI).
REM Dependencias vem dos lockfiles com hash (requirements-dev.txt); para atualizar, veja requirements-dev.in.
python -m pip install --require-hashes -r requirements-dev.txt || exit /b 1
python -m pytest -q tests || exit /b 1
python -m PyInstaller --noconfirm --clean conciliador-cli.spec || exit /b 1
python -m PyInstaller --noconfirm conciliador.spec || exit /b 1
copy /Y config.exemplo.json dist\config.exemplo.json
echo.
echo Pronto: dist\conciliador.exe (janela) e dist\conciliador-cli.exe (console)
