@echo off
chcp 65001 >nul
setlocal
set "DEST=%LOCALAPPDATA%\SekiroFpsUnlock"

set "PY="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Python не найден, ставлю через winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo.
  echo Готово. Закрой это окно и запусти install.bat ещё раз.
  pause
  exit /b
)

for /f "delims=" %%i in ('%PY% -c "import sys;print(sys.exec_prefix)"') do set "PREFIX=%%i"
set "PYW=%PREFIX%\pythonw.exe"
if not exist "%PYW%" set "PYW=%PREFIX%\python.exe"
echo Python: %PYW%

if not exist "%DEST%" mkdir "%DEST%"
copy /y "%~dp0sekiro_fps_unlock.py" "%DEST%\" >nul
if errorlevel 1 (
  echo Не удалось скопировать sekiro_fps_unlock.py. Он лежит рядом с install.bat?
  pause
  exit /b
)

rem --- ярлык через временный VBS-файл (путь к рабочему столу берётся у системы)
set "VBS=%TEMP%\mk_sekiro_lnk.vbs"
> "%VBS%" echo Set sh = CreateObject("WScript.Shell")
>> "%VBS%" echo desk = sh.SpecialFolders("Desktop")
>> "%VBS%" echo Set l = sh.CreateShortcut(desk ^& "\Sekiro FPS Unlock.lnk")
>> "%VBS%" echo l.TargetPath = "%PYW%"
>> "%VBS%" echo l.Arguments = Chr(34) ^& "%DEST%\sekiro_fps_unlock.py" ^& Chr(34)
>> "%VBS%" echo l.WorkingDirectory = "%DEST%"
>> "%VBS%" echo l.Save
>> "%VBS%" echo WScript.Echo desk
for /f "delims=" %%d in ('cscript //nologo "%VBS%"') do set "DESK=%%d"
del "%VBS%" >nul 2>nul

echo.
if exist "%DESK%\Sekiro FPS Unlock.lnk" (
  echo Готово! Ярлык создан: %DESK%\Sekiro FPS Unlock.lnk
) else (
  echo Ярлык создать не удалось. Запускай вручную:
  echo "%PYW%" "%DEST%\sekiro_fps_unlock.py"
)
start "" "%PYW%" "%DEST%\sekiro_fps_unlock.py"
echo.
pause
