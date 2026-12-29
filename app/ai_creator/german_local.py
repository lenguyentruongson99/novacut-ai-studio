"""Reviewed offline German conversations with aligned Vietnamese subtitles."""
from __future__ import annotations

import re
import unicodedata

from .film_plan import FilmBrief, Portion, Shot


class LocalLessonError(ValueError):
    """Validation messages safe to display to a local lesson author."""


# Rule order disambiguates "hỏi đường tới ga" from "mua vé tàu".
SCENES = {
    "job": ("Phỏng vấn xin việc", "văn phòng sáng, tập hồ sơ trên bàn", "tập hồ sơ",
            "phong van|xin viec|bewerbung|vorstellungsgesprach|job interview"),
    "hotel": ("Đặt phòng khách sạn", "quầy lễ tân, chuông đồng và thẻ phòng", "thẻ phòng",
              "khach san|dat phong|hotel|zimmer buchen|rezeption"),
    "rent": ("Thuê nhà", "phòng khách có cửa sổ lớn, chậu cây cạnh sofa", "chùm chìa khóa",
             "thue nha|thue phong|thue can ho|tim nha|wohnung|miete|mieten|mietvertrag"),
    "lost": ("Lạc ở Berlin", "góc phố Berlin, tháp truyền hình phía xa", "bản đồ thành phố",
             "bi lac|lac duong|lac o|lac tai|verlaufen|verirrt|lost in"),
    "directions": ("Hỏi đường", "ngã tư có biển chỉ đường và lối sang đường", "biển chỉ đường",
                   "hoi duong|chi duong|tim duong|weg fragen|wegbeschreibung|wie komme ich|nach dem weg"),
    "train": ("Mua vé tàu", "nhà ga, bảng giờ và đường ray phía xa", "tấm vé tàu",
              "ve tau|di tau|ga tau|mua ve|bahnhof|zug|fahrkarte|zugticket|bahn|ticket"),
    "market": ("Đi siêu thị", "quầy trái cây có các giỏ táo và cam", "giỏ hàng",
               "sieu thi|di cho|mua sam|di mua|supermarkt|einkaufen|einkauf|markt"),
    "cafe": ("Gọi món ở quán cà phê", "quán cà phê ấm áp, đèn thả và quầy gỗ", "tách cà phê",
             "ca phe|cafe|caffe|caphe|goi mon|nha hang|quan an|kaffee|bestellen|restaurant|coffee"),
    "meet": ("Làm quen", "công viên có hàng cây và ghế dài", "chiếc ghế trong công viên",
             "lam quen|gioi thieu ban than|chao hoi|gap go|gap nhau|ket ban|ban moi|ngay dau|kennenlernen|vorstellen|begru.sung|guten tag"),
}


def topic_for(text: str) -> str | None:
    plain = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    plain = " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())
    return next((key for key, (*_, pattern) in SCENES.items()
                 if re.search(r"\b(?:" + pattern + r")\b", plain)), None)


# Each ending resolves the same question as the opening, including in a six-turn edit.
_ENDINGS = {
    "cafe": ("đặt tách cà phê có bọt sữa trước mặt khách", "nhấp một ngụm cà phê rồi mỉm cười"),
    "train": ("gật đầu xác nhận lựa chọn", "đưa vé tàu cho người nữ qua quầy"),
    "hotel": ("trao thẻ phòng qua quầy", "nhận thẻ phòng và mỉm cười nhẹ nhõm"),
    "job": ("chỉ vào ngày hẹn trên lịch để bàn", "đứng dậy bắt tay người nữ"),
    "market": ("chỉ vào giỏ táo nhỏ bên cạnh cân", "cân táo rồi đưa túi táo cho người nữ"),
    "directions": ("nhìn theo lối đi về phía công viên", "chỉ về phía thư viện bên kia công viên"),
    "lost": ("dò theo đường đi trên bản đồ", "gật đầu, vẫy tay chúc người nữ đi đường vui vẻ"),
    "rent": ("gật đầu xác nhận ngày muốn thuê", "ghi chú ngày bắt đầu thuê vào sổ tay"),
    "meet": ("đứng dậy mời người nam đi dạo", "đứng lên cùng người nữ bước theo lối đi trong công viên"),
}


def _gesture(topic: str, pos: int, count: int, prop: str, question: bool) -> str:
    if pos == 0:
        return f"ngẩng lên, mở lời với người đối diện bên cạnh {prop}"
    if pos >= count - 2:
        return _ENDINGS[topic][pos - count]
    gaze = (
        "hơi nghiêng đầu", f"liếc về phía {prop}", "khẽ nhướng mày",
        "ngả người về trước", "hạ cằm suy nghĩ", "quay vai về phía người nghe",
    )[pos % 6]
    options = (
        ("mở một bàn tay", "nhìn thẳng chờ câu trả lời", "chụm nhẹ đầu ngón tay",
         "đưa tay lên ngang ngực", "hơi nhíu mày", "giơ một ngón tay hỏi thêm")
        if question else
        ("đưa tay ra hiệu", "đưa một tay lên giải thích", "chậm rãi hạ tay",
         "nhìn lại người đối diện", "nở nụ cười nhẹ", "gật đầu xác nhận")
    )
    return f"{gaze}, {options[pos // 6]}"


def local_portion(brief: FilmBrief, offset: int, size: int, previous: Shot | None) -> Portion:
    from .german_lessons import LESSONS

    topic = topic_for(brief.idea)
    if not topic or (not brief.target_seconds and brief.count > 6):
        raise LocalLessonError(
            "Viết trên máy có 9 chủ đề, từ 2 đến 6 cảnh tùy chỉnh hoặc phim 30 giây, 1, 2, 3 phút. "
            "Hãy chọn một chủ đề mẫu hoặc chọn Ollama hay AI đã kết nối ở Cách viết để dùng ý tưởng riêng."
        )
    title, location, prop, _ = SCENES[topic]
    if brief.target_seconds:
        from .german_dialogues import dialogue

        turns = dialogue(topic, brief.german_level, brief.count)
    else:
        turns = LESSONS[topic][brief.german_level]
    character = brief.character or (
        "Hai người trưởng thành. Người nữ tóc nâu buộc cao mặc áo màu cam đất ở bên trái, "
        "người nam tóc đen đeo kính tròn mặc áo xanh ngọc ở bên phải"
    )
    setting = brief.setting or location.capitalize() + ", nắng dịu từ bên trái"
    start = previous.end if previous else f"Hai người nhìn nhau tại {location}, {prop} nằm trong tầm mắt"
    shots = []
    for pos in range(offset, offset + size):
        de, vi = turns[pos]
        female = pos % 2 == 0
        actor = "Người nữ" if female else "Người nam"
        if brief.target_seconds:
            gesture = _gesture(topic, pos, brief.count, prop, de.endswith("?"))
            camera = (
                "Trung cảnh hai người",
                f"Cận cảnh nét mặt {actor.lower()}, giữ hướng nhìn",
                f"Qua vai người nghe, lấy nét vào {actor.lower()}",
                "Trung cảnh ngang tầm mắt, giữ nguyên trục hội thoại",
            )[0 if pos == brief.count - 1 else pos % 4]
        else:
            gesture = (
                f"nghiêng đầu nhìn đối phương, bàn tay mở về phía {prop}",
                "quay sang người nữ, gật nhẹ và đưa một bàn tay lên khi đáp",
                f"nhìn vào {prop}, nhướng mày rồi ngước lên chờ câu trả lời",
                "mỉm cười, mở lòng bàn tay để giải thích",
                "hơi nghiêng người về trước, đưa một tay lên và gật đầu",
                "hạ tay, hai người nhìn nhau và mỉm cười",
            )[pos]
            camera = ("Trung cảnh hai người" if pos in (0, brief.count - 1)
                      else f"Máy tiến nhẹ về phía {actor.lower()}")
        end = f"{actor} {gesture.split(',')[-1].strip()}, giữ nguyên vị trí tại {location}"
        if brief.target_seconds and pos >= brief.count - 2:
            end = f"{actor} {gesture} tại {location}"
        elif not brief.target_seconds and pos == 5:
            end = "Hai người mỉm cười với nhau"
        shots.append(Shot(index=pos + 1, title=f"{title} · {pos + 1}", start=start, end=end,
                          action=f"{actor} {gesture}.",
                          camera=camera,
                          speaker="female" if female else "male", narration=de, translation=vi))
        start = end
    return Portion(title=f"{title} · {brief.german_level}", character=character, setting=setting, shots=shots)
