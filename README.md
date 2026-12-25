# Aniwaffle Voice for Anki

[日本語](README.ja.md)

Adds an [Aniwaffle](https://aniwaffle.com) voice to the notes you select in [Anki](https://apps.ankiweb.net).

- **One voice for English and Japanese.** Your cards sound like the same person in both.
- **Emotion, whispers and sounds.** Try [voice tags](https://aniwaffle.com/docs/emotion-tags) such as `<happy>おかえり！</happy>` or `<whispering>Welcome back.</whispering>`.
- **Made for study cards.** Furigana such as `漢字[かんじ]`, formatting and cloze marks are left out.
- **Saved in your collection.** The audio plays offline and syncs to your phone with your cards.

Needs Anki 25.09.2 or later on a computer. Tested with Anki 26.11 on Linux.

## Install

1. Download [`aniwaffle-voice.ankiaddon`](https://github.com/NaryaAI/anki-aniwaffle/releases/latest/download/aniwaffle-voice.ankiaddon).
2. In Anki, open **Tools** > **Add-ons** > **Install from file...** and choose the file.
3. Restart Anki.

## Use

1. Create an [Aniwaffle API key](https://aniwaffle.com/app/keys).
2. In **Browse**, select your notes and open **Notes** > **Add Aniwaffle audio...**. The first time, paste the key and select **Save key**.
3. Choose the field to read and a destination field shown on your card. You can use the same field for both. The default voice is Kohana.
4. **Listen to one first** previews one note. **Read … notes** adds audio to the notes counted in the window.

Use **Undo** in **Browse** to remove the added audio from notes. If you made other edits during the run, check each undo step.

## What is charged

Speech uses the credits of your Aniwaffle plan.

- A new preview uses credits. In the same window, **Listen to one first** and **Read … notes** reuse it for the same text, voice and model.
- Notes with audio in the destination field are skipped. **Replace audio that is already there** asks before replacing it, including your own recordings. Replacing saved audio can cost credits again.
- **Retry only notes whose new audio wasn’t saved.** Keep Anki open and use the same notes, API key, text, voice and model. Within 24 hours of the original request, Aniwaffle can return the original audio without another charge if it’s still available.
- If the audio has expired, trying again can cost credits again. If this happens during **Read … notes**, paste the search shown in the window into **Browse** to find the affected notes.

The standard Free plan is for personal use and reads up to 500 characters per note. For a deck you sell or publish, choose Kohana, Miharu or Shiho and check your [eligibility when you make the audio](https://aniwaffle.com/docs/api-reference#billing).

## Privacy

The add-on sends your key and the text, voice and model of each note to `aniwaffle.com` only. The header `X-Aniwaffle-Client: anki/0.1.0` names the add-on. Your key is stored as plain text in Anki's add-on folder on this computer. It is not synced. See Aniwaffle's [privacy policy](https://aniwaffle.com/privacy).

## Development

```bash
pip install requests anki
python3 tests/test_addon.py   # no key and no network needed
./build.sh                    # writes dist/aniwaffle-voice.ankiaddon
```

## License

[MIT](LICENSE). The audio you make follows the licence of the voice and your Aniwaffle plan.
