@echo off
chcp 65001 >nul
rem Собирает один файл SekiroFpsUnlock.exe (папка dist). Нужен установленный Python.
py -3 -m pip install pyinstaller
py -3 -m PyInstaller --onefile --noconsole --uac-admin --name SekiroFpsUnlock "%~dp0sekiro_fps_unlock.py"
echo.
echo Готово: dist\SekiroFpsUnlock.exe
pause
