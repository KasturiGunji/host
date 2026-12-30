# GenAI Radio

This folder contains the full GenAI Radio Streamlit application. The original dashboard, news desk, podcast transcript, quiz, results, account system, SQLite history, and orange theme are retained.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Audio generation

Podcast MP3 generation uses Microsoft Edge neural text-to-speech first, with Google gTTS as a fallback. Audio is cached by transcript and language to reduce repeated requests. Both providers require an internet connection; neither is an offline speech engine.

## Deploy

Commit `app.py`, `requirements.txt`, and `packages.txt` to the GitHub repository connected to Streamlit Community Cloud.
