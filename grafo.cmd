@echo off
rem Lanzador de Windows: grafo actualizar | buscar "texto" | verificar | ...
set "AQUI=%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (python "%AQUI%tools\grafo.py" %*) else (py -3 "%AQUI%tools\grafo.py" %*)
exit /b %errorlevel%
