@echo off
REM Mantem o loop_live.py no ar: se cair, espera 30 s e sobe de novo.
REM Agende este .bat no Agendador de Tarefas "Ao iniciar o sistema".
cd /d "%~dp0"
set PY=C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=py -3.12
:loop
echo [%date% %time%] iniciando loop_live.py >> restarts.txt
%PY% loop_live.py
echo [%date% %time%] loop_live.py terminou (codigo %errorlevel%) >> restarts.txt
timeout /t 30 /nobreak > nul
goto loop
