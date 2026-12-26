@echo off
rem Windows picks this one when it starts the code finder. Everything else uses the bash script beside it.
where py >nul 2>nul
if errorlevel 1 (python "%~dp0..\lib\cupid.py" %*) else (py -3 "%~dp0..\lib\cupid.py" %*)
