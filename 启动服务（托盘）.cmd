@echo off
rem ---------------------------------------------------------------------------
rem  Tray-mode launcher for the project mid-platform service.
rem
rem  EDITING RULES (see data/_mkcmd.py and deployment doc for full context):
rem    1. Line endings MUST be CRLF.
rem    2. Keep rem comments ASCII-only.
rem  Echo/title lines may contain Chinese: they run after chcp takes effect.
rem ---------------------------------------------------------------------------

chcp 65001 >nul
cd /d "%~dp0"

rem  Check if pythonw.exe exists at the expected location.
set PYTHONW=C:\Users\czhqm\AppData\Local\Programs\Python\Python314\pythonw.exe
if not exist "%PYTHONW%" (
    echo.
    echo ============================================
    echo   找不到 pythonw.exe
    echo   预期路径：%PYTHONW%
    echo
    echo   托盘模式需要 pythonw.exe（无窗口的 Python 解释器）。
    echo   如果 Python 装在别的位置，请编辑这个 .cmd 文件，
    echo   把第 17 行的路径改成你机器上的实际路径。
    echo ============================================
    echo.
    pause
    exit /b 1
)

rem  Launch the tray-mode service in the background. pythonw does not pop a
rem  console window. The service runs until you right-click the tray icon and
rem  choose "Exit", or until the process is killed.
start "" "%PYTHONW%" run_tray.py

rem  Give it a moment to start, then exit this launcher window.
rem  The service is now detached and runs independently.
timeout /t 2 /nobreak >nul

echo.
echo ============================================
echo   服务已在后台启动（托盘模式）
echo
echo   右下角应该能看到托盘图标。
echo   右键图标 -^> 打开，浏览器会跳到服务地址。
echo   右键图标 -^> 退出，服务停止。
echo
echo   日志写在 data\serve.log 里，出问题时去那儿翻。
echo ============================================
echo.
echo 这个窗口可以关掉了。
timeout /t 5 /nobreak >nul
