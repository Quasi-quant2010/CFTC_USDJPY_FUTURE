#!/usr/bin/env bash
set -euo pipefail

VENV_DIR=".venv"
REQ_FILE="requirements.txt"

## requirements.txt がカレントディレクトリにない場合は自動生成
#if [ ! -f "$REQ_FILE" ]; then
#  cat << 'EOF' > "$REQ_FILE"
#numpy
#pandas
#matplotlib
#japanize-matplotlib
#playwright
#setuptools
#EOF
#  echo "Created $REQ_FILE"
#fi

# 1. 仮想環境の作成と有効化
echo "Creating virtual environment in $VENV_DIR..."
python3 -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

# 2. pip と setuptools を先に導入（japanize-matplotlib ビルド時の distutils エラー回避）
echo "Upgrading pip and installing setuptools..."
pip install --upgrade pip setuptools wheel

# 3. 依存パッケージのインストール
echo "Installing packages from $REQ_FILE..."
pip install --no-build-isolation -r "$REQ_FILE"

## 4. Playwright 用 Chromium ブラウザの導入
#echo "Installing Playwright Chromium..."
#playwright install chromium

echo ""
echo "Setup complete! Activate the virtual environment with:"
echo "  source $VENV_DIR/bin/activate"
