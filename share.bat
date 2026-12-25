@echo off
chcp 65001 >nul
rem 成果展示用：讓同學用手機連進來（說明見 share.py）。先做和 run.bat 一樣的環境檢查，再開放網站。
"%~dp0run.bat" --share
