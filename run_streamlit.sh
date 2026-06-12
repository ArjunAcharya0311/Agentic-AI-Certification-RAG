#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$ROOT_DIR/dw_copilot"
PYTHON_EXE="$ROOT_DIR/.venv/Scripts/python.exe"
URL="http://localhost:8501"
LOG_FILE="$ROOT_DIR/streamlit.log"

if [[ ! -x "$PYTHON_EXE" ]]; then
  echo "Virtual environment Python not found at: $PYTHON_EXE"
  read -r -p "Press Enter to close..."
  exit 1
fi

if [[ ! -f "$APP_DIR/app.py" ]]; then
  echo "Streamlit app not found at: $APP_DIR/app.py"
  read -r -p "Press Enter to close..."
  exit 1
fi

if ! curl --silent --fail "$URL" >/dev/null 2>&1; then
  cd "$APP_DIR"
  nohup "$PYTHON_EXE" -m streamlit run app.py \
    --server.port 8501 \
    --server.headless true \
    > "$LOG_FILE" 2>&1 &
fi

for _ in {1..30}; do
  if curl --silent --fail "$URL" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if command -v powershell.exe >/dev/null 2>&1; then
  powershell.exe -NoProfile -Command "Start-Process '$URL'" >/dev/null 2>&1
elif command -v cmd.exe >/dev/null 2>&1; then
  cmd.exe /c start "" "$URL" >/dev/null 2>&1
else
  echo "Open this URL in your browser: $URL"
fi

echo "DW Copilot is running at $URL"
echo "Logs: $LOG_FILE"
