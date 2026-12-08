# Resume Agent

[English](README.md) · **日本語**

[![CI](https://github.com/aakashkavuru101/resume-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/aakashkavuru101/resume-agent/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![ローカルファースト](https://img.shields.io/badge/Privacy-Local--first-4056D6)](#プライバシーとセキュリティ)
[![BYOK オプション](https://img.shields.io/badge/BYOK-Optional-7A5AF8)](#オプションの-byok)

職務経歴書、職歴、プロジェクト、興味、検索条件を使って、日本の求人を検索・評価するローカルファーストの GUI エージェントです。[`agent-fast`](https://github.com/aakashkavuru101/agent-fast) による求人ページの多段クロール、サブスクリプション CLI、オプションの BYOK、フィードバック学習、手動実行の Excel エクスポートに対応しています。

## 主な機能

- 対話形式のターミナル入力が不要なローカル GUI
- PDF・DOCX・TXT・Markdown のアップロード、または `resume/` フォルダーからの読み込み
- 求人サイトと企業の公式採用ページの多段スクレイピング
- 適合理由と不足条件を示す3段階のマッチ度
- API キー不要の Claude Code・Codex・OpenCode サブスクリプション連携
- Anthropic・OpenAI の BYOK（キーは保存しません）
- リモート推論を使わないローカル `heuristic` ランキング
- 暗号化されたプロフィール、レポート、実行履歴、フィードバック
- 十分な結果データがある場合のローカル予測
- 明示的に実行した時だけ更新される累積 Excel マスター
- 英語・日本語ドキュメント

## 必要環境

- Python 3.9 以降と [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 以降と Chromium 系ブラウザー
- [`agent-fast`](https://github.com/aakashkavuru101/agent-fast)

```bash
npm install -g @aakashkavuru101/agent-fast
agent-fast doctor
```

ランキングには、次のいずれかを使用します。

- 認証済みの Claude Code・Codex・OpenCode CLI
- 自分の Anthropic・OpenAI API キー
- アカウントを使わない組み込み `heuristic` ランカー

## インストールと起動

```bash
git clone https://github.com/aakashkavuru101/resume-agent.git
cd resume-agent
uv sync
uv run resume-agent gui
```

ブラウザーで GUI が開きます。`127.0.0.1` のみで待ち受け、デフォルトでは**空いているランダムポート**を選択します。表示されるセッション URL には一時的なアクセストークンが含まれるため、共有しないでください。GUI を終了すると無効になります。

ブラウザーが自動で開かない場合は、表示されたローカルセッション URL を手動で開いてください。

## 職務経歴書の追加

GUI の **Choose resume file** を使うか、プロジェクト内の `resume/` フォルダーに次のいずれかを配置します。

```text
resume/resume.pdf
resume/resume.docx
resume/resume.txt
resume/resume.md
```

**Load from resume folder** を選択すると、暗号化して保存する前に抽出テキストを確認できます。アップロードした書類は平文のまま別途保存されません。手動で `resume/` に置いた原本は、そのままローカルに残ります。

スキャン PDF は事前に OCR が必要です。`resume/` ディレクトリーは Git の管理対象外です。

## 非公開の求人情報源を設定

公開版には、所有者固有の求人サイトや企業 URL は含まれていません。次のどちらかで独自の情報源を設定してください。

1. GUI の **Private job sources** を開き、検索ページや企業の採用 URL を入力する。
2. 汎用テンプレートをコピーしてローカルで編集する。

```bash
cp config/sources.example.json config/private_sources.json
```

```json
{
  "sources": [
    "https://example.com/jobs",
    "https://example.org/company/careers"
  ]
}
```

`config/private_sources.json` は Git の管理対象外です。GUI では、明示的に開くまで情報源は折りたたまれています。既存の暗号化プロフィールは、パスフレーズでロックを解除するまで表示されません。

## 検索の実行

1. 暗号化プロフィールを保存する。
2. **Good morning** を選択する。
3. ランキング、求人詳細、適合理由、不足条件を確認する。
4. `applied`、`interview`、`offer` などの結果を記録する。
5. 更新したい時だけ **Update Excel master** を選択する。
6. **good evening** でローカルサーバーを停止する。

同等の CLI 操作：

```bash
uv run resume-agent run --provider claude --max-jobs 8
uv run resume-agent update-master
```

デフォルトの `master-jobs.xlsx` はローカル Vault と同じ場所に作成されます。Excel ファイルは Git の管理対象外で、このプロジェクトがアップロードすることはありません。

## ランキング方法

### 既存のサブスクリプション（API キー不要）

`claude`、`codex`、`opencode` を選択します。インストール済み CLI の既存ログインを使用し、そのサブプロセスから API キー環境変数を取り除きます。

### オプションの BYOK

GUI で `byok-anthropic` または `byok-openai` を選択し、パスワード欄にキーを入力します。キーはその実行のため選択したプロバイダーへ直接送信され、Vault・レポート・Excel・ログ・ブラウザーストレージ・Git に保存されません。

環境変数も使用できます。

```bash
export ANTHROPIC_API_KEY='your-key'
uv run resume-agent run --provider byok-anthropic
```

```bash
export OPENAI_API_KEY='your-key'
uv run resume-agent run --provider byok-openai
```

モデルの上書き設定：

```bash
export RESUME_AGENT_ANTHROPIC_MODEL='your-model'
export RESUME_AGENT_OPENAI_MODEL='your-model'
```

BYOK には各プロバイダーの料金が発生し、最小化したマッチング情報を送信します。利用は任意です。

### ローカルのみのランキング

`heuristic` を選択すると、リモートモデル推論を使わずにランキングできます。ただし、より単純なキーワードベースの評価になります。

## プライバシーとセキュリティ

- AES-256-GCM と PBKDF2-HMAC-SHA256 による Vault 暗号化
- SHA-256 整合性ハッシュと正規化された求人・レポート ID
- 現在のユーザーのみに制限された Vault 権限
- ランダムポート、セッショントークン、Origin チェック、セキュリティヘッダーを使用する loopback 専用 GUI
- 保存時のみ職務経歴書を暗号化
- 求人ページの文章を信頼できない入力として処理
- 自動応募は行いません
- API キーを保存しません
- Excel は所有者専用のファイル権限ですが、**暗号化されていません**。職務経歴書とプロフィールはエクスポートしません
- Excel の Manual Notes は再エクスポート時に保持されます
- ボット対策の確認を回避せず、警告として記録します

リモートのサブスクリプションまたは BYOK には、ランキングに必要な最小限の情報が送信されます。完全にローカルで処理する場合は `heuristic` を使用してください。

## 学習と予測

ローカルの L2 正則化ロジスティック回帰を結果履歴で学習します。肯定的・否定的な結果がそれぞれ2件以上を含む、10件以上の確定結果があるまで数値予測は行いません。予測は過去の傾向であり、採用を保証するものではありません。

## Excel の内容

- **Jobs**：最新の求人詳細と現在のランキング
- **Run History**：保存された各実行における全求人のランキング
- **Runs**：プロバイダー、日時、学習状態、警告
- **Feedback**：記録した結果とメモ

## 開発チェック

```bash
uv sync --frozen
uv run python -m compileall -q resume_agent
node --check resume_agent/static/app.js
uv run resume-agent --help
uv build
```

## ライセンス

[MIT](LICENSE) © 2026 Aakash Kavuru
