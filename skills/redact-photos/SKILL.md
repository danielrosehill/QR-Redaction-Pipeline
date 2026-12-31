---
name: redact-photos
description: Blur every QR code and barcode in a folder or photo album before sharing, re-scan the results to check none still reads, and keep redacted copies apart from the originals. Use on "blur the QR codes in these photos", "redact this album", "make these photos safe to publish".
---

# Redact photos

Publish only files from the output folder. Originals never go into a repo, a stock site or a post.

1. **Collect** the photos in one folder. For a Google Photos album: the `google-photos` plugin, or Download all in a
   signed-in browser. Check the count against the album.
2. **Look at the originals:** `${CLAUDE_PLUGIN_ROOT}/scripts/review_sheets.sh IN SHEETS`, then read each sheet. This
   pipeline handles codes only. List any faces, addresses, cards or documents for the user once, and let them decide.
3. **Tell the user** the photos will be sent to their own Modal account, how many there are, and the estimated cost
   (README). Get a yes for a big batch; try a handful of varied ones first.
4. **Redact:**
   `modal run ${CLAUDE_PLUGIN_ROOT}/scripts/redact_modal.py --indir IN --outdir OUT --state STATE.json`
   Keep STATE.json in the user's data folder: photos already clean in it are skipped next time. Exit 1 means at least
   one photo is not clean; it is not written to OUT.
5. **Review OUT by eye** with `review_sheets.sh`. For a missed code, write `{"file.jpg": [[x, y, w, h]]}` (pixels of the
   upright image) to a JSON file and rerun with `--boxes FILE --only file.jpg --redo`.
6. **Deliver** OUT, for example to a separate "Redacted" album. Keep a note of what was published where.
