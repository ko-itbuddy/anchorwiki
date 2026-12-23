<img src="../assets/banner.svg" alt="AnchorWiki: すべての回答に出典を付ける" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | **日本語** | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

「このボタンを押すと、どのテーブルが変わる？」「返金期間はどこでチェックしている？」

AnchorWiki は、複数のリポジトリのコードとチームの文書を一か所に集め、このような質問に答えます。どの回答にもファイル名、行番号、コミットが付くので、すぐに開いて確かめられます。確認されていない内容には `미확인`（未確認）と記されます。

- **画面からテーブルまでつなぎます。** 画面のコードからのリクエストがどのサーバーのどの関数に届き、その関数がどのテーブルを読み書きするかを、各段階に根拠を付けて示します。
- **わからなければ空けておきます。** 名前が似ているというだけでつなぐことはしません。つなげられなかった箇所は、理由とともに一覧にします。
- **原本が変わると知らせます。** 内容が変わった根拠は表から外し、記録した時点の内容と現在の内容を別に並べて示します。
- **自分のコンピューターで動きます。** 立ち上げるサーバーも、ベクトル DB も、API キーもありません。知識は SQL のテキストファイルとして Git に保存し、チームで共有します。
- **外部に送られるもの:** AnchorWiki のプログラムがコードを外部に送ることはありません。ただし、AI エージェント経由で質問したり、空いた箇所を埋めさせたりすると、エージェントが読んだ内容（質問、根拠、開いたコード）はその AI の会社に送信され、その製品の利用規約が適用されます。ネットワークは、ソースリポジトリの `git fetch`、uv と `anc install` によるダウンロード、Figma・Confluence・Jira との接続に使います。`answer.py`、`query.py`、`map.py`、`check.py` は AI を使いません。

Claude Code、Codex CLI、Antigravity、Gemini CLI では普段の言葉で質問できます。コマンドで直接質問することもできます。チームにすでにナレッジベースがあり、質問するだけなら、まず[既存のチームのナレッジベースに参加する](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base)を読んでください。

## 5 分で試す

必要なのは [Git](https://git-scm.com/) と [uv](https://docs.astral.sh/uv/) だけです。Python 3.11 がなければ、uv がダウンロードします。

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

サンプルのナレッジベースは韓国語です。最後のコマンドの質問は「返金できる期間はどこでチェックしている？」という意味です。

`install.py --verify` は実行環境とサンプルを検査するだけです。uv がこのフォルダーに `.venv` を作るほかは何もインストールせず、エージェントの設定も変更しません。

AI エージェントもこの `anchorwiki` フォルダーで開いてください。0.2.0 ではプラグインだけをインストールしても動作しません。

`examples/shop` は架空のオンラインショップです。最後のコマンドは、次のような表と原文を表示します。関連するほかの行も出ますが、ここには上の 2 行だけを載せ、列も減らしています。

| 신뢰도 | 위치 | 버전·커밋 해시 | 요약 |
|---|---|---|---|
| `[confirmed:model]` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` | 환불은 결제 후 7일 이내에만 요청할 수 있다. |
| `[confirmed:model]` | `refunds.py:12-14` | `git:e50ad5b5f4f6` | Allow refunds only within 7 days after payment. |

列の見出しは、信頼度、場所、バージョン・コミットハッシュ、要約という意味です。1 行目は返金ポリシーの「返金可能期間」の節を指し、要約には「返金は決済後 7 日以内にのみ申請できる」と書かれています。

ルールを定めた文書と、そのルールをチェックするコードが一緒に出てきました。`[confirmed:model]` は、AI が別途レビューして合格させたという意味です。

インストールを AI に任せるには、次の文をそのまま貼り付けてください。

```text
https://github.com/ko-itbuddy/anchorwiki を現在のフォルダーに clone し、`uv run scripts/install.py --verify` を実行して、検証結果を日本語で教えてください。
```

## やりたいこと別のガイド

ガイドのページは英語です。1～5 は順につながっていて、架空の書店を例にしています。ナレッジベースを作る人は、順番に進めてください。質問するだけの人は、[既存のチームのナレッジベースに参加する](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base)、[質問する](../guide/en/ask.md)、[回答に付くマークの読み方](../guide/en/badges.md)だけで足ります。

1. [チームのナレッジベースを始める](../guide/en/start-a-team-kb.md)
2. [リポジトリを接続して地図を描く](../guide/en/connect-repositories.md)
3. [空いた箇所を埋める](../guide/en/fill-gaps.md)
4. [質問する](../guide/en/ask.md)
5. [変更のあとに追いつく](../guide/en/update.md)
6. [回答に付くマークの読み方](../guide/en/badges.md)

## 必要なもの

| やりたいこと | 必要なもの |
|---|---|
| 文書とコードを集めて質問する | Git、uv、Python 3.11 以上 |
| 地図を描く | 上記に加えて、コードで使っている言語ごとの解析プログラム（言語サーバー） |
| 空いた箇所を埋める | 上記に加えて、Claude Code などの AI エージェント |

言語サーバーが必要になるのは、地図を描くときだけです。`uv run scripts/anc.py install <インストール名>` は、まず入手元とサイズを表示し、`--yes` を付けたときにだけダウンロードします。

| 読むコード | インストール名 | インストール後のサイズ | 先に必要なもの |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 以上 |
| Java | `java` | 51 MB（ダウンロードサイズ） | Java 21 以上 |
| Spring | `spring` と `java` の両方 | `spring` 88 MB（ダウンロードサイズ） | Java 21 以上 |
| PHP·Laravel | `php` | 117 MB | Node。このサーバー（Intelephense）はオープンソースではありません。利用条件はパッケージの `LICENSE.txt` を参照してください |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 系は 22.22.3 以上、24 系は 24.15 以上、または 26 以上 |
| Python | `python` | 19 MB | Node |

メモリーを最も多く使うのは Java 側です。公開されているサンプル 2 つ（Spring のサーバーと Angular の画面、コードファイル 335 個）の地図を初めて描いたときは、43.5 秒かかり、メモリーを最大で約 1.7 GB 使いました。これは 12 コア、メモリー 36 GB の Mac で一度だけ測った値です。何も変わっていない状態では、描き直しに 1.4 秒、質問 1 件に約 1 秒かかりました。

新しいバージョンは、Windows、Linux、macOS のすべてで自動テストに合格してから公開します。その間の変更は、いずれか一つの OS で全テストを実行します。会社の大きなリポジトリでどのくらい時間がかかるかは、まだ測っていません。

## どこまで確認したか

| | 読み取るもの |
|---|---|
| **公開されている実際のコードで確認済み** | 画面（TypeScript、Angular）のリクエストと Spring・Laravel サーバーとのつながり · リポジトリ内の関数呼び出し（Vue テンプレートと React のイベントを含む） · Java（JDBC、JPA、Spring Data、MyBatis）と Laravel（Eloquent）が読み書きするテーブル · Python コード内の SQL · MySQL と PostgreSQL のテーブル定義 |
| **架空のサンプルでのみテスト** | Django、Flask-SQLAlchemy、SQLAlchemy、Prisma、TypeORM のテーブル · TypeScript コード内の SQL · Spring と Laravel のサーバーから他のサーバーへの HTTP リクエスト · RabbitMQ、Kafka、Laravel のジョブキュー |

**関数とテーブルのつながり:** 公開サンプルで 251 件が見つかりました。AnchorWiki を開発している AI エージェントがコードと照合し、誤ったものはありませんでした。見落としたつながりは数えていません。

**AI が埋めた空き:** 公開サンプル 7 つから出た 57 件の空きを AI に任せました。AI は 53 件に回答し、4 件は根拠が足りないため空けたままにしました。53 件をあらかじめ決めておいた正解と比べたところ、誤りは 0 件でした。ただし 53 件は少ないため、誤りがないとは言い切れません。実際の誤り率が 5.5% 程度でも、53 件すべてが正しくなることはあり得ます。この 5.5% は測定値ではありません。57 件は無作為に選んだのではなく、各サンプルの一覧の先頭から取りました。これらは、前のバージョンで一度試した 60 件と同じ空きです。その後 AI への指示を改善したので、初めて見る問題での結果ではありません。57 件なのは、新しいバージョンの一覧からいくつかの空きがなくなったためです。

**誤った行を除くレビュー:** わざと混ぜた誤った行 10 件のうち、確定されたものはありませんでした。AI のレビューは 9 件を退け、1 件は根拠が足りないため保留しました。保留した 1 件は、アドレスが 2 つのサーバーに同じように当てはまるケースで、人が確認したときにだけ確定します。前のバージョンではこの 1 件を見逃していました（12 件中 11 件を発見）。10 件は少ないため、誤った行が決して通らないとは言い切れません。

まだ読み取れないものもあります。地図が現在読むのは、TypeScript、JavaScript、Vue、Angular テンプレート、Java、PHP、Python です。Kotlin、Go、C# など、ほかの言語のファイルは、読まなかったファイルとして数えます。実行時に組み立てられる SQL とアドレス、Knex・Sequelize・Drizzle などのクエリツールも、まだ読み取れません。そのため、回答に根拠がなくても、その機能が存在しないという意味ではありません。読み取れる言語とツールは、少しずつ増やしていく予定です。

## 困ったとき

- **終了コード `4`:** リモートリポジトリを確認できませんでした。古い内容で回答せずに停止した状態です。メッセージに出たリポジトリに接続できるか確認してから、もう一度実行してください。
- **`check.py` が `empty input` で失敗する:** 新しいナレッジベースでは正常です。まだ空の項目を知らせています。
- **`UnknownIssuer` エラー:** 会社のセキュリティソフトが通信を検査している環境です。コマンドの前に `UV_SYSTEM_CERTS=1` を付けてください。Windows PowerShell では、先に `$env:UV_SYSTEM_CERTS = "1"` を実行します。
- **`map.py` が言語サーバーがないと言って停止する:** メッセージに出た `anc install ...` は、`uv run scripts/anc.py install ...` に置き換えて実行してください。手順は[地図を描く](../guide/en/connect-repositories.md)にあります。
- **`build.py` が停止する:** 誰かが `kb.db` を直接編集しています。メッセージに出たコピーを確認してください。内容を捨ててよければ、`build.py --discard-db-changes` を実行します。

## 標準で読めるものと、他のツールのつなぎ方

Git リポジトリのコード、文書、法令・規程、論文、Web ページの保存版を読みます。Figma、Confluence、Jira から内容を取り込むコネクタも入っています。他のツールのつなぎ方は、[詳しい設定と仕様](../reference.md#다른-도구-연결하기)（韓国語）を参照してください。

## さらに読む

以下の文書は韓国語です。

- [詳しい設定と仕様](../reference.md): エージェントごとのファイルとモデル、同期の設定、テーブル構造、Figma・Confluence・Jira
- [構成の説明](../architecture.md) · [構成図](../diagrams/kag-architecture.html) · [テーブル図](../diagrams/kag-schema-erd.html) · [外部資料の規約](../conventions.md)
- [変更履歴](../../CHANGELOG.md) · [コントリビューションガイド](../../CONTRIBUTING.md) · [セキュリティ問題の報告](../../SECURITY.md)

今後の予定は、知識の地図を目で見るためのデスクトッププログラム（Rust）、コネクタの追加（Notion、Linear、GitLab）、翻訳の拡充です。

## AnchorWiki を作った理由

RAG は似て見える断片を持ってきて、もっともらしく作り話をすることがありました。資料を丸ごと入れる CAG は、資料が増えるほど費用も増えました。苦労して集めた知識が決まった形式なしに保存されるのも嫌でした。

方法を探して研究し、いろいろなやり方を試すうちに、[KAG（知識拡張生成）](https://github.com/openspg/kag)と似たものになりました。そこで KAG の長所を取り入れ、現在の Wiki の機能に加えました。

知識は決まった形式に合わなければ保存されず、回答にはどこから来た話かが付きます。確認されていないものは「미확인」（未確認）と記します。

仕事はまず静的解析ツールが行います。Git ハッシュなどで変わったものを見分け、必要なものを探しておくと、AI はその結果を読んで説明します。

今後は性能を高めながら、トークンの消費量とハルシネーション（AI が事実ではない答えを作り出すこと）を減らし続けていく予定です。

RAG、CAG との違いは[比較文書](../rag-vs-cag-vs-kag.md)にまとめています。以前の名前は KAG Wiki Harness です。

## ライセンス

- **[MIT License with Anthropic Commercial Exception](../../LICENSE)** — Anthropic, PBC とその関連会社を除くすべての人が、MIT ライセンスで無料で使えます。Anthropic, PBC とその関連会社には有償の商用ライセンスが必要です。
- 併せて使うツールのライセンス: [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
