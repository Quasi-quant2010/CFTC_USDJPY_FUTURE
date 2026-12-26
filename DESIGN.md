# Raspberry Pi 定期実行バッチ 要件定義書（Jupyter Notebook 実行・Gmail 通知・Google Drive 保存）

本ドキュメントは、`nikkei_stock-price-prediction_by-option.ipynb` の定期バッチ化で確立した構成・制約・運用ルールを抽象化した汎用要件定義書です。`<project_name>` 直下の **`config.yaml`** にパラメータを記述するだけで、他 Notebook の実装・コード生成・運用にそのまま転用できます。

## 1. 目的と全体構成

Raspberry Pi 上で指定の Jupyter Notebook（`.ipynb`）を `cron` からヘッドレス定期実行し、**実行結果の成否を Gmail で通知**したうえで、**正常終了時のみ実行済み Notebook を Google Drive の指定パスへ上書き保存**する。

### 処理フロー（厳密な実行順序）

1. **設定読み込み:** `<project_name>/config.yaml` および環境変数からパラメータを読み込む。
2. **多重起動チェック:** ロックファイル（`flock`）で重複実行を防止する。
3. **事前清掃:** 前回のローカル出力ファイル（`OUTPUT_NB`）を削除する。
4. **Notebook 実行:** 仮想環境内の `jupyter nbconvert --execute` を CLI で実行する。
5. **成否判定と分岐:** 終了コードが `0` かつ `OUTPUT_NB` が生成されている場合のみ正常系へ進む。
   * **正常系:**
     1. Gmail API で「正常完了」通知を送信する（添付ファイルなし）。
     2. Google Drive API で `OUTPUT_NB` を指定パスへ上書き保存する。
     3. 万一 Drive 保存に失敗した場合はログ出力のうえ「Google Drive 保存失敗」メールを送信し、非ゼロ終了する。
   * **異常系:**
     1. Google Drive への保存処理をスキップする（前回正常ファイルの破損・上書き防止）。
     2. Gmail API で「実行失敗」通知を送信し、非ゼロ終了する。

### フォルダ構成とコード構成

プロジェクトディレクトリ（`${HOME}/projects/<project_name>/`）内の標準レイアウトは以下の通りとする。認証情報（WIF 設定ファイル）はプロジェクト外（`${HOME}/.config/gcp-wif/`）に配置し、プロジェクト内のコード・ログと明確に分離する。また、バッチ固有のパラメータ定義を集約する **`config.yaml`** をプロジェクト直下に配置する。

```text
${HOME}/
├── .config/
│   └── gcp-wif/
│       └── wif-cred-config.json           # GCP WIF 認証設定ファイル（外部配置）
└── projects/
    └── <project_name>/                    # 例: stock_option
        ├── .venv/                         # 専用 Python 仮想環境（ipykernel 登録済み）
        │   └── bin/
        │       ├── python
        │       └── jupyter
        ├── config.yaml                    # パラメータ定義ファイル（各スクリプトが参照）
        ├── test/                          # 疎通テスト用ディレクトリ
        │   └── test_connectivity.py       # WIF 認証・Google Drive・Gmail 疎通テスト CLI
        ├── <job_name>.ipynb               # 実行対象 Notebook（NOTEBOOK_NAME = JOB_NAME）
        ├── <job_name>.nbconvert.ipynb     # 実行済み出力（実行ごとに削除・再生成）
        ├── run_<job_name>.sh              # オーケストレータ（多重起動防止・実行・分岐）
        ├── send_gmail.py                  # Gmail API 通知 CLI（共通流用可）
        ├── upload_to_drive.py             # Google Drive 上書き保存 CLI（共通流用可）
        └── cron_<job_name>.log            # cron 実行ログ（標準出力・標準エラー出力の追記先）
```

**コード構成の原則（呼び出し関係）:**

```text
cron（環境変数を注入: GCP_PROJECT_NUMBER, WIF_CONFIG_PATH, CRON_TZ）
  └── run_<job_name>.sh <recipient_email> [gcp_project_number]
        ├── [0] config.yaml からジョブ・パス・タイムアウト等のパラメータを読み込み
        ├── [1] GCP_PROJECT_NUMBER をもとに SECRET_NAME を動的生成
        │       例: SECRET_NAME="projects/${GCP_PROJECT_NUMBER}/secrets/${SECRET_ID}/versions/latest"
        ├── [2] flock (/tmp/run_<job_name>.lock) による多重起動チェック
        ├── [3] .venv/bin/jupyter nbconvert --execute --ExecutePreprocessor.kernel_name=<project_name> <job_name>.ipynb
        ├── [4] .venv/bin/python send_gmail.py --config config.yaml --to <recipient_email> ...
        └── [5] .venv/bin/python upload_to_drive.py --config config.yaml --local-file ... --output-path ...

[事前検証 / 手動実行]
.venv/bin/python test/test_connectivity.py --config config.yaml --to <recipient_email> [--drive-path <path>]
  └── config.yaml および環境変数（GCP_PROJECT_NUMBER, WIF_CONFIG_PATH）で WIF 認証および SECRET_NAME 生成を行い、
      Secret Manager 取得・Google Drive 疎通・Gmail 疎通を検証する
```

* シェルスクリプト（`.sh`）が全体の制御フローとログ出力を担当し、外部 API 通信（Gmail / Google Drive）は独立した Python スクリプト（`.py`）に委譲する。
* **各スクリプト（`.sh` / `.py`）は、`config.yaml` からパラメータ定義を読み込む。**
* 機密・環境依存情報（`GCP_PROJECT_NUMBER`・`WIF_CONFIG_PATH`・`RECIPIENT_EMAIL`）は `config.yaml` にもハードコードせず、`cron` の環境変数や実行時引数から注入する。
* `send_gmail.py`・`upload_to_drive.py`・`test/test_connectivity.py` は環境固有値を持たない汎用 CLI として実装し、他バッチでもそのまま流用する。

## 2. 実行環境・前提条件

| 項目 | 要件 |
| :--- | :--- |
| **実行ホスト** | ヘッドレス稼働の Raspberry Pi（Debian GNU/Linux 系 OS） |
| **Python 実行環境** | プロジェクトごとの仮想環境（`.venv`、Python 3.13 等） |
| **Jupyter カーネル** | 対象 `.venv` の Python を指す専用カーネル（`PROJECT_NAME` と同名）を事前登録済みであること |
| **Google Cloud 認証** | X.509 証明書ベースの Workload Identity Federation（WIF）構成ファイル（`wif-cred-config.json`）が配置済みであること |
| **OAuth 認証情報** | GCP Secret Manager 上に、`gmail.send` および Google Drive 操作に必要なスコープを持つ OAuth トークン JSON が格納済みであること |
| **Google Drive フォルダ** | 保存先フォルダ階層が Google Drive 上に事前作成済みであること（本要件では自動作成しない） |
| **必須 Python ライブラリ** | `jupyter`, `nbconvert`, `ipykernel`, `PyYAML`, `google-api-python-client`, `google-auth`, `google-cloud-secret-manager`（＋ Notebook 本体の依存パッケージ） |

## 3. パラメータ定義（`config.yaml` と環境変数・引数）

コード内への環境固有値・個人情報・GCP リソース識別子のハードコードを排除するため、パラメータは **「`config.yaml` で管理する項目」** と **「実行時に環境変数／引数で注入する項目」** に分けて管理する。

### 3.1 `config.yaml` の構成例（`<project_name>/config.yaml`）

```yaml
job_name: cdf-timeseries
project_name: stock_option
exec_timeout_sec: 600
output_drive_path: /content/gdrive/MyDrive/相場/レポート/cdf-timeseries.nbconvert.ipynb
secret_id: workspace-oauth-token
lock_file: /tmp/run_cdf_job.lock
```

### 3.2 パラメータ一覧

| パラメータ名 | 必須 | 説明 | 渡し方 / 定義場所 | 本スレッドでの適用例（`cdf-timeseries`） |
| :--- | :--- | :--- | :--- | :--- |
| `JOB_NAME` | ○ | ジョブ識別名（Notebook ベース名・メール件名・ログ・ロック名に使用） | `config.yaml`（`job_name`） | `cdf-timeseries` |
| `PROJECT_NAME` | ○ | プロジェクトのディレクトリ名（`<project_name>`）および Jupyter カーネル名 | `config.yaml`（`project_name`） | `stock_option` |
| `PROJECT_DIR` | ○ | プロジェクト配置ディレクトリ（`$HOME` 起点） | `PROJECT_NAME` から動的導出（`${HOME}/projects/${PROJECT_NAME}`） | `${HOME}/projects/stock_option` |
| `VENV_DIR` | ○ | 仮想環境ディレクトリ | `PROJECT_DIR` から動的導出（`${PROJECT_DIR}/.venv`） | `${PROJECT_DIR}/.venv` |
| `KERNEL_NAME` | ○ | `nbconvert` に指定する専用 Jupyter カーネル名（**`PROJECT_NAME` と同じ**） | `PROJECT_NAME` から動的導出 | `stock_option` |
| `NOTEBOOK_NAME` | ○ | 実行対象 Notebook の拡張子なしベース名（**`JOB_NAME` と同じ**） | `JOB_NAME` から動的導出 | `cdf-timeseries` |
| `INPUT_NB` | ○ | 実行対象の Notebook パス | `${PROJECT_DIR}/${NOTEBOOK_NAME}.ipynb` | `${PROJECT_DIR}/nikkei_stock-price-prediction_by-option.ipynb` |
| `OUTPUT_NB` | ○ | `nbconvert` が出力する実行済み Notebook パス | `${PROJECT_DIR}/${NOTEBOOK_NAME}.nbconvert.ipynb` | `${PROJECT_DIR}/cdf-timeseries.nbconvert.ipynb` |
| `OUTPUT_DRIVE_PATH` | ○ | Google Drive 保存先パス（Colab 表記または相対表記） | `config.yaml`（`output_drive_path`） | `/content/gdrive/MyDrive/相場/レポート/cdf-timeseries.nbconvert.ipynb` |
| `EXEC_TIMEOUT_SEC` | ○ | Notebook 実行のタイムアウト秒数 | `config.yaml`（`exec_timeout_sec`） | `600` |
| `SECRET_ID` | ○ | Secret Manager のシークレット名 | `config.yaml`（`secret_id`）または環境変数 | `workspace-oauth-token` |
| `LOCK_FILE` | ○ | 多重起動防止用ロックファイル | `config.yaml`（`lock_file`） | `/tmp/run_cdf_job.lock` |
| `LOG_FILE` | ○ | 実行ログ出力先 | `${PROJECT_DIR}/cron_${JOB_NAME}.log` | `${PROJECT_DIR}/cron_cdf.log` |
| `RECIPIENT_EMAIL` | ○ | 通知先メールアドレス（**ハードコード禁止**） | `.sh` 第1引数 `$1`（未指定時は環境変数）→ `--to` | （実行時に引数渡し。例：`nakai.t.ab@gmail.com`） |
| `WIF_CONFIG_PATH` | ○ | WIF 認証設定 JSON のパス（**ハードコード禁止**） | `cron` 環境変数 → `.sh`（`GOOGLE_APPLICATION_CREDENTIALS` に展開）→ `.py` | `${HOME}/.config/gcp-wif/wif-cred-config.json` |
| `GCP_PROJECT_NUMBER` | ○ | Secret Manager をホストする GCP プロジェクト番号（**ハードコード禁止**） | `cron` 実行時に環境変数（または引数 `$2`）として受け渡し → `.py`（`os.environ` で参照） | `433090176470` |
| `SECRET_NAME` | ○ | OAuth トークンを参照する Secret Manager リソース識別子※（**直書き禁止・動的生成**） | `GCP_PROJECT_NUMBER` と `SECRET_ID` を用いて実行時に動的生成 | `f"projects/{GCP_PROJECT_NUMBER}/secrets/{SECRET_ID}/versions/latest"` |
| `CRON_SCHEDULE` | ○ | 定期実行スケジュール（`CRON_TZ=Asia/Tokyo`） | `crontab` | `0 17 * * 1-5`（平日 17:00 JST） |

※ `SECRET_NAME` はローカルや Google Drive 上のフォルダパスではなく、GCP Secret Manager から OAuth 認証情報 JSON を取得するための API 上の識別子。**`SECRET_NAME` 自体は `config.yaml`・`cron`・コードのいずれにも直書きせず、`GCP_PROJECT_NUMBER` 変数を受け取って動的に組み立てる。**

```python
# *.py における config.yaml 読み込みと SECRET_NAME 動的生成のイメージ
import os
from pathlib import Path
import yaml

config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
gcp_project_number = os.environ["GCP_PROJECT_NUMBER"]
secret_id = os.environ.get("SECRET_ID", config.get("secret_id", "workspace-oauth-token"))
secret_name = f"projects/{gcp_project_number}/secrets/{secret_id}/versions/latest"
```

## 4. ファイル構成と責務分離

シェルスクリプト内に Python コードをインライン記述せず、**設定（`.yaml`）・オーケストレーション（`.sh`）・外部 API 呼び出し（`.py`）を明確に分離**する。

| ファイル | 転用時の扱い | 役割 |
| :--- | :--- | :--- |
| `config.yaml` | ジョブごとに作成 | パラメータ定義を集約する YAML ファイル（機密情報・個人情報は含めない） |
| `run_<job_name>.sh` | ジョブごとに作成 | `config.yaml` 読み込み、環境変数設定、多重起動防止、Notebook 実行、成否分岐、`.py` 呼び出し、ログ出力 |
| `send_gmail.py` | **共通流用可** | `config.yaml` + 環境変数で WIF + Secret Manager 認証を行う Gmail API 送信 CLI（`--config`, `--to`, `--subject`, `--body`, 任意の `--attach`） |
| `upload_to_drive.py` | **共通流用可** | `config.yaml` + 環境変数で WIF + Secret Manager 認証を行う Google Drive 上書き保存 CLI（`--config`, `--local-file`, `--output-path`） |
| `test/test_connectivity.py` | **共通流用可** | `config.yaml` + 環境変数で WIF 認証設定の妥当性および Google Drive・Gmail への疎通を単体検証するテスト CLI |
| `<job_name>.ipynb` | ジョブごとに配置 | 分析・処理本体（Colab 互換コードは Notebook 側で吸収。`NOTEBOOK_NAME` = `JOB_NAME`） |
| `cron_<job_name>.log` | 自動生成 | 標準出力・標準エラー出力の追記先 |

※ 複数のバッチが同じ仮想環境を使う場合は `send_gmail.py`・`upload_to_drive.py`・`test/test_connectivity.py` をそのまま共有できる。別プロジェクトディレクトリに分ける場合も、同一コードをコピーするか共通モジュールディレクトリから呼び出せる。

## 5. 機能要件

### FR-0: 設定ファイル（`config.yaml`）読み込み
* `.sh`・`.py` の各スクリプトは、`PROJECT_DIR/config.yaml`（または `--config` で指定されたパス）からパラメータを読み込む。
* Python スクリプトは `PyYAML`（`yaml.safe_load`）を使用し、`config.yaml` が存在しない場合や必須キーが欠落している場合は即座にエラー終了する。
* シェルスクリプト（`.sh`）は `.venv/bin/python` 経由で `config.yaml` の値を安全に取得し、変数展開する。

### FR-1: 多重起動防止
* `config.yaml` の `lock_file` に対して `flock -n` で非ブロッキングロックを取得する。
* すでに別プロセスが実行中の場合は警告ログを出力し、終了コード `0` で静かにスキップする（エラーメールは送らない）。

### FR-2: Notebook 実行
* 実行前に既存のローカル `OUTPUT_NB` を `rm -f` で削除し、前回生成物の誤判定を防ぐ。
* カレントディレクトリを `PROJECT_DIR` に移動したうえで、以下の CLI コマンドを実行する（終了コードを捕捉するため、実行中のみ一時的に `set +e` にする）。

  ```bash
  "${VENV_DIR}/bin/jupyter" nbconvert \
    --to notebook \
    --execute \
    --ExecutePreprocessor.kernel_name="${KERNEL_NAME}" \
    --ExecutePreprocessor.timeout="${EXEC_TIMEOUT_SEC}" \
    "${INPUT_NB}"
  ```

* 実行の開始時刻・終了時刻を `Asia/Tokyo` のタイムスタンプ付きで記録する。
* **正常終了条件:** 終了コードが `0` **かつ** `OUTPUT_NB` が実ファイルとして存在すること。

### FR-3: Gmail 通知仕様（`send_gmail.py`）
* **CLI 引数:**
  * `--config`（任意）: `config.yaml` のパス（デフォルトはスクリプト親ディレクトリの `config.yaml`）。
  * `--to`（必須）: 宛先メールアドレス。未指定時は環境変数 `RECIPIENT_EMAIL` を参照し、双方とも未設定の場合は引数エラーで終了する。
  * `--subject`（必須）: 件名。
  * `--body`（必須）: 本文（プレーンテキスト）。
  * `--attach`（任意）: 添付ファイルパス（標準フローでは Drive に保存するため未指定。`.ipynb` 添付時は MIME タイプ `application/x-ipynb+json`、それ以外は `application/octet-stream`）。
* **認証情報の取得:** 環境変数 `GCP_PROJECT_NUMBER` と `config.yaml`（または環境変数）の `SECRET_ID` から `f"projects/{GCP_PROJECT_NUMBER}/secrets/{SECRET_ID}/versions/latest"` として `SECRET_NAME` を動的生成して Secret Manager にアクセスする。
* **送信元:** `From` ヘッダはハードコードせず、Gmail API（`userId="me"`）の認証アカウントに委ねる。
* **通知パターン:**

| ケース | 件名フォーマット | 本文に含める内容 | 終了コード |
| :--- | :--- | :--- | :--- |
| Notebook 正常完了 | `[Auto] <JOB_NAME> 実行完了 (YYYY/MM/DD)` | 開始時刻、完了時刻、Drive 保存先パス | （続けて FR-4 へ進む） |
| Notebook 実行失敗 | `[Error] <JOB_NAME> 実行失敗 (YYYY/MM/DD)` | 開始時刻、終了時刻、終了コード、Drive 保存をスキップした旨、ログファイルパス | `NB_EXIT_CODE`（`0` の場合は `1`） |
| Drive 保存失敗 | `[Error] <JOB_NAME> Google Drive 保存失敗 (YYYY/MM/DD)` | 完了時刻、終了コード、ログファイルパス | `UPLOAD_EXIT_CODE` |

※ エラー通知送信自体の失敗で元の終了コードが上書きされないよう、異常系の通知呼び出しは `|| true` で保護する。

### FR-4: Google Drive 上書き保存仕様（`upload_to_drive.py`）
* **実行条件:** Notebook 実行が正常終了（FR-2 の成功条件を満たす）した場合のみ呼び出す。
* **認証情報の取得:** `send_gmail.py` と同様、環境変数 `GCP_PROJECT_NUMBER` と `SECRET_ID` から `SECRET_NAME` を動的生成する。
* **CLI 引数:** `--config`（任意）、`--local-file`（必須）、`--output-path`（任意。未指定時は `config.yaml` の `output_drive_path` を参照）。
* **パス正規化:** `output_path` の先頭にある以下のプレフィックスを自動除去し、フォルダ階層配列とファイル名に分解する。
  * `/content/gdrive/MyDrive/`
  * `/content/drive/MyDrive/`
  * `/マイドライブ/`
  * `/My Drive/`
* **フォルダ解決:** マイドライブ直下（`root`）から順に `mimeType = 'application/vnd.google-apps.folder'` かつ `trashed = false` で検索する。フォルダ名・ファイル名内の特殊文字（シングルクォート等）はクエリ用にエスケープする。途中フォルダが存在しない場合は自動作成せず、`FileNotFoundError` を送出する。
* **上書き／新規判定:** 対象フォルダ内に同名・非ゴミ箱（`trashed = false`）のファイルが存在するか検索する。
  * **既存あり:** `files().update(fileId=..., media_body=...)` で内容を上書き更新する（ファイル ID を維持）。
  * **既存なし:** `files().create(body={"name": ..., "parents": [folder_id]}, media_body=...)` で新規作成する。
* **アップロード方式:** `MediaFileUpload(..., resumable=True)` を使用する。MIME タイプは `.ipynb` のとき `application/x-ipynb+json`、それ以外は `application/octet-stream`。

### FR-5: 定期スケジュール実行（`cron`）
* `crontab` の先頭で `CRON_TZ=Asia/Tokyo` を指定し、OS タイムゾーン設定に依存させない。
* **`GCP_PROJECT_NUMBER`・`WIF_CONFIG_PATH` は `config.yaml`・`*.py`・`*.sh` 内に記述せず、`cron` の実行時にパラメータ（環境変数または引数）として受け渡す。**
* **`SECRET_NAME` は `config.yaml`・`cron` 側にも直書きせず、受け取った `GCP_PROJECT_NUMBER` と `SECRET_ID` を用いてスクリプト内で動的生成する。**
* 標準出力・標準エラー出力の両方を `LOG_FILE` に追記する（`>> ... 2>&1`）。
* 例（平日 17:00 JST 実行）：

  ```cron
  CRON_TZ=Asia/Tokyo
  GCP_PROJECT_NUMBER=433090176470
  WIF_CONFIG_PATH=$HOME/.config/gcp-wif/wif-cred-config.json
  0 17 * * 1-5 $HOME/projects/<dir>/run_<job_name>.sh <recipient_email> >> $HOME/projects/<dir>/cron_<job_name>.log 2>&1
  ```

### FR-6: WIF 認証・Google Drive・Gmail 疎通テスト仕様（`test/test_connectivity.py`）
* **配置場所:** `${HOME}/projects/<project_name>/test/test_connectivity.py`
* **目的:** 本番の Notebook 実行や `cron` 登録を行う前に、WIF 認証設定・Secret Manager からの OAuth トークン取得・Google Drive API および Gmail API の疎通と権限スコープが正しく設定されていることを確認する。
* **CLI 引数:**
  * `--config`（任意）: `config.yaml` のパス（デフォルトは親ディレクトリの `config.yaml`）。
  * `--to`（任意）: 疎通確認メールの送信先（未指定時は環境変数 `RECIPIENT_EMAIL` を参照）。指定されている場合のみ Gmail のテスト送信を実行する。
  * `--drive-path`（任意）: Google Drive 上で確認したい対象フォルダまたはファイルパス（未指定時は `config.yaml` の `output_drive_path` を参照）。指定されている場合は該当フォルダの存在・参照権限を検証する。
* **環境変数要件:** 本番スクリプトと同様、`GCP_PROJECT_NUMBER`・`WIF_CONFIG_PATH` を `os.environ` から読み込み（ハードコード禁止）、受け取った `GCP_PROJECT_NUMBER` と `SECRET_ID` から `SECRET_NAME` を動的生成する。未設定時は即座にエラー終了する。
* **検証項目:**
  1. **設定・環境変数・WIF 設定ファイル確認:** `config.yaml` の読み込み、必須環境変数の設定有無、および `WIF_CONFIG_PATH` のファイル存在を確認する。
  2. **Secret Manager 疎通確認:** WIF 認証経由で動的生成した `SECRET_NAME` から OAuth トークン JSON を取得し、`Credentials` のリフレッシュが成功することを確認する（認証情報は検証後メモリからクリアする）。
  3. **Google Drive API 疎通確認:** `files().list(pageSize=1, fields="files(id, name)")` 等の軽量な読み取り API を呼び出し、疎通を確認する。`--drive-path`（または `config.yaml` の `output_drive_path`）が有効な場合は対象フォルダ階層の解決もあわせて確認する（本番データを汚染しないよう、既存ファイルの上書きは行わない）。
  4. **Gmail API 疎通確認:** `--to`（または `RECIPIENT_EMAIL`）が指定されている場合、件名 `[Test] <JOB_NAME> 疎通確認 (YYYY/MM/DD)` のテストメールを送信し、API レスポンスの成功を確認する。
* **出力・終了コード:** 各検証ステップの `OK` / `FAIL` を標準出力に表示し、1 つでも失敗した場合は非ゼロ終了コードで終了する。

## 6. 非機能要件・セキュリティ要件

* **設定と機密の分離:**
  * 非機密のバッチパラメータは `config.yaml` に集約し、コード内への直書きを排除する。
  * `GCP_PROJECT_NUMBER`・`WIF_CONFIG_PATH`・`RECIPIENT_EMAIL` は `config.yaml`・`*.py`・`*.sh` のいずれにもハードコードしない。
  * `cron` で定期実行する際、環境変数（または引数）として受け渡し、`*.sh` 経由で `*.py` が `os.environ` から読み込む構成とする（未設定時は即座にエラー終了させる）。
  * `SECRET_NAME` は固定文字列として直書きせず、受け取った `GCP_PROJECT_NUMBER` と `SECRET_ID` を用いて実行時に動的生成する。
* **パスの非ハードコード:**
  * シェルおよび `crontab` では `/home/<user>` を使わず `$HOME` / `${HOME}` を使用する。
  * Python スクリプトでは `Path.home()` を使用する。
* **静的秘密鍵の排除:** GCP サービスアカウント鍵 JSON をディスクに配置せず、WIF 構成ファイル経由で Secret Manager から都度 OAuth 認証情報を取得する。
* **メモリ上の認証情報クリア:** Secret Manager から読み込んだ `oauth_data` は、`Credentials` 生成・リフレッシュ後の `finally` ブロックで `clear()`・`del`・`gc.collect()` を行う。
* **ファイル権限と堅牢性:**
  * シェルスクリプト冒頭に `set -euo pipefail` と `umask 077` を設定する。
  * 実行対象スクリプト（`.sh`, `.py`）に `chmod +x` を付与する。
* **タイムゾーン統一:** スクリプト内で `export TZ="Asia/Tokyo"`、`crontab` 側で `CRON_TZ=Asia/Tokyo` を明示する。
* **Drive 保存順の拡張余地:** 「Drive 保存まで完了した後に正常通知メールを送りたい」バッチでは、正常系内の FR-3（完了メール）と FR-4（Drive 保存）の呼び出し順を入れ替えるだけで対応可能にする。

## 7. 実装時の注意事項・禁止事項（既知のトラブル対策）

1. **インプロセス `ExecutePreprocessor`＋Colab シム注入の禁止:**
   Python スクリプト内で `nbconvert.preprocessors.ExecutePreprocessor` を呼び、先頭セルにダミーの `google` モジュール（`types.ModuleType("google")` 等）を注入すると、本物の `google` 名前空間がシャドーイングされ `ModuleNotFoundError: No module named 'google.auth'; 'google' is not a package` が発生する。**必ず CLI の `jupyter nbconvert --execute` を使うこと。**
2. **Colab 互換処理は Notebook 側で吸収する:**
   `google.colab.drive` のインポートは Notebook 内で `try ... except ModuleNotFoundError:` で分岐し、ローカル実行時はスキップする。
3. **デフォルト `python3` カーネルは書き換えない:**
   他プロジェクトへの影響を避けるため、`python3` カーネルの上書き更新は行わず、専用カーネル名（`--ExecutePreprocessor.kernel_name="${PROJECT_NAME}"`）を明示する。
4. **シェル内への Python インライン埋め込み禁止:**
   `python - <<'PYEOF'` のような埋め込みは行わず、保守性・単体テスト性確保のため `.py` ファイルに分離する。
5. **Notebook 内のパス・休場日ハンドリング:**
   Colab マウントパス（`/content/gdrive/MyDrive/...`）へのローカル直接書き込みは失敗するため、Notebook 自身が出力するローカル成果物と、Drive 保存対象ファイル（`OUTPUT_NB`）を分けて設計する。また外部データ取得を伴う場合、休場日・データ未公開時の挙動を Notebook 側で制御する。

## 8. 受け入れ条件・動作確認チェックリスト

* [ ] **設定ファイル確認:** `${PROJECT_DIR}/config.yaml` が配置され、`.sh`・`.py` が問題なくパラメータを読み込める（機密情報が含まれていない）。
* [ ] **WIF 認証・疎通確認:** 環境変数（`GCP_PROJECT_NUMBER`, `WIF_CONFIG_PATH`）を渡して `test/test_connectivity.py` を実行し、`config.yaml` 読み込み・`SECRET_NAME` の動的生成・Secret Manager 取得・Google Drive 疎通・Gmail 疎通がすべて `OK` になる。
* [ ] **カーネル確認:** `${VENV_DIR}/bin/jupyter nbconvert --to notebook --execute --ExecutePreprocessor.kernel_name="${KERNEL_NAME}" "${INPUT_NB}"` が単体で成功し、`OUTPUT_NB` が生成される。
* [ ] **Drive 単体確認:** `upload_to_drive.py` を 2 回実行し、1 回目で新規作成、2 回目で**上書き更新**される（重複ファイルができない）。
* [ ] **Gmail 単体確認:** `send_gmail.py --to <addr>` で送信でき、宛先未指定時はエラー終了する。
* [ ] **正常系結合確認:** `run_<job_name>.sh <addr>` を手動実行し、完了メール受信と Google Drive 上書き保存の双方が完了する。
* [ ] **異常系結合確認:** Notebook を一時的に失敗させた際、エラーメールのみ送信され、Google Drive の既存ファイルが上書きされない。
* [ ] **多重起動防止確認:** 実行中に二重起動した際、後続プロセスが WARN ログを出してスキップ終了する。
* [ ] **`cron` 稼働確認:** `crontab -l` に `CRON_TZ=Asia/Tokyo` および必要な環境変数（`GCP_PROJECT_NUMBER`, `WIF_CONFIG_PATH`）が登録されており、`systemctl is-active cron` が `active` である。
* [ ] **ハードコード監査:** 全スクリプトおよび `config.yaml` 内に `/home/<user>`・送信先メールアドレス・`GCP_PROJECT_NUMBER`・`WIF_CONFIG_PATH`・固定 `SECRET_NAME` の直書きが存在しない。
