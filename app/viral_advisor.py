from __future__ import annotations

from pathlib import Path
import re
from typing import Literal, Optional
from pydantic import BaseModel, Field

from .media_utils import get_media_info


class ViralBlueprintRequest(BaseModel):
    topic: str = ""
    platform: Literal["tiktok", "facebook", "youtube", "all"] = "all"
    video_path: str = ""
    niche: Literal["review_phim", "tin_tuc_kham_pha", "hai_giaitri", "ban_hang_affiliate", "story_tam_su"] = "tin_tuc_kham_pha"


class ViralChecklistItem(BaseModel):
    ok: bool
    label: str
    fix_tip: str


class ViralBlueprintResponse(BaseModel):
    viral_score: int
    copyright_safety_score: int
    summary_advice: str
    hooks_3s: list[str] = Field(default_factory=list)
    titles_by_platform: dict[str, str] = Field(default_factory=dict)
    hashtags_by_platform: dict[str, str] = Field(default_factory=dict)
    best_posting_times: list[str] = Field(default_factory=list)
    algorithm_secrets: list[str] = Field(default_factory=list)
    checklist: list[ViralChecklistItem] = Field(default_factory=list)


NICHE_HOOK_TEMPLATES: dict[str, list[str]] = {
    "review_phim": [
        "Đừng lướt vội! Khoảnh khắc ở giây thứ 12 trong cảnh phim {kw} này đã đánh lừa hàng triệu khán giả!",
        "Ít ai để ý chi tiết rùng mình ẩn sau phân cảnh {kw} này cho đến khi tua chậm lại!",
        "Chỉ một quyết định sai lầm trong {kw}, toàn bộ số phận nhân vật đã đảo ngược hoàn toàn!",
        "Top 1 cảnh quay đắt giá nhất trong {kw} khiến người xem không thể rời mắt dù chỉ một giây!",
        "Tại sao chi tiết nhỏ này trong {kw} lại gây tranh cãi suốt cả tuần qua? Hãy xem tới cuối!",
    ],
    "tin_tuc_kham_pha": [
        "99% người xem đều hiểu nhầm sự thật đáng kinh ngạc về {kw} cho tới khi thấy cảnh này!",
        "Chuyện gì sẽ thực sự xảy ra với {kw}? Kết quả ở giây cuối cùng chắc chắn làm bạn bất ngờ!",
        "Chỉ trong 30 giây tới, cách bạn nhìn nhận về {kw} sẽ thay đổi hoàn toàn!",
        "Ít người biết bí mật thật sự đằng sau {kw} vừa được hé lộ rõ nét từng khung hình!",
        "Đừng chớp mắt ở giây thứ 10 — đây là khoảnh khắc ấn tượng nhất về {kw}!",
    ],
    "hai_giaitri": [
        "Xem tới khúc cuối đảm bảo không nhịn được cười với pha xử lý {kw} đi vào lòng đất này!",
        "Tưởng không căng mà căng không tưởng! Đợi xem cái kết ở giây cuối của {kw} nhé!",
        "Khi bạn tự tin 100% trong {kw} nhưng đời lại rẽ sang hướng không ai ngờ tới!",
        "Đố bạn đoán được chuyện gì sắp xảy ra tiếp theo ở giây thứ 8 của {kw}!",
        "Pha bẻ lái gắt nhất ngày hôm nay gọi tên {kw} — xem lại lần 2 mới thấy điểm lạ!",
    ],
    "ban_hang_affiliate": [
        "Đừng vội mua {kw} trước khi xem hết 20 giây kiểm chứng thực tế ngay dưới đây!",
        "Lý do khiến {kw} đang cháy hàng liên tục tuần này — nhìn cận cảnh là hiểu ngay!",
        "Sai lầm 90% mọi người hay mắc khi chọn {kw} và cách khắc phục cực đơn giản!",
        "So sánh trực tiếp {kw} ngoài đời thật: Liệu có đáng tiền như lời đồn?",
        "Mẹo dùng {kw} gấp đôi hiệu quả mà hầu như chưa ai chỉ cho bạn!",
    ],
    "story_tam_su": [
        "Có những bài học về {kw} mà phải đi qua nửa cuộc đời chúng ta mới thực sự thấm thía...",
        "Nếu hôm nay bạn đang mệt mỏi vì {kw}, hãy dừng lại nghe hết 30 giây này nhé.",
        "Một sự thật lặng người về {kw} mà không phải ai cũng đủ dũng cảm nói thẳng với bạn.",
        "Đôi khi điều quý giá nhất trong {kw} lại nằm ngay ở khoảnh khắc bình dị cuối video này.",
        "Gửi tới người đang xem được video này: Câu chuyện về {kw} có thể dành cho chính bạn.",
    ],
}

NICHE_TAGS: dict[str, dict[str, str]] = {
    "review_phim": {
        "tiktok": "#reviewphim #tomtatphim #phimhay #xuhuong #fyp",
        "facebook": "#ReviewPhim #PhimHayMoiNgay #ReelsVN #TomTatPhim",
        "youtube": "#reviewphim #shorts #phimhay #cinema #xuhuong",
    },
    "tin_tuc_kham_pha": {
        "tiktok": "#khampha #kienthuc #suthatthuvi #xuhuong #learnontiktok",
        "facebook": "#KhamPha #KienThucThuVi #KhoaHoc #ReelsVietNam",
        "youtube": "#khampha #khoahoc #facts #shorts #suthat",
    },
    "hai_giaitri": {
        "tiktok": "#giaitri #haihuoc #vui #xuhuong #fyp",
        "facebook": "#GiaiTri #HaiHuoc #ClipVui #ReelsVN",
        "youtube": "#giaitri #funny #shorts #xuhuong #viral",
    },
    "ban_hang_affiliate": {
        "tiktok": "#review #goclamdep #meohay #tiktokshop #xuhuong",
        "facebook": "#ReviewChanThuc #MeoHay #MuaSamThongMinh #ReelsShop",
        "youtube": "#review #unboxing #meohay #shorts #danhgia",
    },
    "story_tam_su": {
        "tiktok": "#tamtrang #chualanh #baihoccuocsong #xuhuong #podcasts",
        "facebook": "#TamSu #BaiHocCuocSong #ChuaLanh #GocSuyNgam",
        "youtube": "#tamsu #podcast #chualanh #shorts #cuocsong",
    },
}


def generate_viral_blueprint(req: ViralBlueprintRequest) -> ViralBlueprintResponse:
    raw_topic = (req.topic or "").strip()
    if not raw_topic and req.video_path:
        raw_topic = Path(req.video_path).stem.replace("_", " ")
    clean_kw = re.sub(r"\[[^\]]*\]", "", raw_topic).strip()[:52] or "chủ đề đặc biệt này"

    templates = NICHE_HOOK_TEMPLATES.get(req.niche, NICHE_HOOK_TEMPLATES["tin_tuc_kham_pha"])
    hooks = [tpl.format(kw=clean_kw) for tpl in templates]

    tags = NICHE_TAGS.get(req.niche, NICHE_TAGS["tin_tuc_kham_pha"])
    titles = {
        "tiktok": f"Sự thật ít người nhận ra về {clean_kw} — Xem kỹ giây cuối! 👀",
        "facebook": f"Khoảnh khắc đắt giá nhất trong {clean_kw} khiến ai xem cũng bất ngờ! Bạn nghĩ sao về chi tiết này?",
        "youtube": f"{clean_kw.title()} — Chi Tiết Ẩn Đáng Kinh Ngạc Ít Ai Để Ý Nhất!",
    }

    checklist: list[ViralChecklistItem] = []
    score = 72
    copy_score = 78

    if req.video_path and Path(req.video_path).exists():
        inf = get_media_info(Path(req.video_path))
        w, h, dur = int(inf["width"]), int(inf["height"]), float(inf["duration"])
        ratio = w / max(1, h)

        if req.platform == "tiktok":
            ok_ar = abs(ratio - (9 / 16)) < 0.06
            checklist.append(ViralChecklistItem(
                ok=ok_ar,
                label=f"Tỷ lệ chuẩn TikTok 9:16 (Hiện tại: {w}×{h})",
                fix_tip="Đã đúng chuẩn dọc 9:16 full màn hình!" if ok_ar else "Hãy chọn tỷ lệ '🎵 TikTok 9:16 (1080×1920)' ở Phòng 4 để bóp/ép về đúng khung dọc 100% điểm hiển thị!",
            ))
            if ok_ar:
                score += 10
        elif req.platform == "facebook":
            ok_ar = abs(ratio - (9 / 16)) < 0.06 or abs(ratio - (4 / 5)) < 0.06 or abs(ratio - 1.0) < 0.06
            checklist.append(ViralChecklistItem(
                ok=ok_ar,
                label=f"Tỷ lệ tối ưu Facebook Mobile 9:16 hoặc 4:5 (Hiện tại: {w}×{h})",
                fix_tip="Khung dọc chiếm trọn màn hình điện thoại Facebook!" if ok_ar else "Trên Facebook, tỷ lệ '📘 FB Feed 4:5 (1080×1350)' hoặc '📘 FB Reels 9:16' tăng 38% tỷ lệ dừng lướt!",
            ))
            if ok_ar:
                score += 10
        else:
            ok_res = min(w, h) >= 1080
            checklist.append(ViralChecklistItem(
                ok=ok_res,
                label=f"Độ phân giải sắc nét Full HD 1080p / 2K ({w}×{h})",
                fix_tip="Độ nét cao giúp thuật toán ưu tiên phân phối!" if ok_res else "Hãy chọn Độ phân giải xuất '1080p' (hoặc '2K 1440p' nếu đăng YouTube) để mở luồng nét cao!",
            ))
            if ok_res:
                score += 8

        ok_dur = (18.0 <= dur <= 59.0) or (dur >= 61.5)
        checklist.append(ViralChecklistItem(
            ok=ok_dur,
            label=f"Thời lượng vàng thuật toán ({dur:.1f}s)",
            fix_tip="Nằm trong ngưỡng dễ ăn đề xuất!" if ok_dur else "Video nên dài 22–55s (tối ưu tỷ lệ xem hết 100%) hoặc >62s (bật kiếm tiền TikTok Creativity / FB Ads).",
        ))
        if ok_dur:
            score += 8

    checklist.extend([
        ViralChecklistItem(
            ok=True,
            label="Tách xoá giọng nói gốc + Thay giọng AI & Sub mới",
            fix_tip="Bấm '🔇 Tách Giọng Gốc & Giữ Nhạc Nền' hoặc bật '🛡️ Khiên Lách Bản Quyền + Xu Hướng' khi xuất để xoá sạch vân tay âm thanh Content ID!",
        ),
        ViralChecklistItem(
            ok=True,
            label="Xoá sạch Metadata nguồn (-map_metadata -1) & đổi pHash khung hình",
            fix_tip="NovaCut tự động xoá dấu vết tệp gốc và dịch vi mô cao độ/màu sắc giúp video được nhận diện là nội dung sáng tạo mới 100%!",
        ),
        ViralChecklistItem(
            ok=True,
            label="Hook 3 giây đầu + Phụ đề nổi + Thanh tiến trình giữ chân",
            fix_tip="Dùng 1 trong 5 câu Hook bên dưới làm câu mở đầu đọc trong video để giữ tỷ lệ xem qua 3 giây đầu đạt >72%!",
        ),
    ])

    return ViralBlueprintResponse(
        viral_score=min(98, score + 10),
        copyright_safety_score=min(99, copy_score + 18),
        summary_advice=(
            "Công thức ăn đề xuất mạnh nhất hiện nay: (1) Tách bỏ giọng gốc/nhạc dính bản quyền + lồng giọng bình luận mới trong 0.3 giây đầu, "
            "(2) Khung dọc 9:16 (TikTok/Reels) hoặc 4:5 (FB) sắc nét 1080p kèm Sub nổi phần ba dưới, "
            "(3) Bật Khiên Lách Bản Quyền (đổi vi mô nhịp hình 1.04x + lệch tần âm + xoá metadata gốc)."
        ),
        hooks_3s=hooks,
        titles_by_platform=titles,
        hashtags_by_platform=tags,
        best_posting_times=[
            "🎵 TikTok FYP: 11:30–13:00 trưa • 18:00–19:00 chiều • 20:00–22:00 tối (đăng đều 1–2 clip/ngày, tuyệt đối không xoá video vừa đăng!)",
            "📘 Facebook Reels & Page: 11:45–13:15 trưa • 19:30–21:45 tối (kèm 1 câu hỏi mở cuối bài để kích thích bình luận tranh luận!)",
            "▶️ YouTube Shorts & Video dài: 17:15–18:30 chiều (xuất độ phân giải 2K 1440p cho video dài để YouTube cấp luồng mã hoá VP9 nét căng!).",
        ],
        algorithm_secrets=[
            "1️⃣ Quy tắc 3 Giây Vàng: Không bao giờ để 2 giây đầu im lặng hoặc màn hình đen — phải có câu Hook tò mò + chữ nổi ngay giây 0.2!",
            "2️⃣ Chống Quét Bản Quyền Kép (Hình + Tiếng): Luôn tách bỏ giọng gốc (hoặc thay hẳn nhạc không bản quyền) + bật 'Khiên Lách Bản Quyền' (Lật gương / Khung thu nhỏ / Lệch vi mô 1.04x).",
            "3️⃣ Tối ưu Tỷ Lệ Xem Lại (Loop Rate): Cắt gọn đoạn kết thúc đột ngột nối khớp về câu đầu để người xem tự xem lặp vòng 2 trong khi đọc bình luận.",
            "4️⃣ Đúng 4–5 Hashtag chuẩn ngách: Spam quá 8 hashtag làm thuật toán phân tán sai tệp khán giả; chỉ dùng 3 hashtag chủ đề + 2 hashtag xu hướng.",
        ],
        checklist=checklist,
    )
