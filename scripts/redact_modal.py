"""Blur every QR code and barcode in a folder of photos, then prove they can't be read. Runs on Modal.

    MODAL_PROFILE=<profile> modal run redact_modal.py --indir IN --outdir OUT [--only a.jpg,b.jpg] [--boxes boxes.json]

Detectors: QReader (YOLO, finds codes too small or skewed to decode), zbar (QR and 1-D barcodes), OpenCV.
They run on the whole frame and on overlapping tiles, so small codes on a wide shot are found.
Each hit is pixelated and blurred. The result is JPEG-encoded, decoded again and re-scanned: new hits are
blurred too, and any region that still decodes gets a solid fill. `clean` means the final saved bytes hold
no decodable code and no detection outside a treated region. A code no detector sees is NOT caught: review by eye.

--boxes: {"file.jpg": [[x, y, w, h], ...]} in pixels of the upright image, for things found by eye.
--state: report file kept between runs (default OUT/report.json); photos already clean in it are skipped, by sha256.
Writes the photos (metadata dropped, capture time kept) and the report. Decoded contents are never stored.
Exit code 1 if any photo is not clean.
"""
import json
import sys

import modal


def _bake():
    from qreader import QReader
    QReader(model_size="l")


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libzbar0", "libgl1", "libglib2.0-0")
    .pip_install("torch", "torchvision", "qreader", "pyzbar", "opencv-python-headless", "Pillow", "numpy")
    .run_function(_bake)
)
app = modal.App("image-redaction", image=image)


def _scan_one(rgb, reader):
    """[(polygon Nx2, decoded: bool, kind, confidence)] for one array."""
    import cv2
    import numpy as np
    from pyzbar import pyzbar

    hits = []
    for d in reader.detect(image=rgb) or []:
        hits.append((np.asarray(d["quad_xy"], float).reshape(-1, 2), False, "qr", float(d["confidence"])))
    for s in pyzbar.decode(rgb):
        r = s.rect
        if s.type.startswith("DATABAR") or max(r.width, r.height) < 8:
            continue  # zbar reads these out of plain texture (seen on ribbed crate walls)
        poly = np.array([(r.left, r.top), (r.left + r.width, r.top),
                         (r.left + r.width, r.top + r.height), (r.left, r.top + r.height)], float)
        if s.type == "QRCODE":
            if len(s.polygon) >= 4:
                poly = np.array([(p.x, p.y) for p in s.polygon], float)
        else:  # zbar often returns a thin line across a 1-D code: grow it to a plausible height
            c, size = poly.mean(0), np.ptp(poly, axis=0)
            half = np.maximum(size, 0.6 * size.max()) / 2
            poly = c + np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]) * half
        hits.append((poly, True, "qr" if s.type == "QRCODE" else "barcode", 1.0))
    try:
        ok, texts, pts, _ = cv2.QRCodeDetector().detectAndDecodeMulti(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        if ok:
            for t, q in zip(texts, pts):
                if t:  # its undecoded hits are mostly noise
                    hits.append((np.asarray(q, float).reshape(-1, 2), True, "qr", 1.0))
    except cv2.error:
        pass
    return hits


def _scan(rgb, reader, grids):
    """Whole frame plus one overlapping grid per entry; small tiles are enlarged so tiny codes are found."""
    import cv2
    import numpy as np

    h, w = rgb.shape[:2]
    hits = _scan_one(rgb, reader)
    for n in grids:
        th, tw = h / n, w / n
        for i in range(n):
            for j in range(n):
                y0, y1 = max(0, int((i - .15) * th)), min(h, int((i + 1.15) * th))
                x0, x1 = max(0, int((j - .15) * tw)), min(w, int((j + 1.15) * tw))
                tile = np.ascontiguousarray(rgb[y0:y1, x0:x1])
                z = max(1.0, 1280 / max(tile.shape[:2]))
                if z > 1:
                    tile = cv2.resize(tile, None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
                hits += [(p / z + np.array([x0, y0]), d, k, c) for p, d, k, c in _scan_one(tile, reader)]
    # Undecoded hits that are big in the frame are mostly crate ribs and lettering: a real code that size
    # decodes. Demand more confidence as they grow, and leave the biggest to the review by eye.
    def keep(t):
        rel = np.ptp(t[0], axis=0).max() / max(h, w)
        return t[1] or t[3] >= (0.2 if rel < 0.03 else 0.4 if rel < 0.045 else 0.75) and rel < 0.12
    return [t for t in hits if keep(t)]


def _cover(rgb, poly, solid=False):
    """Blur (or fill) a polygon. Fully opaque out to a margin around the code, then a long smooth fade into the photo."""
    import cv2
    import numpy as np

    h, w = rgb.shape[:2]
    c = poly.mean(0)
    core = cv2.convexHull((c + (poly - c) * (1.6 if solid else 1.15)).astype(np.float32)).reshape(-1, 2)
    size = max(8, int(np.ptp(core, axis=0).max()))
    fade = max(3, size // 5)  # width of the blend, all of it outside the code
    m = fade + 4
    x0, y0 = np.maximum(core.min(0).astype(int) - m, 0)
    x1, y1 = np.minimum(core.max(0).astype(int) + m, [w, h])
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    roi = rgb[y0:y1, x0:x1].copy()
    rh, rw = roi.shape[:2]
    mask = np.zeros((rh, rw), np.uint8)
    cv2.fillConvexPoly(mask, np.round(core - [x0, y0]).astype(np.int32), 255)
    if solid:
        smudge, alpha = np.full_like(roi, np.median(roi[mask > 0], axis=0)), mask / 255.0
    else:
        cells = (max(1, round(rw / size * 5)), max(1, round(rh / size * 5)))  # about 5 cells per code
        pix = cv2.resize(cv2.resize(roi, cells, interpolation=cv2.INTER_AREA), (rw, rh),
                         interpolation=cv2.INTER_LINEAR)
        k = (size // 6) | 1
        smudge = cv2.GaussianBlur(pix, (k, k), 0).astype(np.float32)
        # Photo grain, random and so carrying nothing of the code: a perfectly smooth patch is what catches the eye.
        smudge += np.random.default_rng().normal(0, 2.0, (rh, rw, 1))
        # Smoothstep on the distance from the opaque core.
        d = np.clip(1 - cv2.distanceTransform(255 - mask, cv2.DIST_L2, 5) / fade, 0, 1)
        alpha = d * d * (3 - 2 * d)
    mix = smudge * alpha[..., None] + roi * (1 - alpha[..., None])
    rgb[y0:y1, x0:x1] = np.clip(mix, 0, 255).astype(np.uint8)


@app.cls(gpu="T4", timeout=600, max_containers=8, scaledown_window=10)
class Redactor:
    @modal.enter()
    def load(self):
        from qreader import QReader
        self.reader = QReader(model_size="l", min_confidence=0.2)

    @modal.method()
    def run(self, name, data, grids, boxes):
        import io
        import time
        import cv2
        import numpy as np
        from PIL import Image, ImageOps

        t0 = time.time()
        src = Image.open(io.BytesIO(data))
        when = src.getexif().get_ifd(0x8769).get(0x9003) or src.getexif().get(0x0132)
        rgb = np.array(ImageOps.exif_transpose(src).convert("RGB"))
        png = name.lower().endswith(".png")

        def encode():
            buf, im = io.BytesIO(), Image.fromarray(rgb)
            if png:
                im.save(buf, "PNG")
            else:
                ex = Image.Exif()
                if when:
                    ex[0x0132] = when
                    ex.get_ifd(0x8769)[0x9003] = when
                im.save(buf, "JPEG", quality=92, exif=ex)
            return buf.getvalue()

        covered = np.zeros(rgb.shape[:2], bool)
        report = {"name": name, "size": [rgb.shape[1], rgb.shape[0]], "regions": [], "manual": len(boxes)}

        def treat(poly, decoded, kind, conf=1.0, solid=False):
            _cover(rgb, poly, solid)
            m = np.zeros(covered.shape, np.uint8)
            c = poly.mean(0)
            cv2.fillConvexPoly(m, cv2.convexHull((c + (poly - c) * 1.2).astype(np.int32)), 1)
            covered[m > 0] = True
            report["regions"].append({"box": [int(v) for v in (*poly.min(0), *np.ptp(poly, axis=0))],
                                      "kind": kind, "confidence": round(conf, 2), "readable": decoded, "solid": solid})

        def is_covered(poly):
            # by area, not centre: a tile edge can cut a code, and the full hit must still be blurred
            m = np.zeros(covered.shape, np.uint8)
            cv2.fillConvexPoly(m, cv2.convexHull(poly.astype(np.int32)), 1)
            return covered[m > 0].mean() > 0.9 if m.any() else True

        for x, y, w, h in boxes:
            treat(np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], float), False, "manual")
        out, clean, first = None, False, True
        for _ in range(5):
            out = encode()
            seen = np.array(Image.open(io.BytesIO(out)).convert("RGB"))
            hits = sorted(_scan(seen, self.reader, grids), key=lambda t: -t[1])  # readable ones first
            todo = []
            for poly, decoded, kind, conf in hits:
                if not is_covered(poly):
                    treat(poly, decoded, kind, conf)
                    todo.append(poly)
                elif decoded and first:  # same code seen again by another detector or tile
                    _cover(rgb, poly)
                    todo.append(poly)
                elif decoded:
                    treat(poly, decoded, kind, conf, solid=True)
                    todo.append(poly)
            first = False
            if not todo:
                clean = True
                break
        report["clean"] = clean
        return report, out, round(time.time() - t0, 1)


@app.local_entrypoint()
def main(indir: str, outdir: str, grids: str = "2,4,6", only: str = "", boxes: str = "", state: str = "",
         redo: bool = False):
    import hashlib
    from pathlib import Path

    exts = {".jpg", ".jpeg", ".png", ".webp"}
    want = set(filter(None, only.split(",")))
    everything = [p for p in sorted(Path(indir).iterdir()) if p.is_file()]
    skipped = [p.name for p in everything if p.suffix.lower() not in exts]
    files = [p for p in everything if p.suffix.lower() in exts and (not want or p.name in want)]
    manual = json.loads(Path(boxes).read_text()) if boxes else {}
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    rp = Path(state) if state else out / "report.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    report = json.loads(rp.read_text()) if rp.exists() else {}
    sha = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if not redo and not want:
        old = {r["sha256"] for r in report.values() if r["clean"]}
        files = [p for p in files if sha[p.name] not in old or p.name in manual]
    jobs = [(p.name, p.read_bytes(), [int(g) for g in grids.split(',')], manual.get(p.name, [])) for p in files]
    done = 0
    for r, data, secs in Redactor().run.starmap(jobs, order_outputs=False):
        name = r["name"] if r["name"].lower().endswith((".jpg", ".jpeg", ".png")) else r["name"] + ".jpg"
        target = out / name
        if r["clean"]:
            target.write_bytes(data)
        else:
            target.unlink(missing_ok=True)  # never leave a readable copy among the redacted ones
        r["seconds"], r["sha256"] = secs, sha[r["name"]]
        report[r["name"]] = r
        done += 1
        n = len(r["regions"])
        print(f"{'ok  ' if r['clean'] else 'FAIL'} {r['name']}: {n} region(s), "
              f"{sum(x['readable'] for x in r['regions'])} readable, {sum(x['solid'] for x in r['regions'])} solid")
    rp.write_text(json.dumps(report, indent=1))
    bad = [p.name for p in files if not report.get(p.name, {}).get("clean")]
    print(json.dumps({"photos": done, "expected": len(files), "not_clean": bad, "skipped_files": skipped}))
    if bad or done != len(files):
        sys.exit(1)
