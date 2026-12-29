"""Small, reviewed conversation starters for installations without a writing model."""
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


def local_portion(brief: FilmBrief, offset: int, size: int, previous: Shot | None) -> Portion:
    from .german_lessons import LESSONS

    topic = topic_for(brief.idea)
    if not topic or brief.count > 6:
        raise LocalLessonError(
            "Viết trên máy có 9 chủ đề hội thoại, mỗi chủ đề từ 2 đến 6 cảnh. "
            "Hãy chọn một chủ đề mẫu hoặc chọn Ollama hay AI đã kết nối ở Cách viết để dùng ý tưởng riêng."
        )
    title, location, prop, _ = SCENES[topic]
    character = brief.character or (
        "Hai người trưởng thành. Người nữ tóc nâu buộc cao mặc áo màu cam đất ở bên trái, "
        "người nam tóc đen đeo kính tròn mặc áo xanh ngọc ở bên phải"
    )
    setting = brief.setting or location.capitalize() + ", nắng dịu từ bên trái"
    start = previous.end if previous else f"Hai người nhìn nhau tại {location}, {prop} nằm trong tầm mắt"
    shots = []
    for pos in range(offset, offset + size):
        de, vi = LESSONS[topic][brief.german_level][pos]
        female = pos % 2 == 0
        actor = "Người nữ" if female else "Người nam"
        gesture = (
            f"nghiêng đầu nhìn đối phương, bàn tay mở về phía {prop}",
            "quay sang người nữ, gật nhẹ và đưa một bàn tay lên khi đáp",
            f"nhìn vào {prop}, nhướng mày rồi ngước lên chờ câu trả lời",
            "mỉm cười, mở lòng bàn tay để giải thích",
            "hơi nghiêng người về trước, đưa một tay lên và gật đầu",
            "hạ tay, hai người nhìn nhau và mỉm cười",
        )[pos]
        end = f"{actor} {gesture.split(',')[-1].strip()}, giữ nguyên vị trí tại {location}" if pos < 5 else "Hai người mỉm cười với nhau"
        shots.append(Shot(index=pos + 1, title=f"{title} · {pos + 1}", start=start, end=end,
                          action=f"{actor} {gesture}.",
                          camera="Trung cảnh hai người" if pos in (0, brief.count - 1)
                          else f"Máy tiến nhẹ về phía {actor.lower()}",
                          speaker="female" if female else "male", narration=de, translation=vi))
        start = end
    return Portion(title=f"{title} · {brief.german_level}", character=character, setting=setting, shots=shots)
