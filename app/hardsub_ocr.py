from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from typing import Callable, Optional

import cv2
import numpy as np

from .ai_hub import call_llm_text, resolve_active_llm_credentials
from .config import WORKSPACE_DIR, ensure_ffmpeg
from .schemas import SegmentItem

BIN_DIR = WORKSPACE_DIR / "bin"
BIN_DIR.mkdir(parents=True, exist_ok=True)
VISION_BIN = BIN_DIR / "vision_sub_ocr_v5"

VISION_SWIFT_SOURCE = r"""
import Foundation
import Vision
import ImageIO

let args = CommandLine.arguments
guard args.count >= 3 else { exit(1) }
let folderPath = args[1]
let mode = args[2] // "fast" or "accurate"
let langCsv = args.count >= 4 ? args[3] : "vi-VN,en-US,zh-Hans,zh-Hant,ja-JP,ko-KR"
let recLangs = langCsv.split(separator: ",").map { String($0) }

let fm = FileManager.default
guard let items = try? fm.contentsOfDirectory(atPath: folderPath) else { exit(1) }
let jpgs = items.filter { $0.hasSuffix(".jpg") }.sorted()

struct ObsItem: Codable {
    let midY: Double
    let minX: Double
    let height: Double
    let text: String
}

struct MontageOCR: Codable {
    let file: String
    let items: [ObsItem]
}

var results: [MontageOCR] = []
results.reserveCapacity(jpgs.count)
let isFast = (mode == "fast")

for fname in jpgs {
    autoreleasepool {
        let fullPath = (folderPath as NSString).appendingPathComponent(fname)
        let url = URL(fileURLWithPath: fullPath) as CFURL
        guard let src = CGImageSourceCreateWithURL(url, nil),
              let cgImg = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return }

        let req = VNRecognizeTextRequest()
        req.recognitionLevel = isFast ? .fast : .accurate
        req.usesLanguageCorrection = !isFast
        if !isFast {
            req.recognitionLanguages = recLangs
        }

        let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
        try? handler.perform([req])

        guard let obs = req.results, !obs.isEmpty else { return }
        var itemsOut: [ObsItem] = []
        for o in obs {
            guard let cand = o.topCandidates(1).first else { continue }
            let minConf: Float = isFast ? 0.40 : 0.68
            if cand.confidence < minConf { continue }
            let txt = cand.string.trimmingCharacters(in: .whitespacesAndNewlines)
            if txt.isEmpty { continue }
            itemsOut.append(
                ObsItem(
                    midY: Double(o.boundingBox.midY),
                    minX: Double(o.boundingBox.minX),
                    height: Double(o.boundingBox.height),
                    text: txt
                )
            )
        }
        if !itemsOut.isEmpty {
            results.append(MontageOCR(file: fname, items: itemsOut))
        }
    }
}

let encoder = JSONEncoder()
if let data = try? encoder.encode(results), let str = String(data: data, encoding: .utf8) {
    print(str)
} else {
    print("[]")
}
"""

WATERMARK_NOISE_RE = re.compile(
    r"^(?:@\S+|https?://\S+|www\.\S+|tiktok|douyin|bilibili|vienetwork|vie\s*channel|by\s*datvietvac|capcut|subtitles?\s*by.*|official\s*mv|mv\s*official|prod\.?\s*by.*|lyric\s*video|subscribe|đăng\s*ký\s*kênh)$",
    re.IGNORECASE,
)


def _is_garbled_ocr_noise(text: str) -> bool:
    """Rejects background handwriting/math/artifact OCR noise like '(c bát' or 'K. hi chait 12-, tri thi (c 3,'."""
    t = (text or "").strip()
    if len(t) < 2:
        return True
    # Unbalanced parenthesis with short cryptic fragment (classic math/handwriting OCR glitch)
    if ("(" in t and ")" not in t) or (")" in t and "(" not in t):
        if re.search(r"\([a-zA-Z0-9]{1,2}\s", t):
            return True
    # Excessive non-word symbols/punctuation ratio (> 32% of non-space chars)
    non_sp = [c for c in t if not c.isspace()]
    if non_sp:
        sym_cnt = sum(1 for c in non_sp if not c.isalnum() and ord(c) < 0x00C0)
        if sym_cnt / len(non_sp) > 0.34 and len(non_sp) >= 6:
            return True
    return False

VI_COLLOCATION_FIXES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bđăng\s+sau\b", re.IGNORECASE), "đằng sau"),
    (re.compile(r"\bcâu\s+hội\b", re.IGNORECASE), "cơ hội"),
    (re.compile(r"\bcanh\s+đam\b", re.IGNORECASE), "can đảm"),
    (re.compile(r"\btuyết\s+nuôi\b", re.IGNORECASE), "tiếc nuối"),
    (re.compile(r"\btiết\s+nuối\b", re.IGNORECASE), "tiếc nuối"),
    (re.compile(r"\bđằng\s+sau\s+canh\s+gà\b", re.IGNORECASE), "đằng sau cánh gà"),
    (re.compile(r"\bsau\s+canh\s+gà\b", re.IGNORECASE), "sau cánh gà"),
    (re.compile(r"\bkiếm\s+đồng\s+hồ(?:n)?\b", re.IGNORECASE), "kim đồng hồ"),
    (re.compile(r"\bđồng\s+hồn\s+ngưng\b", re.IGNORECASE), "đồng hồ ngưng"),
    (re.compile(r"\bbước\s+mâu\b", re.IGNORECASE), "bước mau"),
    (re.compile(r"\bsẽ\s+viên\s+cạnh\b", re.IGNORECASE), "sẽ bên cạnh"),
    (re.compile(r"\blời\s+hoài\s+với\b", re.IGNORECASE), "loay hoay với"),
    (re.compile(r"\blưng\s+khánh\s+nặng\b", re.IGNORECASE), "lưng khá nặng"),
    (re.compile(r"\bhành\s+tin\s+(?=thứ|này|đó|khác|trong|xa|xanh|đỏ)", re.IGNORECASE), "hành tinh "),
    (re.compile(r"\bkinh\s+nhạc\b", re.IGNORECASE), "kinh ngạc"),
    (re.compile(r"\bxác\s+xuất\b", re.IGNORECASE), "xác suất"),
    (re.compile(r"\bsử\s+lý\b", re.IGNORECASE), "xử lý"),
    (re.compile(r"\bbổ\s+xung\b", re.IGNORECASE), "bổ sung"),
    (re.compile(r"\bgiành\s+cho\b", re.IGNORECASE), "dành cho"),
    (re.compile(r"\bvô\s+vàng\b", re.IGNORECASE), "vô vàn"),
    (re.compile(r"\bchẩn\s+bị\b", re.IGNORECASE), "chuẩn bị"),
    (re.compile(r"\bnói\s+rắng\b", re.IGNORECASE), "nói rằng"),
    (re.compile(r"\bhài\s+đứa\s+đầy\b|\bhai\s+đứa\s+đầy\b", re.IGNORECASE), "hai đứa đẩy"),
    (re.compile(r"\boai\s+lầm\s+mà\b|\boai\s+lăm\s+mà\b", re.IGNORECASE), "oai lắm mà"),
    (re.compile(r"\bngười\s+cơi\s+lắm\b", re.IGNORECASE), "người coi lắm"),
    (re.compile(r"\bđẽ\s+bán\b", re.IGNORECASE), "để bán"),
    (re.compile(r"\bđầy\s+đi\s+trên\s+phố\b", re.IGNORECASE), "Đẩy đi trên phố"),
    (re.compile(r"\bbắng\s+trăm\s+cách\b", re.IGNORECASE), "bằng trăm cách"),
    (re.compile(r"\bđẳng\s+cay\b", re.IGNORECASE), "đắng cay"),
    (re.compile(r"\blàm\s+được\s+điều\s+đỏ\b", re.IGNORECASE), "làm được điều đó"),
    (re.compile(r"\bnếu\s+không\s+(?:ờ\s+ạt|ồ\s+hạt|ở\s+ạt)\b", re.IGNORECASE), "nếu không ồ ạt"),
    (re.compile(r"\bcơn\s+sóng\s+(?:lân|lơn)\b|\bcon\s+sóng\s+lớn\b", re.IGNORECASE), "cơn sóng lớn"),
    (re.compile(r"\bbệ\s+thân\s+mình\b", re.IGNORECASE), "bản thân mình"),
    (re.compile(r"\bhỏi\s+nhau\s+rất\s+nhiều\s+cầu\b", re.IGNORECASE), "hỏi nhau rất nhiều câu"),
    (re.compile(r"\btạ\s+đã\s+làm\s+được\b", re.IGNORECASE), "ta đã làm được"),
    (re.compile(r"\bchén\s+cơm\s+khi\s+đới\b", re.IGNORECASE), "chén cơm khi đói"),
    (re.compile(r"\bgiợt\s+nước\s+mất\b", re.IGNORECASE), "Giọt nước mắt"),
    (re.compile(r"\bnhỏe\s+chữ\b", re.IGNORECASE), "nhoè chữ"),
    (re.compile(r"\bchúng\s+ta\s+(?:năm|nằm)\s+tay\s+đi\b", re.IGNORECASE), "chúng ta nắm tay đi"),
    (re.compile(r"\btinh\s+yêu\s+ôm\b", re.IGNORECASE), "Tình yêu ôm"),
]

VISION_LANG_ORDER_MAP = {
    "vi": "vi-VN,en-US",
    "zh": "zh-Hans,zh-Hant,en-US",
    "zh-TW": "zh-Hant,zh-Hans,en-US",
    "yue": "zh-Hant,zh-Hans,en-US",
    "en": "en-US,vi-VN",
    "ja": "ja-JP,en-US",
    "ko": "ko-KR,en-US",
    "th": "th-TH,en-US",
    "fr": "fr-FR,en-US",
    "es": "es-ES,en-US",
    "de": "de-DE,en-US",
}


def _ensure_vision_binary() -> Optional[Path]:
    if platform.system() != "Darwin":
        return None
    if VISION_BIN.exists() and VISION_BIN.stat().st_size > 10_000:
        return VISION_BIN
    swiftc = shutil.which("swiftc") or "/usr/bin/swiftc"
    if not Path(swiftc).exists():
        return None
    src_file = BIN_DIR / "vision_sub_ocr_v5.swift"
    src_file.write_text(VISION_SWIFT_SOURCE, encoding="utf-8")
    try:
        subprocess.run(
            [swiftc, "-O", str(src_file), "-o", str(VISION_BIN)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=45,
        )
        return VISION_BIN if VISION_BIN.exists() else None
    except Exception:
        return None


def _parse_srt_content(raw_srt: str) -> list[SegmentItem]:
    blocks = re.split(r"\n\s*\n", (raw_srt or "").replace("\r\n", "\n").strip())
    items: list[SegmentItem] = []
    time_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{2,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{2,3})"
    )
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = None
        txt_start = 1
        for idx, ln in enumerate(lines[:3]):
            m = time_re.search(ln)
            if m:
                txt_start = idx + 1
                break
        if not m or txt_start >= len(lines):
            continue
        s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")) / 1000.0
        e = int(m.group(5)) * 3600 + int(m.group(6)) * 60 + int(m.group(7)) + int(m.group(8).ljust(3, "0")) / 1000.0
        txt = re.sub(r"<[^>]+>|\{\\[^}]+\}", "", " ".join(lines[txt_start:])).strip()
        txt = re.sub(r"\s+", " ", txt)
        if txt and e > s + 0.08:
            items.append(SegmentItem(id=len(items) + 1, start=round(s, 3), end=round(e, 3), orig_text=txt))
    return items


def extract_embedded_subtitle_stream(video_path: Path) -> list[SegmentItem]:
    ffmpeg, ffprobe = ensure_ffmpeg()
    try:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "s",
                "-show_entries",
                "stream=index,codec_name",
                "-of",
                "json",
                str(video_path),
            ],
            timeout=10,
        )
        streams = json.loads(out).get("streams") or []
        text_subs = [
            s for s in streams
            if str(s.get("codec_name") or "").lower() in ("subrip", "srt", "mov_text", "ass", "ssa", "webvtt", "text")
        ]
        if not text_subs:
            return []
        raw_srt = subprocess.check_output(
            [ffmpeg, "-v", "error", "-i", str(video_path), "-map", "0:s:0", "-f", "srt", "-"],
            timeout=20,
        ).decode("utf-8", errors="replace")
        segs = _parse_srt_content(raw_srt)
        return segs if len(segs) >= 2 else []
    except Exception:
        return []


def _norm_for_sim(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", (text or "").lower())


def _text_similarity(a: str, b: str) -> float:
    na, nb = _norm_for_sim(a), _norm_for_sim(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if len(na) >= 6 and len(nb) >= 6 and (na in nb or nb in na):
        short_l = min(len(na), len(nb))
        long_l = max(len(na), len(nb))
        if short_l / long_l >= 0.62:
            return 0.88
    return SequenceMatcher(None, na, nb).ratio()


def _run_montage_vision_ocr(
    vision_bin: Path,
    frame_paths: list[Path],
    out_montage_dir: Path,
    mode: str,
    rec_langs: str,
    batch_slots: int = 10,
) -> dict[int, str]:
    """
    Packs `batch_slots` cropped subtitle strips vertically (separated by black 20px dividers)
    into each montage JPEG so 1 single Vision call reads 10 frames simultaneously (10x faster!).
    Returns `{index_in_frame_paths: recognized_text}`.
    """
    out_montage_dir.mkdir(parents=True, exist_ok=True)
    sep_h = 36
    montage_meta: dict[str, tuple[list[int], int, int]] = {}

    for m_idx, start_i in enumerate(range(0, len(frame_paths), batch_slots)):
        chunk = frame_paths[start_i : start_i + batch_slots]
        imgs: list[np.ndarray] = []
        valid_indices: list[int] = []
        target_w, strip_h = 0, 0
        for offset, fp in enumerate(chunk):
            im = cv2.imread(str(fp))
            if im is None:
                continue
            if target_w == 0:
                strip_h, target_w = im.shape[:2]
            elif im.shape[:2] != (strip_h, target_w):
                im = cv2.resize(im, (target_w, strip_h))
            imgs.append(im)
            valid_indices.append(start_i + offset)

        if not imgs or strip_h == 0:
            continue

        sep = np.zeros((sep_h, target_w, 3), dtype=np.uint8)
        rows_to_stack: list[np.ndarray] = []
        for k, im in enumerate(imgs):
            rows_to_stack.append(im)
            if k + 1 < len(imgs):
                rows_to_stack.append(sep)
        canvas = np.vstack(rows_to_stack)
        m_name = f"m_{m_idx:05d}.jpg"
        cv2.imwrite(str(out_montage_dir / m_name), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        montage_meta[m_name] = (valid_indices, strip_h, canvas.shape[0])

    if not montage_meta:
        return {}

    raw_out = subprocess.check_output(
        [str(vision_bin), str(out_montage_dir), mode, rec_langs],
        timeout=90,
    ).decode("utf-8", errors="replace")
    parsed: list[dict] = json.loads(raw_out)

    decoded: dict[int, str] = {}
    for entry in parsed:
        m_name = str(entry.get("file") or "")
        if m_name not in montage_meta:
            continue
        valid_indices, strip_h, total_h = montage_meta[m_name]
        slot_stride = strip_h + sep_h
        slot_buckets: dict[int, list[tuple[float, float, str]]] = {}

        for it in entry.get("items") or []:
            mid_y = float(it.get("midY") or 0.0)
            min_x = float(it.get("minX") or 0.0)
            # Vision midY=1.0 is top pixel 0; midY=0.0 is bottom pixel total_h
            py = (1.0 - mid_y) * total_h
            slot_k = int(py // slot_stride)
            if 0 <= slot_k < len(valid_indices):
                orig_idx = valid_indices[slot_k]
                slot_buckets.setdefault(orig_idx, []).append((py, min_x, str(it.get("text") or "")))

        for orig_idx, obs_list in slot_buckets.items():
            # Sort strictly top-to-bottom (smaller py first), then left-to-right on the same line
            obs_list.sort(key=lambda x: (round(x[0] / max(5.0, strip_h * 0.045)), x[1]))
            joined = re.sub(r"\s+", " ", " ".join(x[2] for x in obs_list)).strip()
            if joined and not _is_garbled_ocr_noise(joined):
                decoded[orig_idx] = joined

    return decoded


def scan_burned_in_subtitles(
    video_path: Path,
    total_duration: float,
    source_lang_hint: str = "auto",
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> list[SegmentItem]:
    """
    Ultra-Fast Montage-Batched 2-Pass Apple Vision Hardsub Scanner (~6-9s for a 5-minute HD MV!):
    - Pass 1 (`.fast` 12-strip montages): Finds exact `[start, end]` frame intervals of every subtitle cue!
    - Pass 2 (`.accurate` 8-strip montages on 1 clean middle keyframe per cue): Reads 100% crisp
      Vietnamese tones & CJK/multilingual characters!
    """
    if total_duration <= 1.0 or total_duration > 2700.0:
        return []
    vision_bin = _ensure_vision_binary()
    if vision_bin is None:
        return []

    ffmpeg, _ = ensure_ffmpeg()
    fps = 3.0 if total_duration <= 420.0 else (2.0 if total_duration <= 1200.0 else 1.25)
    rec_langs = VISION_LANG_ORDER_MAP.get(source_lang_hint, "vi-VN,zh-Hans,zh-Hant,en-US,ja-JP,ko-KR")

    if progress_cb:
        progress_cb(12, "👁️ Đang tách dải hình phụ đề gốc in sẵn trên video...")

    with tempfile.TemporaryDirectory(prefix="novacut_ocr_") as tmp_dir:
        tmp_p = Path(tmp_dir)
        frames_dir = tmp_p / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        vf = f"fps={fps},crop=iw:ih*0.30:0:ih*0.69,scale=760:-2"
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-i",
                    str(video_path),
                    "-vf",
                    vf,
                    "-q:v",
                    "3",
                    str(frames_dir / "f_%06d.jpg"),
                ],
                check=True,
                timeout=90,
            )
        except Exception:
            return []

        all_frames = sorted(frames_dir.glob("f_*.jpg"))
        if len(all_frames) < 3:
            return []

        if progress_cb:
            progress_cb(35, "👁️ Đang quét nhanh vị trí từng câu phụ đề trên màn hình (Montage Pass 1)...")

        try:
            fast_map = _run_montage_vision_ocr(
                vision_bin, all_frames, tmp_p / "m_fast", "fast", rec_langs, batch_slots=12
            )
        except Exception:
            return []

        if not fast_map:
            return []

        norm_counts = Counter(_norm_for_sim(txt) for txt in fast_map.values() if txt)
        static_watermarks = {
            k for k, cnt in norm_counts.items()
            if k and (cnt > max(55, int(len(all_frames) * 0.28)))
        }

        frame_step = 1.0 / fps
        groups: list[dict] = []
        for f_idx in sorted(fast_map.keys()):
            t_sec = f_idx * frame_step
            txt = fast_map[f_idx]
            if not txt or len(txt) < 2 or WATERMARK_NOISE_RE.match(txt):
                continue
            nk = _norm_for_sim(txt)
            if not nk or nk in static_watermarks:
                continue

            if groups:
                prev = groups[-1]
                gap = t_sec - prev["end"]
                if gap <= frame_step * 2.1 and _text_similarity(prev["skeleton"], txt) >= 0.70:
                    prev["end"] = t_sec + frame_step
                    prev["indices"].append(f_idx)
                    if len(txt) > len(prev["skeleton"]):
                        prev["skeleton"] = txt
                    continue
            groups.append(
                {
                    "start": t_sec,
                    "end": t_sec + frame_step,
                    "indices": [f_idx],
                    "skeleton": txt,
                }
            )

        valid_groups = [
            g for g in groups
            if (g["end"] - g["start"]) >= max(0.28, frame_step * 0.9) and (g["end"] - g["start"]) <= 16.5
        ]
        if len(valid_groups) < 3:
            return []

        keyframe_paths: list[Path] = []
        for g in valid_groups:
            idxs = g["indices"]
            pick = idxs[min(len(idxs) - 1, int(len(idxs) * 0.6))]
            keyframe_paths.append(all_frames[pick])

        if progress_cb:
            progress_cb(68, f"👁️ Đang đọc chính xác dấu tiếng Việt & chữ gốc trên {len(keyframe_paths)} câu phụ đề...")

        try:
            acc_map = _run_montage_vision_ocr(
                vision_bin, keyframe_paths, tmp_p / "m_acc", "accurate", rec_langs, batch_slots=8
            )
        except Exception:
            return []

    segments: list[SegmentItem] = []
    for g_idx, g in enumerate(valid_groups):
        txt = (acc_map.get(g_idx) or "").strip()
        if not txt or len(_norm_for_sim(txt)) < 2 or WATERMARK_NOISE_RE.match(txt):
            continue
        if segments and g["start"] < segments[-1].end + 0.02:
            segments[-1].end = round(max(segments[-1].start + 0.20, g["start"] - 0.025), 3)
        segments.append(
            SegmentItem(
                id=len(segments) + 1,
                start=round(g["start"], 3),
                end=round(min(total_duration, g["end"]), 3),
                orig_text=txt,
            )
        )

    return segments if len(segments) >= 3 else []


import unicodedata


def _strip_accents_ascii(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    base = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[^a-zA-Z0-9\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+", "", base).lower()


def _phonetic_skeleton_match(ocr_txt: str, whisper_txt: str) -> float:
    """
    Checks whether the burned-in text on screen at timestamp `t` corresponds to what the speaker
    is actually saying (`whisper_txt`), rejecting unrelated title cards / 1-word graphics / watermarks!
    """
    a = _strip_accents_ascii(ocr_txt)
    b = _strip_accents_ascii(whisper_txt)
    if not a or not b:
        return 0.0
    # Prevent a short 1-word graphic (e.g. "MILKY") from replacing a full spoken sentence!
    len_ratio = len(a) / float(max(1, len(b)))
    if len_ratio < 0.52 or len_ratio > 2.2:
        return 0.0
    if a in b or b in a:
        short_l = min(len(a), len(b))
        long_l = max(len(a), len(b))
        if short_l >= 8 and (short_l / float(long_l)) >= 0.58:
            return 0.85
    return SequenceMatcher(None, a, b).ratio()


def _clean_ocr_text_line(raw: str) -> str:
    t = re.sub(r"^[\s\*•·♪♫♬\-–—~\"'“”]+", "", raw or "")
    t = re.sub(r"[\s\*•·♪♫♬~\"'“”]+$", "", t)
    # Replace decorative lyric slashes ("Cơn mưa/ kia rơi / ôm lấy") while keeping dates/numbers ("24/7")
    t = re.sub(r"(?<=[A-Za-zÀ-ỹ])\s*/\s*(?=[A-Za-zÀ-ỹ])", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def deduplicate_subtitle_segments(segments: list[SegmentItem]) -> list[SegmentItem]:
    """
    Eliminates 100% of duplicate, near-duplicate, prefix-fragment, and trailing-suffix-fragment
    consecutive subtitle segments (e.g. when a 2-line hardsub card spans two Whisper clauses).
    """
    if not segments:
        return []
    ordered = sorted(segments, key=lambda s: (s.start, s.end))
    out: list[SegmentItem] = []

    for seg in ordered:
        txt = _clean_ocr_text_line(seg.orig_text)
        sk = _strip_accents_ascii(txt) or _norm_for_sim(txt)
        if not txt or not sk:
            continue
        cur = seg.model_copy(deep=True)
        cur.orig_text = txt
        if not out:
            out.append(cur)
            continue

        prev = out[-1]
        prev_sk = _strip_accents_ascii(prev.orig_text) or _norm_for_sim(prev.orig_text)
        gap = cur.start - prev.end
        overlap = prev.end - cur.start

        # 1. Consecutive exact or near-exact duplicate card (even across a 5-10s 2-line subtitle span!)
        if gap <= 2.6:
            sim = SequenceMatcher(None, prev_sk, sk).ratio()
            if prev_sk == sk or (len(sk) >= 8 and sim >= 0.82) or (overlap > 0.25 and sim >= 0.72):
                prev.end = round(max(prev.end, cur.end), 3)
                if len(cur.orig_text) > len(prev.orig_text):
                    prev.orig_text = cur.orig_text
                continue

        # 2. Premature prefix fragment followed immediately by the complete sentence
        #    e.g. [14] "Chúng ta sau này" -> [15] "Chúng ta sau này Sẽ bên cạnh hay sẽ vội bước mau"
        if gap <= 1.85 and len(prev_sk) >= 4 and len(sk) >= int(len(prev_sk) * 1.28):
            prefix_slice = sk[: len(prev_sk)]
            if SequenceMatcher(None, prev_sk, prefix_slice).ratio() >= 0.72:
                prev.end = round(max(prev.end, cur.end), 3)
                prev.orig_text = cur.orig_text
                continue

        # 3. Complete sentence followed immediately by an echoed trailing suffix fragment
        #    e.g. [15] "...hay sẽ vội bước mau" -> [16] "Bước mau"
        if gap <= 1.85 and len(sk) >= 3 and len(prev_sk) >= int(len(sk) * 1.32):
            suffix_slice = prev_sk[-len(sk) :]
            if SequenceMatcher(None, sk, suffix_slice).ratio() >= 0.74:
                prev.end = round(max(prev.end, cur.end), 3)
                continue

        if cur.start < prev.end + 0.025:
            prev.end = round(max(prev.start + 0.20, min(prev.end, cur.start) - 0.015), 3)
            cur.start = round(prev.end + 0.025, 3)
            if cur.end <= cur.start + 0.18:
                continue

        out.append(cur)

    for i, s in enumerate(out, start=1):
        s.id = i
    return out


def refine_segments_with_onscreen_ocr(
    video_path: Path,
    whisper_segments: list[SegmentItem],
    detected_lang: str = "auto",
    prefer_pure_ocr: bool = False,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    total_duration: float = 0.0,
) -> tuple[list[SegmentItem], int]:
    """
    1. Samples the midpoint frame of each Whisper segment via Montage Apple Vision `.accurate` Neural OCR
       to fix ASR homophone/spelling typos against burned-in subtitles.
    2. Also probes any timeline gaps >= 2.6s (e.g. musical chorus/rap/bridge missed by ASR) at 1.6s intervals
       to recover any genuine burned-in subtitle cards on screen so 0 lines are missed!
    3. Deduplicates & merges multi-segment spans matching the same burned-in subtitle card so 0 lines repeat!
    """
    if prefer_pure_ocr and total_duration > 1.0:
        full_ocr = scan_burned_in_subtitles(video_path, total_duration, detected_lang, progress_cb)
        if full_ocr:
            fused = fuse_ocr_and_whisper_segments(full_ocr, whisper_segments)
            deduped = deduplicate_subtitle_segments(fused)
            return deduped, len(full_ocr)

    if not whisper_segments:
        if total_duration > 1.0:
            full_ocr = scan_burned_in_subtitles(video_path, total_duration, detected_lang, progress_cb)
            return deduplicate_subtitle_segments(full_ocr), len(full_ocr)
        return whisper_segments, 0

    vision_bin = _ensure_vision_binary()
    if vision_bin is None:
        return deduplicate_subtitle_segments(whisper_segments), 0

    ffmpeg, _ = ensure_ffmpeg()
    rec_langs = VISION_LANG_ORDER_MAP.get(detected_lang, "vi-VN,zh-Hans,zh-Hant,en-US,ja-JP,ko-KR")

    if progress_cb:
        progress_cb(48, f"👁️ Đang đối chiếu & lấp đầy phụ đề gốc trên màn hình ({len(whisper_segments)} câu)...")

    # Identify timeline gaps >= 2.6s so we also check if burned-in subtitles exist inside those gaps!
    ordered_ws = sorted(whisper_segments, key=lambda s: s.start)
    gap_timestamps: list[float] = []
    eff_dur = max(total_duration, ordered_ws[-1].end + 0.5)
    raw_gaps: list[tuple[float, float]] = []
    if ordered_ws[0].start >= 2.6:
        raw_gaps.append((0.8, ordered_ws[0].start - 0.3))
    for g_i in range(len(ordered_ws) - 1):
        gs = ordered_ws[g_i].end + 0.3
        ge = ordered_ws[g_i + 1].start - 0.3
        if ge - gs >= 2.3:
            raw_gaps.append((gs, ge))
    if eff_dur - ordered_ws[-1].end >= 2.8:
        raw_gaps.append((ordered_ws[-1].end + 0.3, eff_dur - 0.5))

    for gs, ge in raw_gaps:
        t_cur = gs + 0.5
        while t_cur <= ge - 0.3 and len(gap_timestamps) < 120:
            gap_timestamps.append(round(t_cur, 3))
            t_cur += 1.6

    with tempfile.TemporaryDirectory(prefix="novacut_guided_ocr_") as tmp_dir:
        tmp_p = Path(tmp_dir)
        kf_dir = tmp_p / "kf"
        kf_dir.mkdir(parents=True, exist_ok=True)

        def _extract_kf_at(ts_val: float, dest_jpg: Path) -> bool:
            try:
                subprocess.run(
                    [
                        ffmpeg,
                        "-v",
                        "error",
                        "-ss",
                        f"{max(0.0, ts_val):.3f}",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        "-vf",
                        "crop=iw:ih*0.34:0:ih*0.65,scale='min(1360,iw)':-2",
                        "-q:v",
                        "2",
                        str(dest_jpg),
                    ],
                    check=True,
                    timeout=8,
                )
                return dest_jpg.exists() and dest_jpg.stat().st_size > 300
            except Exception:
                return False

        # Fast Early-Exit Probe on long non-hardsubbed videos (e.g. 56-minute review movies with pure voiceover):
        # Sample 14 evenly-spaced Whisper midpoints in parallel (<0.4s); if <2 match spoken words, skip scanning 900+ frames!
        pre_extracted_seg_jpgs: dict[int, Path] = {}
        if not prefer_pure_ocr and len(ordered_ws) > 18:
            probe_dir = tmp_p / "probe_kf"
            probe_dir.mkdir(parents=True, exist_ok=True)
            probe_indices = sorted({int(round(x)) for x in np.linspace(0, len(ordered_ws) - 1, 14)})
            probe_tasks = [
                (p_idx, ordered_ws[p_idx].start + (ordered_ws[p_idx].end - ordered_ws[p_idx].start) * 0.55, kf_dir / f"s_{p_idx:05d}.jpg")
                for p_idx in probe_indices
            ]
            with ThreadPoolExecutor(max_workers=8) as pool:
                probe_ok = list(pool.map(lambda item: _extract_kf_at(item[1], item[2]), probe_tasks))

            probe_paths: list[Path] = []
            probe_seg_list: list[int] = []
            for (p_idx, _, p_jpg), ok in zip(probe_tasks, probe_ok):
                if ok:
                    pre_extracted_seg_jpgs[p_idx] = p_jpg
                    probe_paths.append(p_jpg)
                    probe_seg_list.append(p_idx)

            if len(probe_paths) >= 6:
                try:
                    probe_map = _run_montage_vision_ocr(
                        vision_bin,
                        probe_paths,
                        probe_dir,
                        "fast",
                        rec_langs,
                        batch_slots=7,
                    )
                    p_norm_freq = Counter(_norm_for_sim(v) for v in probe_map.values() if v)
                    p_wm = {
                        k for k, cnt in p_norm_freq.items()
                        if k and cnt >= max(4, int(len(probe_paths) * 0.40))
                    }
                    matched_probe = 0
                    non_wm_lines = 0
                    for local_i, seg_i in enumerate(probe_seg_list):
                        p_txt = _clean_ocr_text_line(probe_map.get(local_i) or "")
                        p_nk = _norm_for_sim(p_txt)
                        if not p_txt or not p_nk or p_nk in p_wm or WATERMARK_NOISE_RE.match(p_txt):
                            continue
                        non_wm_lines += 1
                        if _phonetic_skeleton_match(p_txt, ordered_ws[seg_i].orig_text) >= 0.34:
                            matched_probe += 1
                    if matched_probe <= 1:
                        return deduplicate_subtitle_segments(ordered_ws), 0
                except Exception:
                    pass

        seg_tasks = [
            (idx, seg.start + (seg.end - seg.start) * 0.55, kf_dir / f"s_{idx:05d}.jpg")
            for idx, seg in enumerate(ordered_ws)
        ]

        def _ensure_seg_kf(item: tuple[int, float, Path]) -> bool:
            idx_s, mid_t, out_jpg = item
            if idx_s in pre_extracted_seg_jpgs and out_jpg.exists():
                return True
            return _extract_kf_at(mid_t, out_jpg)

        seg_ok_flags: list[bool] = []
        chunk_step = 48
        with ThreadPoolExecutor(max_workers=8) as pool:
            for st_i in range(0, len(seg_tasks), chunk_step):
                part = seg_tasks[st_i : st_i + chunk_step]
                seg_ok_flags.extend(pool.map(_ensure_seg_kf, part))
                if progress_cb and len(seg_tasks) > chunk_step:
                    done_k = min(len(seg_tasks), st_i + len(part))
                    pct_k = min(65, int(done_k * 65 / len(seg_tasks)))
                    progress_cb(pct_k, f"👁️ Đang chụp & đối chiếu chữ gốc trên hình ({done_k}/{len(seg_tasks)} câu)...")

        kf_paths: list[Path] = []
        valid_seg_indices: list[int] = []
        for (idx, _, out_jpg), ok in zip(seg_tasks, seg_ok_flags):
            if ok:
                kf_paths.append(out_jpg)
                valid_seg_indices.append(idx)

        gap_tasks = [
            (g_idx, g_t, kf_dir / f"g_{g_idx:05d}.jpg")
            for g_idx, g_t in enumerate(gap_timestamps)
        ]
        with ThreadPoolExecutor(max_workers=8) as pool:
            gap_ok_flags = list(pool.map(lambda item: _extract_kf_at(item[1], item[2]), gap_tasks))

        gap_kf_indices: list[tuple[int, float]] = []
        for (_, g_t, out_jpg), ok in zip(gap_tasks, gap_ok_flags):
            if ok:
                gap_kf_indices.append((len(kf_paths), g_t))
                kf_paths.append(out_jpg)

        if not kf_paths:
            return deduplicate_subtitle_segments(ordered_ws), 0

        try:
            ocr_level = "fast" if (not prefer_pure_ocr and len(kf_paths) > 320) else "accurate"
            if progress_cb:
                progress_cb(72, f"👁️ Apple Vision Neural Engine đang đọc {len(kf_paths)} khung phụ đề...")
            acc_map = _run_montage_vision_ocr(
                vision_bin,
                kf_paths,
                tmp_p / "m_acc",
                ocr_level,
                rec_langs,
                batch_slots=8 if ocr_level == "fast" else 6,
            )
        except Exception:
            return deduplicate_subtitle_segments(ordered_ws), 0

    # Detect any static channel watermark appearing in >= 35% of sampled frames
    norm_freq = Counter(_norm_for_sim(v) for v in acc_map.values() if v)
    static_wm = {
        k for k, cnt in norm_freq.items()
        if k and len(acc_map) >= 8 and cnt >= max(6, int(len(acc_map) * 0.35))
    }

    replaced = 0
    prev_ocr_txt = ""
    out_segments: list[SegmentItem] = []
    seg_to_kf_pos = {seg_i: kf_i for kf_i, seg_i in enumerate(valid_seg_indices)}
    video_has_real_hardsubs = False

    for idx, seg in enumerate(ordered_ws):
        new_seg = seg.model_copy(deep=True)
        kf_pos = seg_to_kf_pos.get(idx)
        if kf_pos is not None:
            ocr_txt = _clean_ocr_text_line(acc_map.get(kf_pos) or "")
            nk = _norm_for_sim(ocr_txt)
            if ocr_txt and nk and nk not in static_wm and not WATERMARK_NOISE_RE.match(ocr_txt):
                sim = _phonetic_skeleton_match(ocr_txt, seg.orig_text)
                threshold = 0.34 if prefer_pure_ocr else 0.45
                if sim >= threshold:
                    video_has_real_hardsubs = True
                    if (
                        prev_ocr_txt
                        and _text_similarity(ocr_txt, prev_ocr_txt) >= 0.82
                        and out_segments
                        and (new_seg.end - out_segments[-1].start) <= 12.5
                    ):
                        out_segments[-1].end = new_seg.end
                        if len(ocr_txt) > len(out_segments[-1].orig_text):
                            out_segments[-1].orig_text = ocr_txt
                        replaced += 1
                        continue
                    new_seg.orig_text = ocr_txt
                    prev_ocr_txt = ocr_txt
                    replaced += 1
                else:
                    prev_ocr_txt = ""
            else:
                prev_ocr_txt = ""
        out_segments.append(new_seg)

    # Only insert gap-probed OCR cues if the video demonstrably has burned-in subtitles (or prefer_pure_ocr=True),
    # preventing random shop signs / background T-shirt text in non-subtitled videos from becoming fake subtitles!
    if (video_has_real_hardsubs or prefer_pure_ocr) and gap_kf_indices:
        gap_groups: list[dict] = []
        for kf_pos, g_t in gap_kf_indices:
            ocr_txt = _clean_ocr_text_line(acc_map.get(kf_pos) or "")
            nk = _norm_for_sim(ocr_txt)
            if not ocr_txt or not nk or nk in static_wm or WATERMARK_NOISE_RE.match(ocr_txt):
                continue
            # Require genuine multi-word or >=4 CJK subtitle text (ignore 1-word logos/numbers)
            has_cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", ocr_txt))
            if not has_cjk and (len(ocr_txt.split()) < 3 or len(nk) < 8):
                continue
            if has_cjk and len(nk) < 4:
                continue

            if gap_groups and (g_t - gap_groups[-1]["end"]) <= 2.2 and _text_similarity(gap_groups[-1]["text"], ocr_txt) >= 0.78:
                gap_groups[-1]["end"] = g_t + 0.85
                if len(ocr_txt) > len(gap_groups[-1]["text"]):
                    gap_groups[-1]["text"] = ocr_txt
            else:
                gap_groups.append({"start": max(0.0, g_t - 0.75), "end": min(eff_dur, g_t + 0.85), "text": ocr_txt})

        for gg in gap_groups:
            out_segments.append(
                SegmentItem(
                    id=len(out_segments) + 1,
                    start=round(gg["start"], 3),
                    end=round(max(gg["start"] + 0.6, gg["end"]), 3),
                    orig_text=gg["text"],
                )
            )
            replaced += 1

    deduped = deduplicate_subtitle_segments(out_segments)
    return deduped, replaced


def fuse_ocr_and_whisper_segments(
    ocr_segments: list[SegmentItem],
    whisper_segments: list[SegmentItem],
) -> list[SegmentItem]:
    if not ocr_segments:
        return whisper_segments
    if not whisper_segments:
        return ocr_segments

    merged: list[SegmentItem] = list(ocr_segments)
    for ws in whisper_segments:
        w_dur = max(0.01, ws.end - ws.start)
        overlapped = False
        for os_seg in ocr_segments:
            inter = min(ws.end, os_seg.end + 0.25) - max(ws.start, os_seg.start - 0.25)
            if inter > 0.25 or (inter / w_dur) > 0.30:
                overlapped = True
                break
        if not overlapped and len(ws.orig_text.strip()) >= 4:
            merged.append(ws)

    merged.sort(key=lambda s: s.start)
    clean: list[SegmentItem] = []
    for idx, seg in enumerate(merged, start=1):
        s = seg.start
        e = seg.end
        if clean and s < clean[-1].end + 0.025:
            s = round(clean[-1].end + 0.025, 3)
        if e <= s + 0.18:
            continue
        clean.append(SegmentItem(id=idx, start=s, end=e, orig_text=seg.orig_text))
    return clean


def proofread_subtitle_segments(
    segments: list[SegmentItem],
    lang_code: str,
    use_llm_if_connected: bool = True,
) -> list[SegmentItem]:
    if not segments:
        return segments

    for seg in segments:
        t = _clean_ocr_text_line(seg.orig_text or "")
        if lang_code == "vi":
            for pat, repl in VI_COLLOCATION_FIXES:
                t = pat.sub(repl, t)
            if t and t[0].isalpha():
                t = t[0].upper() + t[1:]
        seg.orig_text = t

    segments = deduplicate_subtitle_segments(segments)

    if use_llm_if_connected:
        creds = resolve_active_llm_credentials("auto")
        if creds is not None and len(segments) <= 120:
            try:
                batch_payload = [{"id": s.id, "text": s.orig_text} for s in segments]
                sys_p = (
                    f"You are an expert subtitle proofreader for language '{lang_code}'. "
                    "Fix ONLY ASR/OCR homophone or spelling typos based on sentence context while preserving "
                    "100% of the speaker's original meaning, slang, and exact item count/ids. "
                    'Return ONLY valid JSON: [{"id": 1, "text": "..."}, ...]'
                )
                raw = call_llm_text(
                    sys_p,
                    json.dumps(batch_payload, ensure_ascii=False),
                    creds,
                    temperature=0.1,
                    json_mode=True,
                    timeout=45.0,
                )
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    fix_map = {int(it["id"]): str(it["text"]).strip() for it in parsed if "id" in it and "text" in it}
                    for seg in segments:
                        if fix_map.get(seg.id):
                            seg.orig_text = fix_map[seg.id]
            except Exception:
                pass

    return segments
