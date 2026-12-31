# QR Redaction Pipeline

Blurs QR codes and barcodes in a batch of photos, then re-scans the saved files to check that none can still be read.

It was built for photos of a home storage system where every box carries a QR sticker pointing at a private address.
You can use it from the command line, or as an agent plugin (skill `redact-photos`).

## How it works

1. **Detect.** [QReader](https://github.com/Eric-Canas/QReader) (YOLO, finds codes too small or skewed to decode),
   [zbar](https://github.com/mchehab/zbar) (QR and 1-D barcodes) and OpenCV each scan the whole frame, then overlapping
   2, 4 and 6-way tiles. Small tiles are enlarged, which is what finds small stickers in a wide shot.
2. **Blur.** Each code is reduced to about five cells across, then smoothed, so there is no module pattern left to recover.
   The blur is solid over the whole code and fades out around it, with a little grain, so the patch blends into the photo.
3. **Check.** The JPEG is encoded, decoded and scanned again. New hits are blurred too. Anything that still decodes gets
   a solid fill. A photo that never comes out clean is reported and not written.
4. **Look.** Contact sheets for a check by eye, and a way to add boxes by hand.

Metadata, GPS included, is dropped. Only the capture time is kept.

## Use

Needs a [Modal](https://modal.com) account and CLI. Your photos are sent to your own Modal account for processing.

```bash
modal run scripts/redact_modal.py --indir originals --outdir redacted
scripts/review_sheets.sh redacted sheets        # needs ImageMagick 7
```

| Option | Meaning |
|---|---|
| `--state FILE` | Report kept between runs; photos already clean in it are skipped, matched by sha256 |
| `--only a.jpg,b.jpg` | Just these files |
| `--boxes FILE` | Regions to blur by hand: `{"a.jpg": [[x, y, w, h]]}` |
| `--redo` | Ignore the state file |
| `--grids 2,4,6` | Tile layouts to scan |

The report lists regions, detector confidence and whether each code was readable. It never stores what a code said.

## Tested on

98 photos of a home storage system, mostly 12 MP, on 2026-12-31: all 98 passed the re-scan. 310 regions were blurred in
65 photos; 31 of them were codes that could be read. It took 2,159 GPU-seconds on a T4, about USD 0.35 at USD 0.59 an
hour (compute only, not from a bill). Looking through the results turned up small stickers still visible in wide shots;
14 of the clearest were enlarged and tried 32 ways each with zbar and OpenCV, and none could be read.

The blend was softened later that day (wider fade, tighter opaque core) and tested on 3 of the 98: all passed the re-scan.

## Limits

- "ok" means nothing decodes and no detector sees an untreated code. A code that no detector notices is not caught, so
  look at the results before publishing. Curved or glossy product barcodes are the usual miss.
- Some plain dark stickers get blurred by mistake, and two copies of the same barcode side by side get one wide blur.
- Codes only: not faces, number plates or text. For one-off photos with a review screen, see
  [image-sanitiser](https://github.com/danielrosehill/image-sanitiser).

## Related work

[qrpyora-blur](https://github.com/Testausserveri/qrpyora-blur) (MIT) is a small tool that blurs the codes zbar can
read, and can limit itself to codes with given content. This project shares its zbar approach but no code, and adds
detection of codes that don't decode, tiling, and the re-scan.

## Install as a plugin

```
/plugin install qr-redaction --marketplace danielrosehill/Claude-Code-Plugins
```

MIT licence.
