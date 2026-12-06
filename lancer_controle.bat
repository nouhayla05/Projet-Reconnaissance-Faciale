@echo off
cd /d "%~dp0"
"D:\Projet_ML\Projet-Reconnaissance-Faciale\.venv\Scripts\python.exe" app.py
if errorlevel 1 pause