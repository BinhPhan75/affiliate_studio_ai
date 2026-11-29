# Karaoke AI Studio — Local V0.5 prototype

Windows, Python 3.11 64-bit, FFmpeg with libass and libx264 on PATH. Run setup.bat then start.bat. The first installation and model downloads require internet; subsequent processing is local if models are cached. No Supabase, API key, Vercel or Kaggle required.

1. Select licensed music (MP3/WAV/M4A/MP4/FLAC) and optionally an image you have rights to use.
2. Confirm rights. Analyze: Demucs separates vocal/beat, faster-whisper recognizes Vietnamese words and estimates timestamps on CPU.
3. Open project folder, inspect and edit words.json (start/end in seconds, word text). Save UTF-8.
4. Choose 16:9 or 9:16 and render MP4. Outputs are in %USERPROFILE%\KaraokeStudio\projects\<id>.

Prototype limitations: CPU only, one active project per app session, no project reopening or built-in lyric editor, no tone adjustment, no audio preview, no automatic publishing. Recognition of sung Vietnamese and word timing are not guaranteed. No actual Windows end-to-end test performed. Keep the main branch and existing Supabase data unchanged. Only process content you have permission to use; separation does not clear music or lyric rights.
