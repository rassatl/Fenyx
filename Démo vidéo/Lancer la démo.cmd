@echo off
chcp 65001 >nul
title Démonstration Fényx
cd /d "%~dp0"
set "PY="
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY (
  echo.
  echo   Python n'est pas installé, ou sa version est trop ancienne.
  echo   Téléchargez-le sur https://www.python.org/downloads/ et cochez « Add python.exe to PATH ».
  echo   Puis double-cliquez à nouveau sur ce fichier.
  echo.
  pause
  exit /b 1
)
%PY% -c "import pypdf, pypdfium2, PIL, fpdf, segno, pytesseract, numpy" >nul 2>nul
if errorlevel 1 (
  echo.
  echo   Il manque des bibliothèques : double-cliquez d'abord sur « Installer Fényx », dans le dossier du projet.
  echo.
  pause
  exit /b 1
)
%PY% -X utf8 demo.py
pause
