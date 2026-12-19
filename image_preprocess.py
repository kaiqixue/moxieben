"""Local worksheet image preprocessing: paper auto-crop and handwriting ink enhancement.

Never overwrites original uploaded photos; returns enhanced PNG bytes plus exact
crop/scale metadata so any returned bounding boxes map cleanly back to the original.
"""
import io
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

try:
    import numpy as np
except ImportError:  # pragma: no cover - numpy is optional
    np = None


def _detect_paper_box(image):
    """Detect bright low-saturation worksheet paper bounds inside a desk photo."""
    orig_w, orig_h = image.size
    if orig_w < 120 or orig_h < 120:
        return (0, 0, orig_w, orig_h), False

    thumb_max = 240
    scale = min(1.0, thumb_max / max(orig_w, orig_h))
    tw = max(1, int(round(orig_w * scale)))
    th = max(1, int(round(orig_h * scale)))
    small = image.resize((tw, th), Image.Resampling.BILINEAR)

    if np is not None:
        arr = np.asarray(small, dtype=np.int16)
        mx = arr.max(axis=2)
        mn = arr.min(axis=2)
        sat = mx - mn
        luma = (arr[:, :, 0] * 3 + arr[:, :, 1] * 6 + arr[:, :, 2]) // 10
        mask = (luma >= 140) & (sat <= 48)
        row_ratio = mask.mean(axis=1)
        col_ratio = mask.mean(axis=0)
        ys = np.where(row_ratio >= 0.22)[0]
        xs = np.where(col_ratio >= 0.22)[0]
        if len(ys) < 4 or len(xs) < 4:
            return (0, 0, orig_w, orig_h), False
        x0, x1 = int(xs[0]), int(xs[-1]) + 1
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
    else:
        px = small.load()
        row_hits = []
        col_counts = [0] * tw
        for y in range(th):
            hits = 0
            for x in range(tw):
                r, g, b = px[x, y]
                mx = max(r, g, b)
                mn = min(r, g, b)
                luma = (r * 3 + g * 6 + b) // 10
                if luma >= 140 and (mx - mn) <= 48:
                    hits += 1
                    col_counts[x] += 1
            if hits / tw >= 0.22:
                row_hits.append(y)
        col_hits = [x for x, c in enumerate(col_counts) if c / th >= 0.22]
        if len(row_hits) < 4 or len(col_hits) < 4:
            return (0, 0, orig_w, orig_h), False
        x0, x1 = col_hits[0], col_hits[-1] + 1
        y0, y1 = row_hits[0], row_hits[-1] + 1

    # Add 2% safety margin so handwriting near margins is never clipped.
    pad_x = max(2, int(round(tw * 0.02)))
    pad_y = max(2, int(round(th * 0.02)))
    x0 = max(0, x0 - pad_x)
    y0 = max(0, y0 - pad_y)
    x1 = min(tw, x1 + pad_x)
    y1 = min(th, y1 + pad_y)

    area_ratio = ((x1 - x0) * (y1 - y0)) / float(tw * th)
    if area_ratio < 0.30 or area_ratio > 0.96:
        return (0, 0, orig_w, orig_h), False

    left = max(0, int(round(x0 / scale)))
    top = max(0, int(round(y0 / scale)))
    right = min(orig_w, int(round(x1 / scale)))
    bottom = min(orig_h, int(round(y1 / scale)))
    if right - left < 80 or bottom - top < 80:
        return (0, 0, orig_w, orig_h), False
    return (left, top, right, bottom), True


def _boost_colored_ink(image):
    """Darken blue/colored pen handwriting slightly so strokes pop against black printed parentheses."""
    if np is None:
        return image
    rgb = np.asarray(image, dtype=np.float32)
    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    sat = mx - mn
    luma = rgb[:, :, 0] * 0.3 + rgb[:, :, 1] * 0.6 + rgb[:, :, 2] * 0.1
    ink_mask = ((sat >= 24.0) & (rgb[:, :, 2] > rgb[:, :, 0] + 10.0) & (luma < 225.0)) | ((sat >= 36.0) & (luma < 200.0))
    if float(ink_mask.mean()) < 0.0015:
        return image
    out = rgb.copy()
    out[ink_mask] = np.clip(out[ink_mask] * 0.72, 0.0, 255.0)
    return Image.fromarray(out.astype(np.uint8), mode='RGB')


def _enhance_ink(image, *, boost_colored_ink=False):
    """Normalize uneven paper shadows and sharpen handwritten English ink."""
    w, h = image.size
    if np is not None and w >= 64 and h >= 64:
        gray = image.convert('L')
        bw = max(8, w // 8)
        bh = max(8, h // 8)
        bg = gray.resize((bw, bh), Image.Resampling.BILINEAR).filter(
            ImageFilter.GaussianBlur(radius=4)
        ).resize((w, h), Image.Resampling.BILINEAR)
        rgb = np.asarray(image, dtype=np.float32)
        bg_arr = np.maximum(np.asarray(bg, dtype=np.float32), 48.0)
        # Blend 65% shadow-normalized + 35% original to preserve subtle strokes & avoid harsh artifacts.
        norm = np.clip(rgb * (242.0 / bg_arr[:, :, None]), 0.0, 255.0)
        blended = np.clip(norm * 0.65 + rgb * 0.35, 0.0, 255.0).astype(np.uint8)
        out = Image.fromarray(blended, mode='RGB')
    else:
        out = ImageOps.autocontrast(image, cutoff=1)
    if boost_colored_ink:
        out = _boost_colored_ink(out)
    out = ImageEnhance.Contrast(out).enhance(1.15)
    out = ImageEnhance.Sharpness(out).enhance(1.15)
    return out


def preprocess_worksheet(source, *, crop_paper=True, enhance_ink=True, boost_colored_ink=False, max_dim=2200):
    """Return (png_bytes, meta) for OCR/VLM input without altering original file."""
    raw = source.read_bytes() if isinstance(source, Path) else (
        Path(source).read_bytes() if isinstance(source, str) else bytes(source)
    )
    with Image.open(io.BytesIO(raw)) as opened:
        image = ImageOps.exif_transpose(opened).convert('RGB')
        orig_w, orig_h = image.size
        box, cropped = _detect_paper_box(image) if crop_paper else ((0, 0, orig_w, orig_h), False)
        if cropped:
            image = image.crop(box)
        crop_w, crop_h = image.size
        if max_dim and max(crop_w, crop_h) > max_dim:
            image.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out_w, out_h = image.size
        if enhance_ink:
            image = _enhance_ink(image, boost_colored_ink=boost_colored_ink)
        buf = io.BytesIO()
        image.save(buf, format='PNG', optimize=True)
        meta = dict(
            orig_width=orig_w,
            orig_height=orig_h,
            crop_box=list(box),
            cropped=cropped,
            enhanced=bool(enhance_ink),
            out_width=out_w,
            out_height=out_h,
            scale_x=crop_w / float(out_w),
            scale_y=crop_h / float(out_h),
            preprocessed=bool(cropped or enhance_ink),
        )
        return buf.getvalue(), meta


def build_strip_collage(strip_pngs, *, gap=20, max_width=1800):
    """Stack high-res local question strips vertically into one crisp PNG for single-call VLM reread."""
    if not strip_pngs:
        return b''
    imgs = []
    for raw in strip_pngs:
        with Image.open(io.BytesIO(raw)) as opened:
            im = opened.convert('RGB')
            w, h = im.size
            if w > max_width:
                nh = max(1, int(round(h * (max_width / float(w)))))
                im = im.resize((max_width, nh), Image.Resampling.LANCZOS)
            elif w < 900:
                scale = min(1.5, 900.0 / float(max(1, w)))
                im = im.resize((int(round(w * scale)), max(1, int(round(h * scale)))), Image.Resampling.LANCZOS)
            imgs.append(im)
    if len(imgs) == 1:
        buf = io.BytesIO()
        imgs[0].save(buf, format='PNG', optimize=True)
        return buf.getvalue()
    canvas_w = max(im.size[0] for im in imgs)
    canvas_h = sum(im.size[1] for im in imgs) + gap * (len(imgs) - 1)
    canvas = Image.new('RGB', (canvas_w, canvas_h), (255, 255, 255))
    y = 0
    for idx, im in enumerate(imgs):
        canvas.paste(im, (0, y))
        y += im.size[1]
        if idx < len(imgs) - 1:
            # Draw a subtle dark horizontal divider so VLM never merges adjacent strips.
            bar_y = y + gap // 2
            bar = Image.new('RGB', (canvas_w, 2), (140, 140, 150))
            canvas.paste(bar, (0, bar_y))
            y += gap
    buf = io.BytesIO()
    canvas.save(buf, format='PNG', optimize=True)
    return buf.getvalue()


def map_box_to_original(box, meta):
    """Map [x1, y1, x2, y2] from preprocessed image coordinates back to original image pixels."""
    left, top, _, _ = meta['crop_box']
    sx, sy = meta['scale_x'], meta['scale_y']
    ow, oh = meta['orig_width'], meta['orig_height']
    x1 = max(0, min(ow, int(round(left + box[0] * sx))))
    y1 = max(0, min(oh, int(round(top + box[1] * sy))))
    x2 = max(0, min(ow, int(round(left + box[2] * sx))))
    y2 = max(0, min(oh, int(round(top + box[3] * sy))))
    if x2 <= x1 or y2 <= y1:
        return [0, 0, ow, oh]
    return [x1, y1, x2, y2]
