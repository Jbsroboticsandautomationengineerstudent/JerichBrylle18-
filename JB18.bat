@echo off
rem JerichBrylle 18 launcher for chess GUIs (point the GUI at this file)
cd /d "%~dp0"
where py >nul 2>nul && (py -3 "%~dp0jerichbrylle18.py") || (python "%~dp0jerichbrylle18.py")
