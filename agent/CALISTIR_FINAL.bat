@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
python --version >nul 2>&1 || set PY=py
echo === API anahtari ===
echo Anahtari yapistir (sag tik VEYA Ctrl+V) ve Enter a bas:
set /p GEMINI_API_KEY=^> 
if "%GEMINI_API_KEY%"=="" (echo Anahtar bos geldi, pencereyi kapatip tekrar dene. & pause & exit /b)
cls
echo === 1/3 Calisan model araniyor ===
%PY% model_sec.py
if errorlevel 1 (echo Uygun model bulunamadi. Ekran goruntusunu Claude a gonder. & pause & exit /b)
echo.
echo === 2/3 Veritabani olusturuluyor ===
%PY% db_setup.py
echo.
echo === 3/3 Testler: baseline + agent + agent_reflect, 20 senaryo x 3 tekrar (~45-60 dk). Bilgisayari kapatma. ===
%PY% run_tests.py
echo.
echo Bitti. Claude a "final testler bitti" yazman yeterli.
pause
