@echo off
chcp 65001 >nul
title Demonstration Fenyx
cd /d "%~dp0"
python -X utf8 demo.py
pause
