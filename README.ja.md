# AnkiのためのAniwaffle Voice

[English](README.md)

[Anki](https://apps.ankiweb.net)で選んだノートに、[Aniwaffle](https://aniwaffle.com)の声を付けます。

- **英語も日本語も同じ声で読み上げます。**
- **感情やささやき声、効果音も。** [感情・音声タグ](https://aniwaffle.com/docs/ja/emotion-tags)を使って、`<happy>おかえり！</happy>` や `<whispering>Welcome back.</whispering>` のように書けます。
- **学習用のカードに合わせた読み上げ。** `漢字[かんじ]`のようなふりがな、書式、穴埋めの記号は読み上げません。
- **音声はコレクションに保存。** オフラインで再生でき、カードと一緒にスマートフォンにも同期されます。

パソコン版のAnki 25.09.2以降が必要です。動作確認済みの環境は、Linux版のAnki 26.11です。

## インストール

1. [`aniwaffle-voice.ankiaddon`](https://github.com/NaryaAI/anki-aniwaffle/releases/latest/download/aniwaffle-voice.ankiaddon)をダウンロードします。
2. Ankiで**ツール** > **アドオン**を開き、**ファイルからインストール...** を押してファイルを選びます。
3. Ankiを再起動します。

## 使い方

1. [AniwaffleのAPIキー](https://aniwaffle.com/app/keys)を作ります。
2. **カード管理**でノートを選び、**ノート** > **Add Aniwaffle audio...** を開きます。初回はキーを貼り付け、**Save key**を押します。アドオンの画面は英語です。
3. 読み上げるフィールドと、カードに表示される保存先のフィールドを選びます。両方とも同じフィールドで構いません。初期設定のボイスはKohanaです。
4. **Listen to one first** で1件試聴できます。**Read … notes** を押すと、画面に表示された件数のノートに音声が付きます。

**カード管理**で「元に戻す」を使うと、ノートに追加した音声を取り消せます。処理中にほかの編集をした場合は、取り消す操作を一つずつ確認してください。

## クレジット

音声の生成には、Aniwaffleのプランのクレジットを使います。

- 初めて試聴するときにクレジットを使います。同じウィンドウでテキスト、ボイス、モデルを変えずに再度試聴したり、ノートに音声を付けたりするときは、試聴した音声を再利用します。
- 保存先のフィールドにすでに音声があるノートは飛ばします。**Replace audio that is already there** をオンにすると、確認のうえ、自分で録音した音声も含めて置き換えます。再度クレジットがかかることがあります。
- **新しい音声を保存できなかったノートだけを選び直してください。** Ankiを閉じずに、同じAPIキー、テキスト、ボイス、モデルでもう一度実行します。最初のリクエストから24時間以内で、Aniwaffleに音声が残っていれば、追加のクレジットはかかりません。
- 音声の保存期限が切れている場合は、再度クレジットがかかることがあります。**Read … notes** の実行時にこのメッセージが出たら、表示された検索式を**カード管理**の検索欄に貼り付けると、対象のノートを確認できます。

通常のFreeプランは個人利用向けで、ノート1件につき500文字まで読み上げます。販売または公開するデッキにはKohana、Miharu、Shihoのいずれかを選び、[音声を作る時点の利用条件](https://aniwaffle.com/docs/ja/api-reference#billing)を確認してください。

## プライバシー

キーと、各ノートのテキスト、ボイス、モデルを`aniwaffle.com`だけに送ります。`X-Aniwaffle-Client: anki/0.1.0`というヘッダーでアドオン名を伝えます。キーは、このパソコンのAnkiのアドオンフォルダに平文で保存されます。同期はされません。Aniwaffleの[プライバシーポリシー](https://aniwaffle.com/privacy)もご覧ください。

## 開発

```bash
pip install requests anki
python3 tests/test_addon.py   # キーもネットワークも不要
./build.sh                    # dist/aniwaffle-voice.ankiaddonを作る
```

## ライセンス

[MIT](LICENSE)です。作った音声には、ボイスのライセンスとAniwaffleのプランの条件が適用されます。
