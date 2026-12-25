#!/bin/bash
# 用法：bash run_all.sh <專案根目錄(Windows 路徑)>
S="$(dirname "$0")"; R="$1"; P="$R/.venv/Scripts/python.exe"
# 測試用的是獨立的資料庫 secondhand_market_test（不會動到正式資料）；每次先重建，確保都從同樣的資料開始
if ! PYTHONIOENCODING=utf-8 "$P" "$S/setup_test_db.py" > "$S/last_setup.log" 2>&1; then
  echo "測試資料庫建立失敗："; tail -5 "$S/last_setup.log"; exit 1
fi
total=0; passed=0
for t in register login index detail create csrf upload edit remove search order my_orders procs cancel_confirm review profile favorite messages admin book textbook share; do
  line=$(PYTHONIOENCODING=utf-8 "$P" "$S/test_$t.py" "$R" 2>&1 | tee "$S/last_$t.log" | grep -E "通過$|Traceback" | tail -1)
  printf "%-16s %s\n" "$t" "$line"
  if [[ $line =~ ([0-9]+)/([0-9]+) ]]; then passed=$((passed+BASH_REMATCH[1])); total=$((total+BASH_REMATCH[2])); fi
  grep "❌" "$S/last_$t.log" | sed 's/^/    /'
done
echo "合計 $passed/$total"
grep -nE "or True|else True|if False|check\([^)]*, *True\)" "$S"/test_*.py || echo "無假通過寫法"
