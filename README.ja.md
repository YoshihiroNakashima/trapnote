[English](README.md) | 日本語

# TrapNote

カメラトラップ（自動撮影カメラ）の動画と静止画を、手元の PC だけで整理し、種を判別するためのアプリです。

AI（MegaDetector と SpeciesNet）が付けた種の候補を人が確認し、確認した結果を使って、AI を自分の調査地に合わせて学習し直せます。結果は CSV に書き出します。

![TrapNote の画面の構成](docs/images/screen-layout.ja.svg)

## 特徴

- **動画に対応**: カメラトラップに多い MJPEG の AVI も、変換を待たずに再生します。静止画も扱えます。
- **手元の PC で完結**: 動画をクラウドに上げません。元の動画には手を加えません。
- **プログラミング不要**: 操作はすべてブラウザの画面で行います。画面は日本語と英語を切り替えられます。
- **AI を調査地に合わせられる**: 確認した判定から学習し、学習の前後の正答率を比べられます。
- **これまでの記録を活かせる**: 既存の CSV や Timelapse2 の記録を取り込めます。
- **標準の形式で書き出せる**: CSV のほかに、Camtrap DP（データの公開や共有のための標準の形式）と、YOLO 形式（物体検出の学習データ。動画のフレームの画像とラベル）で書き出せます。
- **密度推定のための計測**: 地点ごとに有効範囲を描き、動物がその中にいた時間（滞在時間）を Enter キーで計れます（REST モデル用）。時刻と侵入回数は、CSV に書き出されます。
- **やり直せる**: 自動の処理（検出、種の判別、追加学習）を、記録した設定でやり直す Python のスクリプトを書き出せます。画面を開かずに動きます。

## 必要なもの

| 項目 | 内容 |
|---|---|
| OS | Windows（インストーラあり）。macOS（Apple シリコン）は、配布ファイルの中の台本で入れます。Linux は、ソースコードから入れます。Intel の Mac では使えません |
| ブラウザ | Edge または Chrome |
| ディスク | 約 10 GB（Python の環境と AI のモデル） |
| ネットワーク | インストールのときと、はじめて AI を使うときだけ |
| GPU | なくても動きます。NVIDIA の GPU（ドライバ 570 以降）があると、自動判定と学習が速くなります |

## インストール

ふつうは、Windows では**インストーラ**、macOS では**配布ファイル**（インストール用の台本が入った zip）で入れます。どちらも [Releases のページ](https://github.com/YoshihiroNakashima/trapnote/releases/latest) から取ってきます。Python の環境は、どちらも自分で作るので、conda を先に入れておく必要はありません。

ソースコードが手元にある場合（このリポジトリを clone したか、ZIP で取ってきた場合）は、下の「ソースコードから入れる」の手順で入れます。Linux も、この手順です。名前を伏せたリポジトリの写し（査読用の匿名の写しなど）では、この手順しか使えません。写しからは Releases のページを開けないので、インストーラと配布ファイルを取れないためです。どの入れ方でも、入るプログラムは同じです。違うのは、入れ方だけです。

### Windows

1. [Releases のページ](https://github.com/YoshihiroNakashima/trapnote/releases/latest) から `TrapNote-Setup-….exe` を取ってきて、実行します。
   「Windows によって PC が保護されました」と出たら、「詳細情報」→「実行」を押します。
2. 入れるフォルダ（既定は `C:\TrapNote`）を確かめて、「インストール」を押します。10〜30 分かかります。
3. デスクトップにできた「TrapNote」のアイコンから起動します。

### macOS（Apple シリコン）

1. [Releases のページ](https://github.com/YoshihiroNakashima/trapnote/releases/latest) から `TrapNote-…-macOS-apple-silicon.zip` を取ってきて、展開します。
   できた `TrapNote` のフォルダを、場所の名前に空白が入らない所（たとえば、ホームフォルダの直下）に置きます。
2. フォルダの中の `install-mac.command` をダブルクリックします。ターミナルの窓が開いて、Python の環境を作ります（10 分ほど。インターネットが要ります）。
   conda は入っていなくてかまいません（台本が、専用のもの（Miniforge）を `TrapNote` のフォルダの中に入れます）。
   「開発元を確認できない」と出て開けないときは、「システム設定」→「プライバシーとセキュリティ」の「このまま開く」で許可するか、ターミナルを開き、`sh ` と打って（後ろに空白を 1 つ）、`install-mac.command` を窓にドラッグしてから、Return を押します。
3. デスクトップにできた `TrapNote.command` をダブルクリックして起動します。

### ソースコードから入れる（Windows、macOS、Linux）

1. conda が入っていなければ、先に入れます（[Miniforge](https://github.com/conda-forge/miniforge) で足ります）。
2. ソースコードを用意します。リポジトリを clone するか、

   ```
   git clone https://github.com/YoshihiroNakashima/trapnote.git
   ```

   ZIP で取ってきて、展開します。
3. `app.py` のあるフォルダで、ターミナルを開きます。Windows では、スタートメニューの「Miniforge Prompt」（または「Anaconda Prompt」）を開き、`cd /d ` に続けて、そのフォルダのパスを打ちます。
4. 次の 4 つの命令を実行します。はじめの 3 つが Python の環境を作り（5〜20 分。インターネットが要ります）、最後の 1 つが TrapNote を起動します。

   ```
   conda env create -f env/trapnote-env.yml
   conda activate trapnote
   pip install --no-deps megadetector==10.0.28
   python app.py
   ```

ブラウザの窓に、TrapNote の画面が開きます。TrapNote が動いている間、ターミナルは開いたままにします（記録が出ます）。2 回目からは、同じフォルダでターミナルを開き、`conda activate trapnote` のあと `python app.py` で起動します。

- **NVIDIA の GPU がある Windows の PC**: 上の命令で入る PyTorch は、CPU 用です。GPU を使うには、TrapNote が動いていれば終了してから、`conda activate trapnote` のあとで、次を 1 回だけ実行します（インストーラは、これを自動で行います）。

  ```
  pip install --upgrade --force-reinstall --no-deps --index-url https://download.pytorch.org/whl/cu128 torch torchvision
  ```

- フォルダの中の `.bat` と `.command` のファイルは、この手順では使いません。`.bat`（名前が日本語のもの）は、日本語の Windows 用の補助の台本です。日本語の Windows の文字コード（Shift_JIS）で保存してあるので、ブラウザで開くと、中の文字が化けて見えることがあります。

新しい版への入れ替え、アンインストール、うまく入らないときの対処は、[取扱説明書の 2 章](docs/manual.ja.md#2-インストールと起動) にあります。

## はじめての使い方

画面は、はじめは、パソコンの表示の言語で開きます（日本語のパソコンでは日本語、それ以外では英語）。言語を変えるには、右上のボタン（日本語の画面では「EN」、英語の画面では「日本語」）を押します。窓が開いているときは、1 回めで窓が閉じるので、もう一度押します。選んだ言語は、次の起動のときも続きます。

1. 「プロジェクトを開く」で、動画のフォルダ（地点ごとのフォルダが入っている親フォルダ）を選びます。
2. 「地点のフォルダを選ぶ」の画面で、カメラを置いた地点にあたるフォルダを選びます。
3. 「種の登録」で、調査地で写りうる種を確かめます（日本語の画面で作ったプロジェクトには、日本の哺乳類の一覧がはじめから入っています）。
4. 「自動判定」を押して「始める」。AI が動画ごとに、登録した種の中から候補を付けます。
5. 動画を見て、合っていれば Enter で確定します。違っていれば、種を選び直してから Enter。
6. 「データの書き出し」で結果を CSV に保存します。

確認した動画がたまったら、「追加学習」で AI を調査地に合わせられます。くわしい手順は **[取扱説明書](docs/manual.ja.md)** を見てください。

## 文書

| 文書 | 内容 |
|---|---|
| [取扱説明書](docs/manual.ja.md)（[英語版](docs/manual.md)） | 使い方の全体（インストール、確認の作業、追加学習、書き出し）、キー操作、困ったとき |
| [詳細仕様と開発メモ](docs/technical-notes.md) | 判定の規則の数値、研究用の版の手順、保存の形式、プログラムの構成、試験の方法 |
| [確認事項.md](確認事項.md) | 変更の記録 |
| [worked_example/](worked_example/README.md)（英語） | 論文の事例の資料: 解析のコード、評価用の動画の一覧（モデルごとの答えつき）、再現用のスクリプト |

## 引用

論文を準備中です。公表までは、このリポジトリの URL と、使った版（v0.5.0 など）を記してください。

## ライセンス

MIT License（[LICENSE](LICENSE)）。MegaDetector（MIT）と SpeciesNet（Apache 2.0）のモデルは、初回の実行時に各配布元から取ってくるもので、このリポジトリには含みません。
