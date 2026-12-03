@echo off
chcp 65001 >nul
title Installer Fényx
cd /d "%~dp0"
if not exist expert.py (
  echo.
  echo   Les fichiers du projet sont introuvables. Si vous avez téléchargé un ZIP, extrayez-le d'abord en entier.
  echo.
  pause
  exit /b 1
)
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
echo.
echo   Installation des bibliothèques. La première fois, cela peut prendre quelques minutes.
echo.
%PY% -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo   Les bibliothèques n'ont pas pu être installées. Vérifiez la connexion à Internet, puis réessayez.
  echo.
  pause
  exit /b 1
)
echo.
%PY% -X utf8 telecharger_factures.py --raccourci && %PY% -X utf8 expert.py --raccourci
if errorlevel 1 (
  echo.
  echo   Les icônes n'ont pas pu être créées. Vous pouvez ouvrir les outils avec les commandes du README.
  echo.
  pause
  exit /b 1
)
%PY% -c "import sys, ia_documents; sys.exit(not ia_documents.ocr_disponible())" >nul 2>nul
if errorlevel 1 (
  echo.
  echo   Facultatif : installez Tesseract pour lire les photos et les scans. Le lien est dans le README.
)
echo.
echo   C'est prêt. Les icônes « Mes factures » et « Espace expert » sont sur votre Bureau.
echo.
pause
