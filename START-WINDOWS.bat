@echo off
REM ---- Vastgoedchecker (zelf-updatend) ----
cd /d "%~dp0"
echo.
echo === Vastgoedchecker ===
echo Nieuwste versie ophalen van GitHub...
if not exist "web\static" mkdir "web\static"
set "BASE=https://raw.githubusercontent.com/Stokkie481/vastgoedchecker/main"
powershell -NoProfile -Command "try{[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing ('%BASE%/web/static/app-online.html?t='+(Get-Random)) -OutFile 'web\static\app-online.html.new'; Move-Item -Force 'web\static\app-online.html.new' 'web\static\app-online.html'; Write-Host '  app-online.html gedownload'}catch{Write-Host ('  DOWNLOAD MISLUKT: '+$_.Exception.Message) -ForegroundColor Red; Write-Host '  -> oude versie wordt gebruikt (check internet/proxy)'}"
powershell -NoProfile -Command "try{[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing ('%BASE%/serve.py?t='+(Get-Random)) -OutFile 'serve.py.new'; Move-Item -Force 'serve.py.new' 'serve.py'; Write-Host '  serve.py gedownload'}catch{Write-Host ('  SERVE.PY DOWNLOAD MISLUKT: '+$_.Exception.Message) -ForegroundColor Red; Write-Host '  -> oude serve.py wordt gebruikt (AI-samenvatting werkt dan niet)'}"
REM --- inhoud-check: zit de nieuwe code (Gebied-kiezer) erin? ---
findstr /C:"f-prov" "web\static\app-online.html" >nul 2>&1
if errorlevel 1 (
  echo   LET OP: dit is nog de OUDE versie zonder Gebied-kiezer.
) else (
  echo   OK: nieuwe webpagina geladen ^(met Gebied-kiezer^).
)
REM --- inhoud-check: kent serve.py de AI-samenvatting? ---
findstr /C:"api/samenvatting" "serve.py" >nul 2>&1
if errorlevel 1 (
  echo   LET OP: serve.py is nog de OUDE versie - de AI-knop zal niet werken. Check internet/proxy.
) else (
  echo   OK: serve.py ondersteunt de AI-samenvatting.
)
echo.
echo Server start op http://localhost:8750  (dit venster open laten)
echo Tip: druk in de browser Ctrl+F5 voor een harde ververs.
start "" http://localhost:8750
py serve.py 8750 || python serve.py 8750
echo.
echo (Server gestopt. Dit venster mag dicht.)
pause
