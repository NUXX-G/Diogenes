@echo off
rem Arranca Diogenes entero: manos, voz, personaje y consola. Abrirlo es aceptar el control del PC.
cd /d "%~dp0"
set DIOGENES_MODE=personal
set PYTHONUTF8=1
if exist .venv314\Scripts\python.exe (.venv314\Scripts\python.exe -m core --todo %*) else (.venv\Scripts\python.exe -m core --todo %*)
pause
