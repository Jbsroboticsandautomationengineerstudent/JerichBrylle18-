@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 "%~dp0jerichbrylle18.py") || (python "%~dp0jerichbrylle18.py")
