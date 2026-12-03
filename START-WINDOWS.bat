@echo off
REM ---- Vastgoedchecker (zelf-updatend) ----
cd /d "%~dp0"
echo.
echo === Vastgoedchecker ===
echo Nieuwste versie ophalen (wordt overgeslagen als je offline bent)...
if not exist "web\static" mkdir "web\static"
set "BASE=https://raw.githubusercontent.com/Stokkie481/vastgoedchecker/main"
powershell -NoProfile -Command "try{[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing ('%BASE%/web/static/app-online.html?t='+(Get-Random)) -OutFile 'web\static\app-online.html.new'; Move-Item -Force 'web\static\app-online.html.new' 'web\static\app-online.html'; Write-Host '  app-online.html bijgewerkt'}catch{Write-Host '  geen update (offline?) - huidige versie wordt gebruikt'}"
powershell -NoProfile -Command "try{Invoke-WebRequest -UseBasicParsing ('%BASE%/serve.py?t='+(Get-Random)) -OutFile 'serve.py.new'; Move-Item -Force 'serve.py.new' 'serve.py'; Write-Host '  serve.py bijgewerkt'}catch{}"
echo.
echo Server start op http://localhost:8750  (dit venster open laten)
start "" http://localhost:8750
py serve.py 8750 || python serve.py 8750
echo.
echo (Server gestopt. Dit venster mag dicht.)
pause
