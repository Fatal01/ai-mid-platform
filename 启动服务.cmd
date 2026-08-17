@echo off
rem ---------------------------------------------------------------------------
rem  Launcher for the project mid-platform service.
rem
rem  EDITING RULES (both learned the hard way, see data/_mkcmd.py for details):
rem    1. Line endings MUST be CRLF. A lone LF makes cmd.exe read the whole file
rem       as one line: every rem word becomes a command and nothing starts.
rem    2. Keep rem comments ASCII-only. cmd parses this file before chcp 65001
rem       applies, so Chinese in rem lines is read as GBK and some byte pairs
rem       end the comment early, executing the rest of the line.
rem    echo/title below may contain Chinese: those run after chcp took effect.
rem ---------------------------------------------------------------------------

chcp 65001 >nul
cd /d "%~dp0"
title 项目中台 —— 关掉这个窗口服务就停了

echo ============================================
echo   项目中台
echo   这个窗口要一直开着。最小化，不要关。
echo ============================================
echo.

rem  Tee output to both the window and data\serve.log.
rem
rem  Printing only to the window is not enough: when something breaks, the first
rem  thing people do is close the window and reopen -- which throws away the one
rem  thing that explains the failure. A file survives that.
rem
rem  The log is rewritten each start, not appended: this machine stays up for
rem  months, and an appended log would grow to hundreds of megabytes.
rem  2>&1 folds stderr in so errors sit in time order with normal output;
rem  split across two files you cannot tell which startup step failed.
rem
rem  Windows has no tee, and PowerShell's Tee-Object buffers (nothing shows in
rem  the window for a while, which looks like a hang). Hence tools\tee.py.
if not exist "data" mkdir "data"
python -X utf8 -u run.py 2>&1 | python -X utf8 -u "tools\tee.py" "data\serve.log"

rem  Reaching here means the service exited. Keep the window open so the error
rem  stays readable -- a silent flash-and-close leaves no clue at all.
echo.
echo 服务已停止。上面如果有报错，把它截图发出来（也存在 data\serve.log 里）。
pause
