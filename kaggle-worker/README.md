# Kaggle AI Worker V0.4.1

Pilot integration, not a persistent GPU server. Use only within Kaggle quota and applicable terms. Keep input datasets and kernels private; verify model and platform commercial-use permissions before publishing.

1. Download bridge.py and worker.py from this directory into the same local folder, e.g. D:\AnimalAI\kaggle_bridge.
2. In Animal Affiliate Studio Step 5, select scenes with approved images and export Kaggle_batch.zip. Do not use confidential images unless authorized to upload to Kaggle.
3. From Windows CMD:
   cd /d D:\AnimalAI\kaggle_bridge
   D:\AV001_Local_AI_Test\.venv\Scripts\python.exe bridge.py "%USERPROFILE%\Downloads\Kaggle_batch.zip"
4. Inspect the prepared batch (dry run, no upload). To actually submit, repeat with --submit. Start with one scene.
5. Bridge creates a uniquely named private dataset and kernel, waits for completion, downloads output to runs/<batch_id>/output. If status/polling fails, inspect Kaggle before submitting again. A new submission creates a new batch and consumes GPU quota.
6. Check batch-report.json; upload successful MP4s to the correct project via Step 5 existing video importer. Do not approve until reviewed. Existing videos are not overwritten by the bridge.
7. Delete obsolete private datasets/kernels through Kaggle UI when no longer needed.

Uses existing local Kaggle authentication; no tokens required in source code. Do not publish runs/ or credentials. Model cache /tmp is ephemeral. One GPU used, one model load per run. Browser export and final upload are manual in this version. No Supabase schema change. No tested live batch yet. If dependencies fail, capture logs; don't repeatedly submit. The old pulled notebook was not supplied; worker is based on the successful commands in the conversation.
