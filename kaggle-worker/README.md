# Kaggle AI Worker V0.4.2

Pilot batch integration, not a persistent GPU server. Use only within Kaggle quota and applicable terms. Keep inputs and kernels private; verify model and platform commercial-use permissions before publishing.

## Setup (existing project)

1. Open Supabase SQL Editor and run only supabase/kaggle_queue_v042.sql. Do not rerun the original schema.
2. Deploy latest main on Vercel. Step 5 now shows a queue button and status.
3. Download latest bridge.py, worker.py and queue_agent.py into the same local folder, e.g. D:\AnimalAI\kaggle_bridge. Use the Python environment where Kaggle CLI authentication already works.
4. Install requests if absent:
   D:\AV001_Local_AI_Test\.venv\Scripts\python.exe -m pip install requests
5. In the web app, select one scene with an approved image and enqueue it.
6. In CMD:
   cd /d D:\AnimalAI\kaggle_bridge
   D:\AV001_Local_AI_Test\.venv\Scripts\python.exe queue_agent.py

Enter Supabase Project URL and anon/publishable key (same project as Vercel), and your Animal Affiliate Studio email/password when prompted. Never use service_role or secret key. Password is not stored. Optional environment variables SUPABASE_URL and SUPABASE_ANON_KEY avoid entering project settings each time. This preview reads the queue only; no upload or GPU consumption.

7. To claim and submit one queued batch:
   D:\AV001_Local_AI_Test\.venv\Scripts\python.exe queue_agent.py --submit

The agent uses normal user authentication, claims atomically via conditional status update, checks approved images and project ownership, prepares a private Kaggle dataset and script, runs one batch, downloads MP4s, imports results into studio-media and assets as unapproved. Existing video filenames get new revisions. One batch per invocation, not a background service. Keep CMD open while running. Refresh project assets in browser after completion. Do not enter credentials in source code.

## Recovery

Do not blindly retry failed/uncertain runs. Find the Kaggle ref in queue detail or the local runs directory. Inspect kernels status/output and local batch-report.json before closing a needs_review batch. If interrupted during execution, a running batch can remain locked; after confirming no active Kaggle job, an administrator can resolve it in the database. Partial results may have been imported; do not duplicate them. Private datasets/kernels remain on Kaggle until removed manually. Delete obsolete resources only after checking outputs.

## Manual fallback V0.4.1

Export Kaggle_batch.zip in Step 5. Run bridge.py "%USERPROFILE%\Downloads\Kaggle_batch.zip" for dry run; append --submit to launch. Results are under runs/<batch_id>/output and can be imported manually.

## Limits

One GPU used by worker; no 24/7 idle sessions or bypassing quotas. No service-role key. No new API generation fees, subject to free quota. This version has not been live-tested against the user's Supabase/Kaggle project or built on Vercel yet. No changes to existing tables. The old pulled notebook was not supplied; worker is based on the successful commands in the conversation.
