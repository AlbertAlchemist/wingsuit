<div align="center">

# 🪂 Wingsuit

### 話すだけで、クリックしてくれる。毎分 300 アクション。

**OpenAI Skydive に対するオープンソースの回答。リアルタイム・音声駆動のコンピューター操作エージェントを、今日から読めて、フォークして、動かせます。**

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語**

![tests](https://img.shields.io/badge/tests-125%20passing-2ecc71) ![python](https://img.shields.io/badge/python-3.10%2B-4f8cff) ![core deps](https://img.shields.io/badge/core%20dependencies-0-ff9f43) ![license](https://img.shields.io/badge/license-MIT-lightgrey) ![speed](https://img.shields.io/badge/Fastest%20mode-300%20actions%2Fmin-c56cf0)

<img src="docs/demo.gif" alt="仮想デスクトップで数当てゲーム・メール作成・図の作成をこなす Wingsuit" width="640">

*数当てゲーム → メール → ダイアグラム。Skydive 発表デモの 3 タスクを、API キーなしでライブ実行。*

</div>

---

**2026 年 12 月 14 日**、OpenAI は **Skydive** を発表しました。話しかけるだけで、ChatGPT があなたのコンピューターをリアルタイムに操作します。速くてスムーズですが、**クローズドソースで、macOS 限定、Pro 限定、クラウド限定**です。

**その 2 日後に生まれたのが Wingsuit です。** ストリーミング実行、スピードモード、2 段階のリアルタイム安全機構、利用枠の計算、そして「いつでも止められる」という約束まで、Skydive の公開情報をすべて拾い集め、**アーキテクチャ全体をオープンに再構築しました**。純粋な Python、Windows ファースト、**必須依存ゼロ**です。

> Skydive は飛行機から飛び降りるだけ。**Wingsuit は飛びます。** 🪂

## ⚡ ここがすごい

| | OpenAI Skydive | 🪂 **Wingsuit** |
|---|---|---|
| ソースコード | 非公開 | **100% オープン、MIT** |
| 対応 OS | macOS（Windows は「近日」） | **Windows は今すぐ**、macOS / Linux は pyautogui 経由 |
| 始めるには | ChatGPT Pro プラン | **`pip install` だけ** |
| モデル | 1 社のみ | **好きなモデルを**：OpenAI、Claude、完全オフライン |
| 最速モード | 約 300 クリック/分 | **300 アクション/分を強制、テストで保証**（エンドツーエンド実測 310/分） |
| モデルが話し終わる前に動く | ✅ | ✅ **ストリーミング実行**：2 個目のアクションが生成される前に 1 個目を実行 |
| 2 段階のリアルタイム安全機構 | ✅ 活性化プローブ + 推論レビュー | ✅ 第 1 段プローブは**中央値 2.9 µs**、第 2 段は意図を理解するレビュー |
| いつでも停止 | ✅ | ✅ **300 ms 未満**、スレッドをまたいでも待機中でも停止。🇬🇧🇨🇳🇯🇵 対応（"stop" · "停" · "やめて"） |
| 途中で指示を変更 | ✅ | ✅ 「やっぱり…」と入力するか話すと、次のアクションから再計画 |
| 画面を保存する？ | しない | **しない。** ログは画像や音声の保存を**拒否**します |
| アカウントなしで試せる？ | ❌ | ✅ **`wingsuit demo`**：仮想デスクトップ内蔵、キーも権限も不要 |

## 🚀 60 秒でテイクオフ

```bash
git clone https://github.com/AlbertAlchemist/wingsuit && cd wingsuit
pip install -e .            # 必須依存ゼロ
wingsuit demo               # ライブウィンドウ：仮想デスクトップ + HUD、API キー不要
wingsuit demo --headless --yes --speed fastest   # 同じデモをターミナルで
```

**本物の PC** を任せてみますか？

```bash
pip install -e ".[desktop,anthropic]"      # または [desktop,openai]
set WINGSUIT_PROVIDER=anthropic            # 既定は claude-opus-5-5（low effort）
wingsuit hud --speed fast                  # 常に最前面のフローティング HUD。Esc で停止
wingsuit run "メモ帳を開いてスカイダイビングの俳句を書いて" --speed fast
```

## 🧠 なぜこんなに速いのか

```
 あなた ─▶ テキスト/音声 ─▶ 高速パス? ──はい──▶ 1 ms 未満で実行（"open Mail"・"向下滚动"・"copy"）
                              │ いいえ
                              ▼
            プランナーがトークンをストリーム ─▶ "}" が届いた瞬間にパーサーがアクションを出力
                                                  │
                   安全チェック(µs) ─▶ ペーサー(速度モード) ─▶ 実行 ─▶ 次のアクション
                                                  ▲
                      stop() · steer() · 速度 ────┘（すべてスレッドセーフ、即時反映）
```

* **ストリーミング実行**：`ActionStreamParser` は毎秒約 **13.1 万アクション**を解析します。トークンがどう分割されても結果は同じで、ランダム分割による性質テストで確認済みです。
* **モデル不要の高速パス**：英・中・日の簡単なコマンドは LLM を経由しません。
* **公開値に合わせたスピードモード**：Default 100/分、Fast 約 171/分、Fastest **300/分**。
* **公表された利用枠と一致する使用量メーター**：Pro 100 / 200 / 500 で週 5 / 10 / 25 時間、最高速では **2.7 時間**。コスト曲線は逆算して求めました。

## 🛡️ 毎分 300 アクションに追いつく安全機構

Skydive チームは、プロンプトごとの審査ではリアルタイムに間に合わないと公表しています。私たちも同意見なので、同じ 2 段構成を採用しました。

1. **第 1 段 · `RiskProbe`**：**すべての**アクションに対して約 **3 µs** で実行されます。確定系の動詞（send、pay、delete、发送、削除…）、要注意アプリ、**Luhn チェックを通るカード番号**、シークレット、`rm -rf /`、危険なキー操作を検出します。
2. **第 2 段 · レビュアー**：フラグが立ったアクションだけを、**あなたが実際に頼んだ内容**と照合します。「メールを書いて」は「送信して」ではありません。支払いは**必ず**人間の承認が必要で、シークレットや破壊的コマンドは**常に**ブロックします。`LLMReviewer` で任意の LLM を接続でき、障害時は安全側に倒れ、通過させることはありません。

## 🧪 雰囲気ではなく、数字で

```
$ pytest -q
125 passed in 14.41s

$ wingsuit bench
stream parser      : 131,192 actions/s  (7.6 µs/action, 7-char chunks)
safety probe       : median 2.9 µs, p99 30.9 µs
launch demo Default : 54 actions in 31.00s =   105 actions/min
launch demo Fast    : 54 actions in 18.31s =   177 actions/min
launch demo Fastest : 54 actions in 10.44s =   310 actions/min
weekly budget pro500: 25.0 h Default · 8.3 h Fast · 2.7 h Fastest
```
*（作者の Windows 11 マシンとオフラインプランナーでの実測値です。クラウド LLM を使う場合は、モデルのレイテンシーがこれに加わります。）*

## 📐 設計図

分解と再構築の全過程は **[docs/DESIGN.md](docs/DESIGN.md)** にまとめています。アーキテクチャ、アクションプロトコル、ストリーミング実行器、安全スタック、速度と利用枠の較正、テストマトリクス、何が壊れてどう直したかの開発ログ、そして**まだ再現できないこと**の正直なリストです。

## 🗺️ ロードマップ

- [ ] 実デスクトップで Windows UI Automation / macOS AX のアクセシビリティツリーに対応
- [ ] 常時リスニング、ストリーミング音声認識、音声での応答
- [ ] マルチモニター対応と、WebRTC によるリモートマシン操作
- [ ] 小型のファインチューニング済みローカルアクションモデル

## ⚖️ 正直な注意書き

Wingsuit は、OpenAI Skydive に関する公開情報に**着想を得た、独立の非公式**プロジェクトです。**OpenAI とは一切関係がなく、承認も受けていません**。OpenAI のコードや素材も含みません。「Skydive」「ChatGPT」は各権利者の商標です。Skydive は最先端モデルと大規模インフラで動いています。Wingsuit が提供するのはオープンなエージェントのアーキテクチャで、モデルはあなたが持ち込みます。自分の PC でのみ使い、**Esc** にはすぐ手が届くようにしておいてください。

<div align="center">

**「え、これオープンなの？」と思ったら ⭐ をお願いします。次の誰かが見つけやすくなります。**

MIT © 2026 AlbertAlchemist

</div>
