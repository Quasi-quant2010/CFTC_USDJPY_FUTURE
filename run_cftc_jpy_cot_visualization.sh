#!/usr/bin/env bash
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_FILE="${SCRIPT_DIR}/config.yaml"
VENV_DIR="${SCRIPT_DIR}/.venv"
PYTHON_BIN="${VENV_DIR}/bin/python"
COMMON_SCRIPT="${SCRIPT_DIR}/common.py"
MAIL_SCRIPT="${SCRIPT_DIR}/send_gmail.py"
UPLOAD_SCRIPT="${SCRIPT_DIR}/upload_to_drive.py"

if [[ ! -f "${CONFIG_FILE}" ]]; then
  echo "[ERROR] config.yaml が見つかりません: ${CONFIG_FILE}" >&2
  exit 1
fi
if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "[ERROR] 仮想環境の Python が見つかりません: ${PYTHON_BIN}" >&2
  exit 1
fi

# config.yaml からパラメータ読み込み（インライン Python 不使用）
JOB_NAME="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get job_name)"
KERNEL_NAME="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get kernel_name)"
NOTEBOOK_NAME="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get notebook_name)"
OUTPUT_DRIVE_PATH="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get output_drive_path)"
EXEC_TIMEOUT_SEC="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get exec_timeout_sec)"
TZ_VALUE="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get timezone)"
LOCK_FILE="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get lock_file)"
LOG_FILENAME="$("${PYTHON_BIN}" "${COMMON_SCRIPT}" --config "${CONFIG_FILE}" --get log_filename)"

# ランタイム引数 / 環境変数（ハードコード禁止項目）
RECIPIENT_EMAIL="${1:-${RECIPIENT_EMAIL:-}}"
GCP_PROJECT_NUMBER="${2:-${GCP_PROJECT_NUMBER:-}}"
WIF_CONFIG_PATH="${3:-${WIF_CONFIG_PATH:-${GOOGLE_APPLICATION_CREDENTIALS:-}}}"

if [[ -z "${RECIPIENT_EMAIL}" || -z "${GCP_PROJECT_NUMBER}" || -z "${WIF_CONFIG_PATH}" ]]; then
  echo "Usage: $0 [recipient_email] [gcp_project_number] [wif_config_path]" >&2
  echo "  または環境変数 RECIPIENT_EMAIL / GCP_PROJECT_NUMBER / WIF_CONFIG_PATH を設定してください。" >&2
  exit 1
fi

export TZ="${TZ_VALUE}"
export RECIPIENT_EMAIL
export GCP_PROJECT_NUMBER
export WIF_CONFIG_PATH
export GOOGLE_APPLICATION_CREDENTIALS="${WIF_CONFIG_PATH}"

INPUT_NB="${SCRIPT_DIR}/${NOTEBOOK_NAME}.ipynb"
OUTPUT_NB="${SCRIPT_DIR}/${NOTEBOOK_NAME}.nbconvert.ipynb"
LOG_FILE="${SCRIPT_DIR}/${LOG_FILENAME}"

# 多重起動防止
exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] [WARN] 既に別プロセスが実行中のためスキップします。"
  exit 0
fi

cd "${SCRIPT_DIR}"
TS="$(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "[${TS}] Starting notebook execution: ${INPUT_NB} (kernel=${KERNEL_NAME})"

rm -f "${OUTPUT_NB}"

# 1. Notebook 実行（終了コード捕捉のため一時的に set +e）
set +e
"${VENV_DIR}/bin/jupyter" nbconvert \
  --to notebook \
  --execute \
  --ExecutePreprocessor.kernel_name="${KERNEL_NAME}" \
  --ExecutePreprocessor.timeout="${EXEC_TIMEOUT_SEC}" \
  "${INPUT_NB}"
NB_EXIT_CODE=$?
set -e

END_TS="$(date '+%Y-%m-%d %H:%M:%S %Z')"

if [[ ${NB_EXIT_CODE} -eq 0 && -f "${OUTPUT_NB}" ]]; then
  # 2. 正常完了通知メール送信（添付なし）
  echo "[${END_TS}] Notebook executed successfully. Sending status email to ${RECIPIENT_EMAIL}..."
  "${PYTHON_BIN}" "${MAIL_SCRIPT}" \
    --config "${CONFIG_FILE}" \
    --to "${RECIPIENT_EMAIL}" \
    --subject "[Auto] ${JOB_NAME} 実行完了 ($(date '+%Y/%m/%d'))" \
    --body "Raspberry Pi での Notebook 実行が正常に完了しました。
開始時刻: ${TS}
完了時刻: ${END_TS}
保存先: ${OUTPUT_DRIVE_PATH}"

  # 3. 正常終了時のみ Google Drive へ上書き保存
  echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] Uploading output notebook to Google Drive..."
  set +e
  "${PYTHON_BIN}" "${UPLOAD_SCRIPT}" \
    --config "${CONFIG_FILE}" \
    --local-file "${OUTPUT_NB}" \
    --output-path "${OUTPUT_DRIVE_PATH}"
  UPLOAD_EXIT_CODE=$?
  set -e

  if [[ ${UPLOAD_EXIT_CODE} -eq 0 ]]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] Completed successfully."
  else
    echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] [ERROR] Google Drive へのアップロードに失敗しました (exit code: ${UPLOAD_EXIT_CODE})。"
    "${PYTHON_BIN}" "${MAIL_SCRIPT}" \
      --config "${CONFIG_FILE}" \
      --to "${RECIPIENT_EMAIL}" \
      --subject "[Error] ${JOB_NAME} Google Drive 保存失敗 ($(date '+%Y/%m/%d'))" \
      --body "Notebook の実行は完了しましたが、Google Drive への保存に失敗しました。
完了時刻: ${END_TS}
exit code: ${UPLOAD_EXIT_CODE}
詳細は ${LOG_FILE} を確認してください。" || true
    exit "${UPLOAD_EXIT_CODE}"
  fi
else
  # 異常終了時は Drive 保存をスキップしてエラーメールのみ送信
  echo "[${END_TS}] [ERROR] Notebook execution failed (exit code: ${NB_EXIT_CODE})."
  "${PYTHON_BIN}" "${MAIL_SCRIPT}" \
    --config "${CONFIG_FILE}" \
    --to "${RECIPIENT_EMAIL}" \
    --subject "[Error] ${JOB_NAME} 実行失敗 ($(date '+%Y/%m/%d'))" \
    --body "定期実行中に Notebook の実行が異常終了しました（Google Drive への保存はスキップしました）。
開始時刻: ${TS}
終了時刻: ${END_TS}
exit code: ${NB_EXIT_CODE}
詳細は ${LOG_FILE} を確認してください。" || true

  if [[ ${NB_EXIT_CODE} -ne 0 ]]; then
    exit "${NB_EXIT_CODE}"
  fi
  exit 1
fi
