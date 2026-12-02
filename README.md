# Karaoke AI Studio — Local V0.5 prototype

Windows, Python 3.11 64-bit, FFmpeg with libass and libx264 on PATH. Run setup.bat then start.bat. The first installation and model downloads require internet; subsequent processing is local if models are cached. No Supabase, API key, Vercel or Kaggle required.

1. Select licensed music (MP3/WAV/M4A/MP4/FLAC) and optionally an image you have rights to use.
2. Confirm rights. Analyze: Demucs separates vocal/beat, faster-whisper recognizes Vietnamese words and estimates timestamps on CPU.
3. Open project folder, inspect and edit words.json (start/end in seconds, word text). Save UTF-8.
4. Choose 16:9 or 9:16 and render MP4. Outputs are in projects/<id> (beside studio.py).

Prototype limitations: CPU only, one active project per app session, no project reopening or built-in lyric editor, no tone adjustment, no audio preview, no automatic publishing. Recognition of sung Vietnamese and word timing are not guaranteed. No actual Windows end-to-end test performed. Keep the main branch and existing Supabase data unchanged. Only process content you have permission to use; separation does not clear music or lyric rights.

## YouTube source
Paste a single HTTPS YouTube video, Shorts or youtu.be link into the YouTube field. It takes priority over a local file. Confirm that both the rights holder and platform terms permit downloading and processing. yt-dlp downloads the permitted audio and FFmpeg converts it to WAV; source.json records video URL, title and channel. No playlist, authentication or restriction bypass is implemented. If downloading fails or is not permitted, clear the URL and select an authorized local file. Run setup.bat again after updating. YouTube extraction is not yet tested end-to-end and can break when the service changes.

## V0.6 graphical progress
After setup, double-click KaraokeStudio.vbs to launch without CMD. The UI displays stage progress (where measurable), elapsed time and logs. Full logs are stored in each project as processing.log. Keep the app open while processing. Windows end-to-end testing is pending.

## V0.7 reference lyrics
Open a completed project, confirm rights, click Nhập / chỉnh lời chuẩn và đồng bộ. Paste UTF-8 lyrics or import TXT, LRC, SRT or word JSON. TXT uses sequence matching against existing Whisper timestamps and interpolates unmatched words (minimum 25% match); this is not acoustic forced alignment. LRC/SRT distribute word times evenly within cue intervals. Review timing, particularly repeats and long notes. Original words.json is retained; words.reference.json is preferred when rendering. No new dependencies. Windows testing pending.

## V0.9 — Vietnamese singing alignment (experimental)
Existing Windows installations: run setup_v09.bat once, then KaraokeStudio.vbs. Open a completed project with source.wav, beat.wav, vocals and words.json. Import complete TXT lyrics and select CTC nhạc Việt (noncommercial evaluation only) or VietLyrics. CTC uses the checkpoint from https://huggingface.co/nguyenvulebinh/lyric-alignment (CC BY-NC 4.0), a compatible local architecture and TorchAudio forced_align, not the original author's full prediction pipeline. VietLyrics uses https://huggingface.co/kelvinbksoh/whisper-small-vietnamese-lyrics-transcription (Apache 2.0 model card) and text matching. Models download on first use; CPU only. Alignment report flags heuristic outliers; it cannot establish accuracy or detect missing lyrics in the supplied reference. Timing editor can audition selected words via ffplay. Keep previous result backup. Model compatibility, speed and singing accuracy have not been tested end-to-end on Windows. Do not use noncommercial model outputs for affiliate production without permission.

## V1.2 local publication preparation
Logo vector HoangMy Karaoke (fixed wordmark, animated equalizer) is enabled by default. In timeline > Thiết kế toggle logo, choose top left/right and size, then save. Both exports include it. This vector is a simplified fallback, not the original microphone artwork. Dashboard > Xuất bản / tài khoản V1.2 saves editable title, description, hashtags, creates a still thumbnail from an existing MP4 and stores channel names/IDs. API portal links only; OAuth and automated posting are not implemented. No new packages. Windows end-to-end tests pending.
