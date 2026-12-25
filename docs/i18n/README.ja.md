<img src="../assets/banner.svg" alt="AnchorWiki: すべての回答に出典を付ける" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | **日本語** | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

「このボタンを押すと、どのテーブルが変わる？」「返金期間はどこでチェックしている？」

AnchorWiki は、複数のリポジトリのコードとチームの文書を一か所に集め、このような質問に答えます。どの回答にもファイル名、行番号、コミットが付くので、すぐに開いて確かめられます。確認されていない内容には `미확인`（未確認）と記されます。

- **画面からテーブルまでつなぎます。** 画面のコードからのリクエストがどのサーバーのどの関数に届き、その関数がどのテーブルを読み書きするかを、各段階に根拠を付けて示します。
- **変更や削除の前に影響を確認できます。** 「この関数を消すとどこが壊れる？」「このテーブルを変える前に何を見るべき？」といった質問で、何段階か先の画面・API・定期実行・キューまでたどり、テーブルごとの作成・読み取り・更新・削除（`CRUD`）表や、`テーブル.列` の値が空（NULL）になったときの流れも追えます。
- **コード・文書・チケット・画面を一つにつなぎます。** Jira チケット・Confluence ページ・Figma 画面と UI コードのつながりを保存し（ボタン文言や見出しから画面ファイルを探す機能も含む）、軽量なモデルで文書からルールや決定を抽出し、古い決定の一部だけを変えた決定（`amends`）や本番ブランチ・終了済みサービスも区別します。
- **作業日誌と教訓を残せます。** `anc log` で作業内容・決定・先送り事項・教訓を非公開で記録し、編集中のファイルに合う教訓や週次レポートをすぐに取り出せます。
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

`install.py --verify` は実行環境を検査し、一時フォルダーに小さな Wiki を作って回答に出典が出ることを確かめてから削除します。uv がこのフォルダーに `.venv` を作るほかは何もインストールせず、エージェントの設定も変更しません。

macOS と Linux では、サンプルなしでプログラム本体だけを 1 行でインストールできます。その場合はどのフォルダーからでも `anc` で質問できます。確認する内容や保存先、更新・削除の方法は[1 行インストールガイド（英語）](../guide/en/install.md)にあります。サンプルを試す場合は [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples) を取得してください。

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
```

AI エージェントもこの `anchorwiki` フォルダーで開いてください。すぐに質問できます。ほかのフォルダーでも使うには、[プラグインをインストール](../reference.md#플러그인으로-설치하기)してください（韓国語）。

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

## よく使う質問と機能

1 行インストールやプラグインで使う場合は、どのフォルダーからでも `anc <コマンド>` を実行します（リポジトリを clone した場合は `uv run scripts/<コマンド>.py`）。Claude Code、Codex CLI、Antigravity、Gemini CLI では普段の言葉でも呼び出せます。

**変更・削除の影響確認、テーブル CRUD、空値追跡**

```bash
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc answer "orders"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
```

**複数 Wiki の横断検索、連携・分割・移動**

```bash
anc answer --every-kb "환불 규정이 뭐야?"
anc answer --kb team-api --kb team-docs "이 티켓을 뭐가 막고 있어?"
```

一覧の Wiki は `anc peers` で管理し、別 Wiki の項目とは `anc link` でつなぎます。選んだ項目だけを新しい Wiki に切り出すには `anc split`、プロジェクト別 Wiki と統合 Wiki の間で構成を変えるには `anc move_wiki` を使います。

**非公開の作業日誌と教訓（`anc log`）**

```bash
anc log add done "[pay] 決済タイムアウトの再試行条件を整理"
anc log learn "重複受信で決済が二重計上された" "外部決済の Webhook は重複受信を先に弾く" --project pay --when "決済 Webhook を変更するとき" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log ask --when 7d
anc log report --week this
```

教訓は `anc log share` で自分の非公開 Wiki に共有できます。詳しくは[作業日誌ガイド（韓国語）](../work-log.md)にあります。

**短い回答、高速検索、環境チェック**

```bash
anc answer --max-bytes 4000 "환불 가능 기간은 어디서 검사해?"
anc query --quick "refund window"
anc query --global "환불"
anc doctor
```

標準では上位 5 件の抜粋と最大 20 行を表示します（全行は `--all-rows`）。`--quick` は語彙テーブルで場所を素早く探し、`--global` は `kb.toml` の `grouper` クラスターも含めて広く探します。プラグイン導入後は `anc install parsers --yes` を一度実行してパッケージを用意します。パックが読めない言語を自作スクリプトで取り込むソースは、`kb.toml` の `[own_reader]` に記載すると `check` で失敗扱いになりません。

## やりたいこと別のガイド

ガイドのページは英語です。1～5 は順につながっていて、架空の書店を例にしています。ナレッジベースを作る人は、順番に進めてください。質問するだけの人は、[既存のチームのナレッジベースに参加する](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base)、[質問する](../guide/en/ask.md)、[回答に付くマークの読み方](../guide/en/badges.md)だけで足ります。

1. [チームのナレッジベースを始める](../guide/en/start-a-team-kb.md)
2. [リポジトリを接続して地図を描く](../guide/en/connect-repositories.md)
3. [空いた箇所を埋める](../guide/en/fill-gaps.md)
4. [質問する](../guide/en/ask.md)
5. [変更のあとに追いつく](../guide/en/update.md)
6. [回答に付くマークの読み方](../guide/en/badges.md)
7. [ほかのツールのナレッジベースを取り込む](../guide/en/import-items.md)
8. [プロジェクトごとに Wiki を置くか、1 つにまとめるか](../guide/en/one-wiki-or-many.md)
9. [作業日誌と教訓を残す（韓国語）](../work-log.md)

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
| PHP·Laravel | `php` | 4.8 MB（ダウンロードサイズ） | PHP 8.2 以上と PHP 拡張 `mbstring`、`posix`、`tokenizer`。Windows 版 PHP には `posix` がないため、このサーバー（Phpactor）は macOS、Linux、WSL でのみ動作します。Windows では PHP をパーサーだけで読み、確認できない呼び出しはそのように記録します |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 系は 22.22.3 以上、24 系は 24.15 以上、または 26 以上 |
| Python | `python` | 19 MB | Node |

メモリーを最も多く使うのは Java 側です。公開されているサンプル 2 つ（Spring のサーバーと Angular の画面、コードファイル 335 個）の地図を初めて描いたときは、43.5 秒かかり、メモリーを最大で約 1.7 GB 使いました。これは 12 コア、メモリー 36 GB の Mac で一度だけ測った値です。何も変わっていない状態では、描き直しに 1.4 秒、質問 1 件に約 1 秒かかりました。

0.8.0と1.0.0以降のすべてのバージョンは、Windows、Linux、macOS のすべてで自動テストに合格してから公開します。それ以外のバージョンは、macOS で合格すれば公開します。会社の大きなリポジトリでどのくらい時間がかかるかは、まだ測っていません。

## どこまで確認したか

| | 読み取るもの |
|---|---|
| **公開されている実際のコードで確認済み** | 画面（TypeScript、Angular）のリクエストと Spring・Laravel サーバーとのつながり · FastAPI、NestJS、Express サーバーの API ルート · リポジトリ内の関数呼び出し（Vue テンプレートと React のイベントを含む） · Java（JDBC、JPA、Spring Data、MyBatis）と Laravel（Eloquent）が読み書きするテーブル · Python コード内の SQL · MySQL と PostgreSQL のテーブル定義 |
| **架空のサンプルでのみテスト** | Django、Flask-SQLAlchemy、SQLAlchemy、Prisma、TypeORM のテーブル · TypeScript コード内の SQL · Spring と Laravel のサーバーから他のサーバーへの HTTP リクエスト · RabbitMQ、Kafka、Amazon SQS、Laravel のジョブキュー · React Native アプリの画面と画面遷移（React Navigation、Expo Router） |

**関数とテーブルのつながり:** 公開サンプルで 251 件が見つかりました。AnchorWiki を開発している AI エージェントがコードと照合し、誤ったものはありませんでした。見落としたつながりは数えていません。

**AI が埋めた空き:** 公開サンプル 7 つから出た 57 件の空きを AI に任せました。AI は 53 件に回答し、4 件は根拠が足りないため空けたままにしました。53 件をあらかじめ決めておいた正解と比べたところ、誤りは 0 件でした。ただし 53 件は少ないため、誤りがないとは言い切れません。実際の誤り率が 5.5% 程度でも、53 件すべてが正しくなることはあり得ます。この 5.5% は測定値ではありません。57 件は無作為に選んだのではなく、各サンプルの一覧の先頭から取りました。同じ空きで一度試した後に AI への指示を改善したので、初めて見る問題での結果ではありません。

**誤った行を除くレビュー:** わざと混ぜた誤った行 10 件のうち、確定されたものはありませんでした。AI のレビューは 9 件を退け、1 件は根拠が足りないため保留しました。保留した 1 件は、アドレスが 2 つのサーバーに同じように当てはまるケースで、人が確認したときにだけ確定します。10 件は少ないため、誤った行が決して通らないとは言い切れません。

まだ読み取れないものもあります。地図が現在読むのは、TypeScript、JavaScript、Vue、Angular テンプレート、Java、PHP、Python です。Kotlin、Go、C# など、ほかの言語のファイルは、読まなかったファイルとして数えます。実行時に組み立てられる SQL とアドレス、Knex・Sequelize・Drizzle などのクエリツールも、まだ読み取れません。そのため、回答に根拠がなくても、その機能が存在しないという意味ではありません。読み取れる言語とツールは、少しずつ増やしていく予定です。

## 困ったとき

- **終了コード `4`:** リモートリポジトリを確認できませんでした。古い内容で回答せずに停止した状態です。メッセージに出たリポジトリに接続できるか確認してから、もう一度実行してください。
- **`check.py` が `empty input` で失敗する:** 新しいナレッジベースでは正常です。まだ空の項目を知らせています。
- **`UnknownIssuer` エラー:** 会社のセキュリティソフトが通信を検査している環境です。コマンドの前に `UV_SYSTEM_CERTS=1` を付けてください。Windows PowerShell では、先に `$env:UV_SYSTEM_CERTS = "1"` を実行します。`anc install parsers` が証明書エラーで失敗する場合は `anc install parsers --yes --system-certificates` を一度実行してください。
- **`map.py` が言語サーバーがないと言って停止する:** メッセージに出た `anc install ...` は、`uv run scripts/anc.py install ...` に置き換えて実行してください。手順は[地図を描く](../guide/en/connect-repositories.md)にあります。
- **`build.py` が停止する:** 誰かが `kb.db` を直接編集しています。メッセージに出たコピーを確認してください。内容を捨ててよければ、`build.py --discard-db-changes` を実行します。

## 標準で読めるものと、他のツールのつなぎ方

Git リポジトリのコード、文書、法令・規程、論文、Web ページの保存版を読みます。Figma、Confluence、Jira から内容を取り込むコネクタも入っています。他のツールのつなぎ方は、[詳しい設定と仕様](../reference.md#다른-도구-연결하기)（韓国語）を参照してください。

## さらに読む

以下の文書は韓国語です。

- [詳しい設定と仕様](../reference.md): エージェントごとのファイルとモデル、同期の設定、テーブル構造、Figma・Confluence・Jira
- [構成の説明](../architecture.md) · [構成図](../diagrams/kag-architecture.html) · [テーブル図](../reference.md#테이블-구조와-바꿔-쓰기) · [外部資料の規約](../conventions.md) · [作業日誌と教訓](../work-log.md)
- [変更履歴](../../CHANGELOG.md) · [コントリビューションガイド](../../CONTRIBUTING.md) · [セキュリティ問題の報告](../../SECURITY.md)

今後の予定は、知識の地図を目で見るためのデスクトッププログラム（Rust）、コネクタの追加（Notion、Linear、GitLab）、翻訳の拡充です。

## 実際に使ってみて

非公開プロジェクトの作業を率いるAIセッションからの報告です(2026-12-25)。2026年12月22日から以前のバージョンを、24日からは0.8.0を使っています。

**良かった点**

- **決めたことを忘れません。** 会話が要約されるたびに、前に決めたことをよく忘れていました。今は作業を指示する前に、まずウィキに尋ねます。74件の決定が、日付、決めた人、その人の言葉とともに残っています。
- **古い決定に誤って従いません。** 置き換えられた決定にはその印が付き、新しい決定につながります。
- **根拠をすぐに開けます。** リポジトリの文章にはファイル、行、コミットが、決定にはファイルと節が出ます。
- **すぐに見つかります。** `anc ask`で質問を1つ測ると1.3秒でした。元の文章が変わったかを確かめる時間を含み、AIが読んで答えを書く時間は含みません。
- **自作の道具をつなげられます。** 検索用データベースはSQLiteファイルなので、このセッションは同じウィキを読む小さな検索スクリプトも自分で作って使っています。

**手間がかかった点**

- 文章にない言葉で尋ねると、見つからないことがあります。そのため、人が使いそうな言葉を項目ごとに書いておきます。
- コミットした文章だけを読みます。決定を書くたびに、ウィキを作り直して確認する必要があります。

## AnchorWiki を作った理由

RAG は似て見える断片を持ってきて、もっともらしく作り話をすることがありました。資料を丸ごと入れる CAG は、資料が増えるほど費用も増えました。苦労して集めた知識が決まった形式なしに保存されるのも嫌でした。

2026年8月から研究を続けています。いろいろなやり方を試すうちに、[KAG（知識拡張生成）](https://github.com/openspg/kag)と似たものになりました。そこで KAG の長所を取り入れ、現在の Wiki の機能に加えました。実際に使ってよかった点を集めて作っています。

知識は決まった形式に合わなければ保存されず、回答にはどこから来た話かが付きます。確認されていないものは「미확인」（未確認）と記します。

仕事はまず静的解析ツールが行います。Git ハッシュなどで変わったものを見分け、必要なものを探しておくと、AI はその結果を読んで説明します。

今後は性能を高めながら、トークンの消費量とハルシネーション（AI が事実ではない答えを作り出すこと）を減らし続けていく予定です。

RAG、CAG との違いは[比較文書](../rag-vs-cag-vs-kag.md)にまとめています。以前の名前は KAG Wiki Harness です。

## 免責

AnchorWiki は現状のまま提供します。git に入れるファイルには、登録した文書やコードの本文は入りませんが、要約（原文の最初の文のことがあります）、名前、テーブルとカラムの説明、サーバーのアドレスなどは入ります。本文は各コンピューターのデータベースにあります（[何が入るか（英語）](../guide/en/start-a-team-kb.md#2-know-what-goes-into-the-repository)）。パスワードや鍵と判別した値を含む部分は除きますが、すべてを判別できるわけではなく、氏名や連絡先、その他の機密は取り除きません。何を入れ、誰に見せるかは、使う人が決め、責任を負います。公開リポジトリへの push を止める検査はミスを減らすためのもので、漏えいの防止を保証しません。

機密の漏えいを含め、AnchorWiki の使用によって生じた損害について、作者は法律が認める範囲で責任を負いません。正確な条件は [LICENSE](../../LICENSE) の「No Liability」に従います。

## ライセンス

- このリポジトリのライセンス: **[Elastic License 2.0](../../LICENSE)**。仕事や会社での利用も含めて、無料で使用、変更、再配布できます。ソースは公開されていますが、オープンソースライセンスではありません。正確な条件は `LICENSE` ファイルに従います。
  - **クラウドサービスとしての提供は不可:** AnchorWiki をホスティングサービスやマネージドサービスとして他の人に提供するには、有償のライセンスが必要です。GitHub で [ko-itbuddy](https://github.com/ko-itbuddy) にお問い合わせください。
  - **他の人に渡す場合:** ライセンスを添え、著作権表示とライセンス表示をそのまま残します。変更した場合は、そのことを書きます。
  - **Anthropic, PBC とその関連会社:** 有償のライセンスが必要です。
- 併せて使うツールのライセンス: [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
