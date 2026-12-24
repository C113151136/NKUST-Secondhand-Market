@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 找 Python 3：先試 py 啟動器，再試 python
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
    python -c "import sys; sys.exit(sys.version_info[0] != 3)" >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [錯誤] 這台電腦找不到 Python 3。
    echo         請到 https://www.python.org/downloads/ 下載安裝後，再執行這個檔案。
    pause
    exit /b 1
)

rem 故意失敗的 goto 會結束批次模式，但同一行後面的指令照常執行，
rem 這樣按 Ctrl+C 就直接結束，不會再問「要終止批次工作嗎 (Y/N)?」。
rem 只有出錯時視窗才會停住。
goto #end_batch_mode# 2>nul || title 高科大二手市集 & %PY% setup_and_run.py %* || (pause & cmd /c exit 1)
