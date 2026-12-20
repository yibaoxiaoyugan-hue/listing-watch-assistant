@echo off
cd /d "%~dp0"
title ASIN Watch - Keep open
python web.py
if errorlevel 1 pause
