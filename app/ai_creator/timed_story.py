"""Optional action beats for common single-sentence local film ideas."""
from __future__ import annotations


def _cut(groups: tuple[tuple[str, ...], ...], count: int) -> list[str]:
    # Keep the outcome of each beat at every length. Longer edits also show
    # what sets it up, the first attempt, and the reaction to it.
    positions = {6: (5,), 12: (0, 5), 24: (0, 1, 3, 5), 36: range(6)}[count]
    result = [group[i] for group in groups for i in positions]
    result[0] = groups[0][0]
    return result


def space_story(idea: str, crew: str, count: int) -> list[str]:
    return _cut((
        (
            f"{idea} trên con tàu bạc nhỏ",
            "Mũi tàu hướng về khoảng tối giữa những vì sao.",
            "Một vệt sáng cuối ngày in lên cửa kính.",
            "Đèn trong khoang lái chuyển từ đỏ sang xanh.",
            "Bệ phóng thu dần hai cánh tay thép.",
            "Con tàu bạc rời khỏi quỹ đạo.",
        ),
        (
            "Giữa màn đêm, một tín hiệu xanh bất ngờ lóe lên.",
            "Đốm sáng nhấp nháy ba lần rồi biến mất.",
            "Ăng ten trên nóc tàu xoay nửa vòng.",
            "Tín hiệu lại hiện lên, lần này gần hơn.",
            "Một đường mảnh nối hai điểm sáng trên bản đồ.",
            f"{crew} đổi hướng theo tín hiệu xanh bí ẩn.",
        ),
        (
            "Phía trước là cả một vành đai đầy đá.",
            "Một tảng đá lăn chậm qua cửa kính.",
            "Từng mảnh vụn lấp lánh dưới ánh sao.",
            "Đường đi trên bản đồ bỗng bị che kín.",
            "Đèn cảnh báo trong khoang lái chớp đỏ.",
            "Con tàu phải dừng trước vành đai đá.",
        ),
        (
            "Giữa hai tảng đá có một khe hẹp.",
            "Khe hở rộng dần theo vòng quay của vành đai.",
            "Tín hiệu xanh lại lóe lên bên kia khe đá.",
            "Mũi tàu nghiêng theo hướng mở của khe hẹp.",
            "Hai động cơ phụ bừng sáng trong tích tắc.",
            f"{crew} lái tàu lách qua khe đá vừa mở.",
        ),
        (
            "Bên kia vành đai, một hành tinh xanh hiện ra.",
            "Từng dải mây mỏng cuộn trên mặt đại dương.",
            "Một hòn đảo nhỏ hiện lên giữa làn nước.",
            "Từ đó, một luồng sáng xanh quét lên bầu trời.",
            "Ống kính trên tàu xoay về phía nguồn sáng.",
            "Tín hiệu đến từ ngọn hải đăng trên hành tinh xanh.",
        ),
        (
            "Trên đỉnh tháp, ngọn đèn quay đều từng vòng.",
            "Con tàu chớp đèn đáp lại ba lần.",
            "Một lúc sau, ngọn đèn trên đảo cũng chớp ba lần.",
            "Lần đầu tiên, tín hiệu ấy có lời hồi đáp.",
            "Ánh mặt trời trải thành một con đường trên biển.",
            f"{crew} ngắm bình minh từ quỹ đạo an toàn.",
        ),
    ), count)


def search_story(idea: str, hero: str, target: str, count: int, *, pet: bool, bell: bool) -> list[str]:
    clue = "những dấu chân nhỏ" if pet else "một vệt dài trên nền đất"
    signal = "tiếng kêu quen thuộc" if pet else "tiếng chuông ngân" if bell else "vệt sáng lạ"
    discovery = (
        f"{target} thò đầu ra khỏi chỗ nấp."
        if pet else f"{target} lộ ra dưới tấm vải."
    )
    ending = (
        f"{hero} ôm chặt {target} vừa tìm thấy."
        if pet else f"Cuối cùng {hero} đã tìm lại được {target}."
    )
    return _cut((
        (
            idea,
            f"{hero} quay về chỗ quen thuộc.",
            "Một tấm vải nhỏ còn nằm đó.",
            "Dưới tấm vải chẳng còn gì cả.",
            "Một cơn gió cuốn những chiếc lá khô đi.",
            f"{hero} vẫn chưa thấy {target}.",
        ),
        (
            "Ở mép đường, một chiếc lá khẽ lay động.",
            f"{hero} cúi xuống nhìn kỹ hơn.",
            "Mấy hạt cát văng ra từ dưới lớp lá.",
            "Một dấu vết mờ hiện lên trên đất.",
            "Dấu vết ấy kéo dài qua vũng nước nhỏ.",
            f"{hero} phát hiện {clue}.",
        ),
        (
            "Dấu vết dẫn đến một lối đi hẹp.",
            "Hai bên lối đi chất đầy những chiếc giỏ.",
            f"{hero} đi chậm lại giữa hai hàng giỏ.",
            "Qua khỏi lối hẹp, con đường rẽ thành hai nhánh.",
            "Trước mặt chỉ còn những viên đá lát đường.",
            f"{hero} mất dấu ngay chỗ rẽ.",
        ),
        (
            "Từ bên trái vang lên tiếng xào xạc.",
            "Một mảnh giấy lăn ra rồi mắc vào bụi cây.",
            "Con đường bên trái vẫn vắng tanh.",
            f"{hero} quay sang lối bên phải.",
            "Ở cuối đường có một chiếc giỏ bị lật.",
            f"{hero} chú ý đến {signal} bên phải.",
        ),
        (
            f"{hero} tiến đến chiếc giỏ nằm nghiêng.",
            "Một tấm vải dài phủ kín miệng giỏ.",
            "Mép vải phập phồng theo từng cơn gió.",
            "Một góc vải tuột khỏi quai giỏ.",
            f"{hero} cúi sát xuống nhìn vào trong.",
            discovery[:1].upper() + discovery[1:],
        ),
        (
            f"{hero} mừng rỡ tiến lại gần.",
            "Chiếc giỏ khẽ nghiêng rồi từ từ lăn sang bên.",
            "Mấy chiếc lá dưới đáy giỏ rơi lả tả.",
            "Lối ra bây giờ đã rộng mở.",
            "Cơn gió dịu đi, chiếc giỏ ngừng lăn.",
            ending,
        ),
    ), count)
