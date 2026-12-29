"""Short, original German conversations. The woman starts every exchange."""


def _turns(dialogue: str) -> list[tuple[str, str]]:
    return [(de, vi) for de, vi in (line.split("|") for line in dialogue.strip().splitlines())]


LESSONS: dict[str, dict[str, list[tuple[str, str]]]] = {
    "cafe": {
        "A1": _turns("""
Was möchten Sie trinken?|Anh muốn uống gì ạ?
Einen Kaffee, bitte.|Cho tôi một cà phê.
Mit Milch oder ohne Milch?|Có sữa hay không sữa ạ?
Mit Milch, aber ohne Zucker.|Có sữa nhưng không đường.
Möchten Sie auch Kuchen?|Anh có muốn ăn bánh ngọt nữa không?
Ja, ein Stück Apfelkuchen, bitte.|Có, cho tôi một miếng bánh táo.
"""),
        "A2": _turns("""
Haben Sie schon gewählt?|Anh đã chọn món chưa ạ?
Ja, ich hätte gern einen Cappuccino.|Rồi, cho tôi một tách cappuccino.
Vertragen Sie normale Milch?|Anh uống được sữa thường chứ?
Leider nicht. Haben Sie Hafermilch?|Tiếc là không. Quán có sữa yến mạch không?
Ja, die kostet fünfzig Cent extra.|Có, loại đó tính thêm năm mươi xu.
Das passt. Dann bitte mit Hafermilch.|Được ạ. Vậy cho tôi dùng sữa yến mạch.
"""),
        "B1": _turns("""
Wie schmeckt Ihnen der Kaffee?|Anh thấy vị cà phê thế nào?
Er ist gut, aber etwas zu stark.|Ngon, nhưng hơi đậm quá.
Soll ich Ihnen etwas heiße Milch bringen?|Tôi mang thêm ít sữa nóng cho anh nhé?
Gern, dann schmeckt er bestimmt milder.|Vâng, như vậy chắc vị sẽ dịu hơn.
Sagen Sie Bescheid, falls Sie mehr brauchen.|Cần thêm thì anh cứ nói nhé.
Danke, jetzt ist er genau richtig.|Cảm ơn, giờ thì vừa đúng ý tôi rồi.
"""),
        "B2": _turns("""
Darf ich Ihnen unsere Hausmischung empfehlen?|Tôi giới thiệu anh loại cà phê riêng của quán nhé?
Gern, sofern sie nicht zu säuerlich schmeckt.|Được, miễn là vị không quá chua.
Sie ist kräftig, mit einer leichten Schokoladennote.|Vị khá đậm, thoảng chút hương sô cô la.
Könnten Sie mir zunächst eine Kostprobe anbieten?|Chị có thể cho tôi nếm thử trước không?
Natürlich. Wie finden Sie den Nachgeschmack?|Tất nhiên rồi. Anh thấy hậu vị thế nào?
Überraschend mild. Davon nehme ich eine Tasse.|Dịu hơn tôi tưởng. Cho tôi một tách loại này.
"""),
        "C1": _turns("""
Welches Aroma schätzen Sie bei einem Espresso?|Anh thích hương vị nào ở một tách espresso?
Ich bevorzuge eine ausgeprägte, natürliche Süße.|Tôi thích vị ngọt tự nhiên rõ nét.
Dann käme diese Röstung für Sie infrage.|Vậy loại cà phê rang này có thể hợp với anh.
Überlagert die Süße nicht die feinen Fruchtnoten?|Vị ngọt có lấn át hương trái cây tinh tế không?
Im Gegenteil, sie unterstreicht die fruchtigen Nuancen.|Ngược lại, vị ngọt làm nổi bật các sắc thái hương trái cây.
Das klingt vielversprechend. Ich probiere ihn pur.|Nghe có vẻ hấp dẫn đấy. Tôi sẽ thử uống nguyên chất.
"""),
    },
    "train": {
        "A1": _turns("""
Wann fährt der Zug nach Berlin?|Mấy giờ tàu đi Berlin khởi hành?
Um neun Uhr.|Lúc chín giờ.
Was kostet eine Fahrkarte?|Một vé giá bao nhiêu?
Dreißig Euro. Einfach oder hin und zurück?|Ba mươi euro. Một chiều hay khứ hồi?
Einfach, bitte. Von welchem Gleis?|Cho tôi vé một chiều. Tàu chạy từ đường ray số mấy?
Von Gleis vier. Gute Reise!|Đường ray số bốn. Chúc chị đi đường vui vẻ!
"""),
        "A2": _turns("""
Gibt es heute einen Direktzug nach Berlin?|Hôm nay có tàu chạy thẳng tới Berlin không?
Ja, der nächste fährt um zwölf.|Có, chuyến tiếp theo chạy lúc mười hai giờ.
Kann ich noch einen Platz reservieren?|Tôi còn đặt chỗ được không?
Ja. Möchten Sie am Fenster sitzen?|Được. Chị muốn ngồi cạnh cửa sổ không?
Sehr gern. Ich fahre allein.|Có chứ. Tôi đi một mình.
Hier sind Ihre Fahrkarte und Ihre Reservierung.|Đây là vé và giấy đặt chỗ của chị.
"""),
        "B1": _turns("""
Wie komme ich möglichst günstig nach Berlin?|Làm sao để tôi đến Berlin với chi phí thấp nhất?
Wenn Sie abends fahren, sparen Sie zwanzig Euro.|Nếu đi buổi tối, chị sẽ tiết kiệm được hai mươi euro.
Muss ich dann unterwegs umsteigen?|Vậy tôi có phải đổi tàu giữa đường không?
Ja, aber Sie haben dafür genug Zeit.|Có, nhưng chị có đủ thời gian để đổi tàu.
Gut, dann nehme ich die spätere Verbindung.|Được, vậy tôi chọn chuyến muộn hơn.
Hier ist Ihre Fahrkarte. Gute Reise!|Đây là vé của chị. Chúc chị đi đường vui vẻ!
"""),
        "B2": _turns("""
Wäre meine Fahrkarte nach Berlin noch umbuchbar?|Vé đi Berlin của tôi còn đổi chuyến được không?
Das hängt vom gebuchten Tarif ab.|Điều đó tùy thuộc vào loại vé chị đã đặt.
Ich müsste bereits einen Tag früher anreisen.|Tôi cần đến sớm hơn một ngày.
Ihr Tarif erlaubt Änderungen gegen Aufpreis.|Loại vé của chị cho phép đổi nếu trả thêm phí.
Mit welchen Mehrkosten müsste ich rechnen?|Tôi sẽ phải trả thêm khoảng bao nhiêu?
Insgesamt wären es fünfzehn Euro.|Tổng cộng sẽ là mười lăm euro.
"""),
        "C1": _turns("""
Inwiefern bin ich an diesen Zug gebunden?|Tôi bị ràng buộc phải đi đúng chuyến này đến mức nào?
Die Zugbindung gilt ausschließlich für den Fernverkehr.|Quy định đi đúng chuyến chỉ áp dụng cho tàu đường dài.
Die Regionalbahn könnte ich demnach früher nehmen?|Vậy tôi có thể đi chuyến tàu vùng sớm hơn đúng không?
Durchaus, sofern die gebuchte Strecke unverändert bleibt.|Hoàn toàn được, miễn là lộ trình đã đặt vẫn giữ nguyên.
Dann bleibt mir in Berlin mehr Zeit?|Vậy tôi sẽ có thêm thời gian ở Berlin sao?
Nein, lediglich Ihr Zeitpuffer beim Umsteigen wächst.|Không, chỉ có thời gian dự phòng khi đổi tàu tăng lên thôi.
"""),
    },
    "job": {
        "A1": _turns("""
Wie heißen Sie?|Anh tên gì?
Ich heiße Lukas Weber.|Tôi tên là Lukas Weber.
Wo arbeiten Sie jetzt?|Hiện giờ anh làm việc ở đâu?
Ich arbeite in einem Café.|Tôi làm việc ở một quán cà phê.
Können Sie auch samstags arbeiten?|Anh có thể làm việc cả vào thứ Bảy không?
Ja, das ist kein Problem.|Vâng, việc đó không thành vấn đề.
"""),
        "A2": _turns("""
Haben Sie schon im Verkauf gearbeitet?|Anh đã từng làm công việc bán hàng chưa?
Ja, zwei Jahre in einem Supermarkt.|Rồi, tôi đã làm hai năm tại một siêu thị.
Was haben Sie dort gemacht?|Ở đó anh làm những việc gì?
Ich habe Kunden beraten und kassiert.|Tôi tư vấn cho khách và thu tiền.
Wann könnten Sie bei uns anfangen?|Khi nào anh có thể bắt đầu làm ở đây?
Ich könnte nächsten Montag anfangen.|Tôi có thể bắt đầu vào thứ Hai tới.
"""),
        "B1": _turns("""
Warum möchten Sie die Stelle wechseln?|Tại sao anh muốn chuyển việc?
Weil ich gern mehr Verantwortung übernehmen möchte.|Vì tôi muốn đảm nhận nhiều trách nhiệm hơn.
Haben Sie schon ein Team geleitet?|Anh đã từng dẫn dắt một nhóm chưa?
Ja, als meine Chefin im Urlaub war.|Rồi, khi sếp tôi nghỉ phép.
Was haben Sie dabei gelernt?|Qua đó anh đã học được gì?
Dass klare Aufgaben allen die Arbeit erleichtern.|Tôi học được rằng nhiệm vụ rõ ràng giúp mọi người làm việc dễ hơn.
"""),
        "B2": _turns("""
Wie gehen Sie mit widersprüchlichen Erwartungen um?|Anh xử lý những kỳ vọng trái ngược nhau thế nào?
Zunächst kläre ich, welche Ziele Vorrang haben.|Trước hết, tôi làm rõ những mục tiêu nào được ưu tiên.
Und falls sich niemand festlegen möchte?|Còn nếu không ai muốn đưa ra quyết định thì sao?
Dann würde ich konkrete Alternativen gegenüberstellen.|Khi đó tôi sẽ đối chiếu các phương án cụ thể.
Woran würden Sie die Entscheidung festmachen?|Anh sẽ dựa vào đâu để đưa ra quyết định?
An den Folgen für Kunden und Mitarbeitende.|Dựa vào tác động đối với khách hàng và nhân viên.
"""),
        "C1": _turns("""
Wann haben Sie zuletzt eine Entscheidung revidiert?|Lần gần nhất anh xem xét lại và thay đổi quyết định là khi nào?
Kürzlich, als sich unsere Annahmen als unbegründet erwiesen.|Gần đây, khi những giả định của chúng tôi hóa ra thiếu cơ sở.
Wie vermittelten Sie dem Team diesen Kurswechsel?|Anh đã giải thích việc đổi hướng này với nhóm thế nào?
Ich legte meine Fehleinschätzung offen.|Tôi thẳng thắn thừa nhận mình đã đánh giá sai.
Litt darunter nicht Ihre Glaubwürdigkeit?|Uy tín của anh không bị ảnh hưởng sao?
Eher hätte mangelnde Transparenz das Vertrauen untergraben.|Sự thiếu minh bạch mới dễ làm xói mòn lòng tin hơn.
"""),
    },
    "market": {
        "A1": _turns("""
Wo finde ich die Äpfel?|Tôi có thể tìm táo ở đâu?
Gleich hier, neben den Birnen.|Ngay đây, cạnh những quả lê.
Was kostet ein Kilo?|Một ki-lô-gam giá bao nhiêu?
Zwei Euro. Möchten Sie eine Tüte?|Hai euro. Chị có muốn lấy túi không?
Nein, danke. Ich habe eine Tasche.|Không, cảm ơn. Tôi có túi rồi.
Dann bitte hier an der Kasse bezahlen.|Vậy mời chị thanh toán tại quầy này.
"""),
        "A2": _turns("""
Ist dieser Käse heute im Angebot?|Hôm nay loại phô mai này có giảm giá không?
Ja, aber nur die große Packung.|Có, nhưng chỉ áp dụng cho gói lớn.
Wie viel kostet die große Packung?|Gói lớn giá bao nhiêu?
Vier Euro statt sechs Euro.|Bốn euro thay vì sáu euro.
Dann nehme ich zwei Packungen.|Vậy tôi lấy hai gói.
Das macht zusammen acht Euro.|Tổng cộng là tám euro.
"""),
        "B1": _turns("""
Kann ich diesen Joghurt noch umtauschen?|Tôi còn đổi được hộp sữa chua này không?
Ja. Was stimmt denn damit nicht?|Được. Hộp sữa chua có vấn đề gì vậy?
Als ich heimkam, war der Deckel offen.|Khi về tới nhà, tôi thấy nắp hộp bị mở.
Haben Sie den Kassenbon noch dabei?|Chị còn mang theo hóa đơn không?
Ja, ich habe ihn extra aufgehoben.|Có, tôi đã giữ lại để phòng khi cần.
Dann können Sie einen neuen Joghurt nehmen.|Vậy chị có thể lấy một hộp sữa chua mới.
"""),
        "B2": _turns("""
Wieso wird mir der volle Preis berechnet?|Tại sao tôi lại phải trả nguyên giá?
Der Rabatt gilt nur mit Kundenkarte.|Ưu đãi này chỉ áp dụng khi có thẻ khách hàng.
Darauf wurde am Regal allerdings kaum hingewiesen.|Tuy nhiên, trên kệ hầu như không ghi rõ điều đó.
Sie haben recht, der Hinweis ist winzig.|Chị nói đúng, dòng ghi chú ấy bé xíu.
Könnten Sie den Artikel bitte wieder stornieren?|Anh có thể hủy món hàng này giúp tôi không?
Selbstverständlich, ich nehme ihn von der Rechnung.|Tất nhiên, tôi sẽ bỏ món đó khỏi hóa đơn.
"""),
        "C1": _turns("""
Worauf bezieht sich die Angabe „regional“ genau?|Cụ thể thì nhãn “địa phương” chỉ điều gì?
Sie bezieht sich ausschließlich auf die Verarbeitung.|Nhãn đó chỉ đề cập đến khâu chế biến.
Die Herkunft der Zutaten bleibt demnach offen?|Vậy nguồn gốc nguyên liệu vẫn chưa rõ sao?
Zumindest lässt sich daraus nichts darüber ableiten.|Ít nhất thì không thể suy ra điều đó từ nhãn này.
Das halte ich für ausgesprochen irreführend.|Tôi thấy điều đó hết sức dễ gây hiểu lầm.
Ich gebe Ihre Rückmeldung an den Einkauf weiter.|Tôi sẽ chuyển phản hồi của chị đến bộ phận thu mua.
"""),
    },
    "directions": {
        "A1": _turns("""
Entschuldigung, wo ist die Post?|Xin lỗi, bưu điện ở đâu ạ?
Gehen Sie hier geradeaus.|Chị đi thẳng theo đường này.
Und dann links?|Rồi rẽ trái ạ?
Nein, dann rechts.|Không, sau đó rẽ phải.
Ist die Post neben der Bank?|Bưu điện ở cạnh ngân hàng phải không?
Ja, genau dort.|Vâng, đúng ở đó.
"""),
        "A2": _turns("""
Wie komme ich zum Rathaus?|Tôi đến tòa thị chính bằng cách nào?
Gehen Sie bis zur zweiten Ampel.|Chị đi đến đèn giao thông thứ hai.
Muss ich dort die Straße überqueren?|Tôi có phải sang đường ở đó không?
Ja, und dann biegen Sie links ab.|Có, sau đó chị rẽ trái.
Wie lange brauche ich zu Fuß?|Tôi đi bộ mất bao lâu?
Ungefähr zehn Minuten.|Khoảng mười phút.
"""),
        "B1": _turns("""
Können Sie mir den Weg zur Stadtbibliothek erklären?|Anh chỉ cho tôi đường đến thư viện thành phố được không?
Natürlich. Normalerweise gehen Sie über die Brücke.|Tất nhiên. Bình thường chị đi qua cầu.
Aber die Brücke ist heute gesperrt.|Nhưng hôm nay cầu bị chặn rồi.
Dann nehmen Sie den Weg durch den Park.|Vậy chị đi theo lối xuyên qua công viên nhé.
Komme ich dort am Spielplatz vorbei?|Đi đường đó tôi có đi ngang sân chơi không?
Ja, dahinter sehen Sie schon den Eingang.|Có, ngay sau sân chơi là chị thấy lối vào rồi.
"""),
        "B2": _turns("""
Welchen Weg würden Sie mit Kinderwagen empfehlen?|Anh khuyên tôi nên đi đường nào nếu đẩy xe em bé?
Über den Marktplatz kommen Sie ohne Treppen durch.|Đi qua quảng trường chợ thì chị sẽ tránh được cầu thang.
Auch wenn dort gerade der Wochenmarkt stattfindet?|Kể cả khi chợ phiên đang họp ở đó sao?
Dann wäre die Uferpromenade wohl angenehmer.|Vậy có lẽ đường dạo ven sông sẽ dễ đi hơn.
Wie groß wäre der Umweg ungefähr?|Đi vòng như vậy sẽ xa thêm khoảng bao nhiêu?
Sie müssten etwa fünfhundert Meter weiter laufen.|Chị sẽ phải đi bộ thêm khoảng năm trăm mét.
"""),
        "C1": _turns("""
Ist die ausgeschilderte Umleitung tatsächlich barrierefrei?|Lối đi vòng có biển chỉ dẫn thực sự phù hợp với người khuyết tật chứ?
Nur bedingt, das Gefälle ist stellenweise beträchtlich.|Chỉ phần nào thôi, có những đoạn dốc đáng kể.
Welche Alternative käme für Rollstuhlfahrer infrage?|Người dùng xe lăn có thể chọn lối nào khác?
Der Innenhof bietet einen stufenlosen Durchgang.|Có một lối đi không bậc thang xuyên qua sân trong.
Ist der denn für die Öffentlichkeit zugänglich?|Mọi người đều có thể đi qua đó sao?
Tagsüber schon, abends wird er allerdings verschlossen.|Ban ngày thì được, nhưng buổi tối lối đó bị khóa.
"""),
    },
    "rent": {
        "A1": _turns("""
Ist die Wohnung noch frei?|Căn hộ còn trống không ạ?
Ja, sie ist noch frei.|Vâng, căn hộ vẫn còn trống.
Wie viele Zimmer hat sie?|Căn hộ có mấy phòng?
Zwei Zimmer, eine Küche und ein Bad.|Hai phòng, một bếp và một phòng tắm.
Wie hoch ist die Miete?|Tiền thuê là bao nhiêu?
Achthundert Euro im Monat.|Tám trăm euro một tháng.
"""),
        "A2": _turns("""
Wann kann ich die Wohnung besichtigen?|Khi nào tôi có thể đến xem căn hộ?
Haben Sie morgen Nachmittag Zeit?|Chiều mai chị có thời gian không?
Ja, aber erst ab vier Uhr.|Có, nhưng phải từ bốn giờ trở đi.
Dann treffen wir uns um halb fünf.|Vậy chúng ta gặp nhau lúc bốn giờ rưỡi.
Soll ich etwas mitbringen?|Tôi có cần mang theo gì không?
Nein, für morgen brauchen Sie nichts.|Không, ngày mai chị chưa cần mang gì cả.
"""),
        "B1": _turns("""
Sind die Heizkosten in der Miete enthalten?|Tiền thuê đã bao gồm chi phí sưởi chưa?
Ja, aber den Strom bezahlen Sie selbst.|Rồi, nhưng chị tự trả tiền điện.
Kann ich einziehen, sobald ich unterschrieben habe?|Tôi có thể dọn vào ngay sau khi ký không?
Erst wenn die Küche fertig ist.|Phải đợi đến khi nhà bếp làm xong.
Wissen Sie schon, wie lange das dauert?|Anh đã biết việc đó mất bao lâu chưa?
Der Handwerker braucht noch etwa eine Woche.|Người thợ còn cần khoảng một tuần nữa.
"""),
        "B2": _turns("""
Wären Sie bereit, über die Miete zu verhandeln?|Anh có sẵn lòng thương lượng về tiền thuê không?
Das hängt davon ab, was Sie vorschlagen.|Còn tùy vào đề xuất của chị.
Ich könnte die Renovierung auf eigene Kosten übernehmen.|Tôi có thể tự bỏ tiền sửa sang căn hộ.
Im Gegenzug erwarten Sie einen Mietnachlass?|Đổi lại, chị mong được giảm tiền thuê đúng không?
Genau, zumindest für die ersten drei Monate.|Đúng vậy, ít nhất là trong ba tháng đầu.
Darüber lässt sich reden. Schicken Sie mir Details.|Chuyện đó có thể bàn được. Chị gửi tôi thông tin chi tiết nhé.
"""),
        "C1": _turns("""
Wie rechtfertigen Sie die erhöhte Nebenkostenvorauszahlung?|Anh giải thích thế nào về việc tăng khoản tạm ứng phụ phí?
Ausschlaggebend war der Mehrverbrauch im vergangenen Winter.|Nguyên nhân chính là mức tiêu thụ tăng vào mùa đông vừa qua.
Inwiefern ist dieser Winter überhaupt repräsentativ?|Liệu mùa đông đó có tính đại diện đến mức nào?
Zugegeben, die Temperaturen waren außergewöhnlich niedrig.|Phải thừa nhận rằng nhiệt độ khi ấy thấp bất thường.
Könnten wir stattdessen den mehrjährigen Durchschnitt zugrunde legen?|Thay vào đó, ta có thể căn cứ vào mức trung bình nhiều năm không?
Einverstanden, ich passe die Vorauszahlung entsprechend an.|Đồng ý, tôi sẽ điều chỉnh khoản tạm ứng cho phù hợp.
"""),
    },
    "meet": {
        "A1": _turns("""
Hallo, wie heißt du?|Chào bạn, bạn tên gì?
Ich heiße Paul. Und du?|Mình tên Paul. Còn bạn?
Ich bin Mia. Woher kommst du?|Mình là Mia. Bạn đến từ đâu?
Ich komme aus Hamburg. Und du?|Mình đến từ Hamburg. Còn bạn?
Aus Köln. Wohnst du jetzt hier?|Từ Köln. Giờ bạn sống ở đây à?
Ja, gleich um die Ecke.|Ừ, ngay gần đây thôi.
"""),
        "A2": _turns("""
Bist du auch neu im Deutschkurs?|Bạn cũng mới tham gia lớp tiếng Đức à?
Ja, heute ist mein erster Tag.|Ừ, hôm nay là buổi đầu tiên của mình.
Warum lernst du Deutsch?|Tại sao bạn học tiếng Đức?
Ich möchte später in München studieren.|Sau này mình muốn học đại học ở München.
Wollen wir zusammen für den Test üben?|Chúng mình cùng ôn bài cho bài kiểm tra nhé?
Gerne! Passt dir morgen Nachmittag?|Được chứ! Chiều mai bạn có tiện không?
"""),
        "B1": _turns("""
Woher kennst du eigentlich die Gastgeberin?|Mà bạn quen chủ tiệc qua đâu vậy?
Wir haben uns beim Wandern kennengelernt.|Bọn mình quen nhau khi đi bộ đường dài.
Gehst du oft in die Berge?|Bạn có hay đi leo núi không?
Ja, wenn ich am Wochenende frei habe.|Có, khi nào mình được nghỉ cuối tuần.
Ich würde gern einmal mitkommen.|Mình cũng muốn có dịp đi cùng.
Klar, ich sage dir beim nächsten Mal Bescheid.|Được chứ, lần tới mình sẽ báo bạn.
"""),
        "B2": _turns("""
Was hat dich ausgerechnet nach Leipzig verschlagen?|Cơ duyên nào đưa bạn đến Leipzig vậy?
Ein Austauschsemester. Eigentlich wollte ich danach zurück.|Một học kỳ trao đổi. Thật ra sau đó mình định về.
Was hat dich dann zum Bleiben bewegt?|Vậy điều gì đã khiến bạn quyết định ở lại?
Obwohl mir Freunde fehlten, fühlte ich mich wohl.|Dù thiếu bạn bè, mình vẫn cảm thấy thoải mái.
Hast du inzwischen Anschluss gefunden?|Giờ bạn đã kết bạn được chưa?
Ja, durch den Chor kenne ich viele Leute.|Rồi, nhờ dàn hợp xướng mà mình quen được nhiều người.
"""),
        "C1": _turns("""
Was reizt dich an solchen Netzwerkveranstaltungen?|Điều gì thu hút bạn ở những sự kiện kết nối như thế này?
Mich interessieren vor allem die zufälligen Begegnungen.|Mình đặc biệt quan tâm đến những cuộc gặp tình cờ.
Verfolgst du dabei keinerlei berufliche Absichten?|Khi ấy bạn hoàn toàn không có mục đích nghề nghiệp nào sao?
Doch, bloß möchte ich nichts erzwingen.|Có chứ, mình chỉ không muốn gượng ép điều gì.
Das nimmt dem Kennenlernen wohl den Druck.|Có lẽ như thế sẽ bớt áp lực khi làm quen.
Genau, daraus ergeben sich oft unerwartete Gemeinsamkeiten.|Đúng vậy, nhờ thế mà người ta thường tìm ra những điểm chung bất ngờ.
"""),
    },
    "hotel": {
        "A1": _turns("""
Guten Tag! Haben Sie reserviert?|Xin chào! Anh đã đặt phòng chưa?
Nein, haben Sie ein Zimmer frei?|Chưa, khách sạn còn phòng trống không?
Ja, für wie viele Nächte?|Còn ạ, anh ở mấy đêm?
Für zwei Nächte. Was kostet das?|Hai đêm. Giá bao nhiêu vậy?
Sechzig Euro pro Nacht, mit Frühstück.|Sáu mươi euro một đêm, bao gồm bữa sáng.
Gut, ich nehme das Zimmer.|Được, tôi lấy phòng đó.
"""),
        "A2": _turns("""
Wann möchten Sie anreisen?|Anh muốn đến nhận phòng khi nào?
Am Freitag. Wir bleiben bis Sonntag.|Thứ Sáu. Chúng tôi ở đến Chủ nhật.
Brauchen Sie ein Doppelzimmer?|Anh cần một phòng đôi phải không?
Ja, am liebsten mit Balkon.|Vâng, tốt nhất là phòng có ban công.
Wir haben noch eins im zweiten Stock.|Chúng tôi còn một phòng ở tầng hai.
Dann reservieren Sie es bitte für uns.|Vậy xin chị đặt phòng đó cho chúng tôi.
"""),
        "B1": _turns("""
Möchten Sie ein Zimmer mit Meerblick buchen?|Anh muốn đặt phòng nhìn ra biển không?
Lieber ein ruhiges Zimmer, weil ich arbeiten muss.|Tôi muốn phòng yên tĩnh hơn vì tôi phải làm việc.
Dann empfehle ich Ihnen ein Zimmer zum Innenhof.|Vậy tôi gợi ý anh chọn phòng hướng ra sân trong.
Gibt es dort auch einen Schreibtisch?|Trong phòng đó cũng có bàn làm việc chứ?
Ja, und das WLAN ist kostenlos.|Có, và Wi-Fi được miễn phí.
Das klingt gut. Ich buche für drei Nächte.|Nghe hay đấy. Tôi đặt ba đêm.
"""),
        "B2": _turns("""
Benötigen Sie eine flexible Buchung?|Anh cần loại đặt phòng linh hoạt không?
Ja, da sich mein Termin verschieben könnte.|Có, vì lịch hẹn của tôi có thể thay đổi.
Dann wäre der flexible Tarif sinnvoll.|Vậy mức giá linh hoạt sẽ phù hợp.
Bis wann könnte ich kostenlos stornieren?|Tôi có thể hủy miễn phí đến khi nào?
Bis achtzehn Uhr am Vortag Ihrer Anreise.|Đến mười tám giờ ngày trước ngày anh đến.
Den Aufpreis nehme ich dafür in Kauf.|Vì quyền lợi đó, tôi chấp nhận trả thêm phí.
"""),
        "C1": _turns("""
Welche Rahmenbedingungen gelten für Ihre Gruppenreise?|Chuyến đi theo đoàn của anh có những điều kiện chung nào?
Die endgültige Teilnehmerzahl steht noch aus.|Số người tham gia cuối cùng vẫn chưa được chốt.
Wir könnten Ihnen vorläufig zehn Zimmer freihalten.|Chúng tôi có thể tạm giữ mười phòng cho đoàn.
Bis wann müssten wir uns verbindlich festlegen?|Chậm nhất khi nào chúng tôi phải xác nhận chính thức?
Spätestens vier Wochen vor der geplanten Anreise.|Muộn nhất là bốn tuần trước ngày dự kiến đến.
Dann lassen Sie uns das schriftlich festhalten.|Vậy chúng ta hãy ghi nhận thỏa thuận này bằng văn bản.
"""),
    },
    "lost": {
        "A1": _turns("""
Entschuldigung, bin ich hier am Alexanderplatz?|Xin lỗi, đây có phải là quảng trường Alexanderplatz không?
Nein, das ist der Potsdamer Platz.|Không, đây là quảng trường Potsdamer Platz.
Oh, ich bin hier falsch!|Ồ, tôi đến nhầm chỗ rồi!
Kein Problem. Nehmen Sie die U-Bahn.|Không sao. Chị đi tàu điện ngầm nhé.
Welche Linie brauche ich?|Tôi cần đi tuyến nào?
Die U2 Richtung Pankow.|Tuyến U2 hướng Pankow.
"""),
        "A2": _turns("""
Kennen Sie sich in Berlin aus?|Anh có rành đường ở Berlin không?
Ja, ich wohne hier. Was suchen Sie?|Có, tôi sống ở đây. Chị đang tìm gì?
Mein Hotel. Ich habe mich verlaufen.|Khách sạn của tôi. Tôi bị lạc đường rồi.
Haben Sie die Adresse dabei?|Chị có mang theo địa chỉ không?
Ja, hier auf meinem Handy.|Có, đây ạ, trên điện thoại của tôi.
Ach, das ist gleich gegenüber!|À, khách sạn ở ngay đối diện kia!
"""),
        "B1": _turns("""
Bin ich hier richtig für den Berliner Hauptbahnhof?|Tôi đi hướng này đến ga trung tâm Berlin có đúng không?
Leider nicht, Sie fahren in die falsche Richtung.|Tiếc là không, chị đang đi sai hướng.
Ich glaube, ich habe den Bahnsteig verwechselt.|Tôi nghĩ mình đã nhầm sân ga.
Steigen Sie am besten gleich wieder aus.|Tốt nhất chị nên xuống ngay.
Muss ich dann ein neues Ticket kaufen?|Thế tôi có phải mua vé mới không?
Fragen Sie vorsichtshalber beim Fahrpersonal nach.|Để chắc chắn, chị hỏi nhân viên trên tàu nhé.
"""),
        "B2": _turns("""
Könnten Sie mir helfen, mich hier zu orientieren?|Anh có thể giúp tôi xác định phương hướng ở đây không?
Gern. Wo wollten Sie denn ursprünglich hin?|Sẵn lòng. Ban đầu chị định đi đâu vậy?
Zur Museumsinsel, aber mein Akku ist leer.|Đến Đảo Bảo tàng, nhưng điện thoại tôi hết pin rồi.
Wenn Sie möchten, begleite ich Sie ein Stück.|Nếu chị muốn, tôi sẽ đi cùng chị một đoạn.
Das wäre nett. Ist es noch weit?|Như vậy thì tốt quá. Còn xa không ạ?
Sobald wir die Spree erreichen, sehen Sie sie.|Khi tới sông Spree, chị sẽ nhìn thấy hòn đảo.
"""),
        "C1": _turns("""
Woran kann ich mich hier noch orientieren?|Ở đây tôi còn có thể dựa vào đâu để xác định phương hướng?
Der Berliner Fernsehturm bietet einen guten Anhaltspunkt.|Tháp truyền hình Berlin là một mốc định hướng tốt.
Ausgerechnet der ist wegen des Nebels kaum erkennbar.|Trớ trêu là chính tòa tháp ấy lại khó nhìn thấy vì sương mù.
Dann halten Sie sich am besten ans Spreeufer.|Vậy tốt nhất là chị cứ men theo bờ sông Spree.
Vorausgesetzt, ich finde überhaupt zum Fluss zurück.|Với điều kiện là tôi còn tìm được đường quay lại con sông.
Sehen Sie die Unterführung? Dahinter verläuft die Spree.|Chị thấy đường hầm kia chứ? Sông Spree chảy ngay phía sau đó.
"""),
    },
}
