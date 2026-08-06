@echo off
setlocal
chcp 65001 >nul
title SurabayaSambat
cd /d "%~dp0"

set "PYTHON_CMD="
if exist ".venv\Scripts\python.exe" set "PYTHON_CMD=.venv\Scripts\python.exe"
if not defined PYTHON_CMD py -3.11 -c "import sys" >nul 2>nul && set "PYTHON_CMD=py -3.11"
if not defined PYTHON_CMD py -3.12 -c "import sys" >nul 2>nul && set "PYTHON_CMD=py -3.12"
if not defined PYTHON_CMD where python >nul 2>nul && set "PYTHON_CMD=python"

if not defined PYTHON_CMD (
  echo ERROR: Python 3.11 atau 3.12 belum ditemukan.
  echo Pasang Python, lalu jalankan file ini kembali.
  pause
  exit /b 1
)

%PYTHON_CMD% scripts\runtime_preflight.py
if errorlevel 1 (
  echo.
  echo SurabayaSambat belum dapat dijalankan. Ikuti pesan di atas.
  pause
  exit /b 1
)

set "SURABAYASAMBAT_OPEN_BROWSER=1"
%PYTHON_CMD% run.py
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo Server berhenti dengan kode %EXIT_CODE%.
  pause
)
exit /b %EXIT_CODE%
