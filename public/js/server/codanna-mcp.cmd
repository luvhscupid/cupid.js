@echo off
rem Windows twin of codanna-mcp. The py launcher first: python can be a Store alias there.
where py >nul 2>nul && (py -3 "%~dp0..\lib\cupid_codanna.py" & exit /b)
python "%~dp0..\lib\cupid_codanna.py"
