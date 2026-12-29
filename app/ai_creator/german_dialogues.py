"""Timed German role plays. Each row gives three equivalent registers and one subtitle.

Pairs 1–2 introduce the problem and pair 18 closes it. The intervening exchanges
form optional blocks of 2, 6 and 6 pairs, followed by a recap in pair 17.
A2 and B2 alternate whole exchanges from adjacent registers, so a question
and its answer stay at the same level and each role gets practice in both.
"""
from __future__ import annotations


def dialogue(topic: str, level: str, count: int) -> list[tuple[str, str]]:
    rows = SCRIPTS[topic].strip().splitlines()
    indices = [0, 1, 17] if count == 6 else [*range(count // 2 - 2), 16, 17]
    turns = []
    for pair in indices:
        register = {"A1": 0, "A2": pair % 2, "B1": 1, "B2": 1 + pair % 2, "C1": 2}[level]
        for line in rows[2 * pair:2 * pair + 2]:
            basic, intermediate, advanced, vi = line.split("|")
            turns.append(((basic, intermediate, advanced)[register], vi))
    return turns


SCRIPTS = {
    "cafe": """
Was möchten Sie trinken?|Was darf ich Ihnen zu trinken bringen?|Welches Getränk darf ich Ihnen anbieten?|Anh muốn uống gì ạ?
Einen Kaffee mit Milch, bitte.|Ich hätte gern einen Kaffee mit Milch.|Ich würde gern einen Kaffee mit Milch bestellen.|Cho tôi một cà phê sữa.
Wir haben keine Kuhmilch mehr.|Leider ist uns die Milch ausgegangen.|Leider ist unser Vorrat an Kuhmilch erschöpft.|Tiếc là quán hết sữa bò rồi.
Haben Sie Hafermilch?|Gibt es stattdessen Hafermilch?|Käme stattdessen Hafermilch infrage?|Có thể thay bằng sữa yến mạch không?
Ja, sie ist etwas süß.|Ja, sie schmeckt ein bisschen süß.|Durchaus, sie bringt eine leichte Süße mit.|Có ạ, loại này hơi ngọt.
Dann bitte ohne Zucker.|Dann brauche ich keinen zusätzlichen Zucker.|Dann verzichte ich auf zusätzlichen Zucker.|Vậy khỏi thêm đường nhé.
Möchten Sie eine große Tasse?|Darf es eine große Tasse sein?|Wäre Ihnen eine große Tasse recht?|Anh dùng tách lớn nhé?
Nein, eine kleine reicht.|Eine kleine Tasse reicht mir völlig.|Eine kleine Tasse genügt mir vollkommen.|Một tách nhỏ là đủ rồi.
Mögen Sie starken Kaffee?|Trinken Sie Ihren Kaffee gern kräftig?|Bevorzugen Sie einen Kaffee mit kräftigem Aroma?|Anh thích cà phê đậm không?
Nein, lieber mild.|Ich mag es lieber etwas milder.|Mir liegt eher eine milde Röstung.|Tôi thích loại dịu hơn.
Probieren Sie unsere neue Sorte.|Dann probieren Sie doch unsere neue Sorte.|Dann würde ich Ihnen unsere neue Sorte empfehlen.|Vậy anh thử loại mới của quán nhé.
Woher kommt dieser Kaffee?|Aus welchem Land kommt dieser Kaffee?|Aus welchem Anbaugebiet stammt dieser Kaffee?|Cà phê này đến từ vùng nào?
Die Bohnen kommen aus Peru.|Die Bohnen werden in Peru angebaut.|Die Bohnen stammen aus peruanischem Anbau.|Hạt cà phê được trồng ở Peru.
Riecht er nach Schokolade?|Riecht dieser Kaffee nach Schokolade?|Nehme ich da eine Schokoladennote wahr?|Có phải cà phê này thơm mùi sô cô la không?
Ja, riechen Sie mal!|Ja, riechen Sie mal an den Bohnen!|Ja, überzeugen Sie sich selbst vom Duft!|Đúng rồi, anh ngửi thử xem!
Das riecht sehr gut.|Der Duft gefällt mir wirklich gut.|Das Aroma spricht mich ausgesprochen an.|Tôi rất thích mùi thơm này.
Wir mahlen den Kaffee frisch.|Wir mahlen die Bohnen direkt vor dem Brühen.|Wir mahlen die Bohnen unmittelbar vor der Zubereitung.|Quán xay hạt ngay trước khi pha.
Das ist mir wichtig.|Darauf kommt es mir an.|Genau darauf lege ich großen Wert.|Điều đó rất quan trọng với tôi.
Möchten Sie viel Schaum?|Wie wäre es mit viel Milchschaum?|Wünschen Sie eine dicke Schicht Milchschaum?|Anh có thích nhiều bọt sữa không?
Nur ein bisschen, bitte.|Eine dünne Schicht reicht mir.|Eine hauchdünne Schicht wäre mir am liebsten.|Cho tôi một lớp mỏng thôi.
Trinken Sie den Kaffee hier?|Möchten Sie Ihren Kaffee hier trinken?|Darf ich Ihnen den Kaffee hier servieren?|Anh uống cà phê tại quán chứ?
Ja, ich habe Zeit.|Ja, heute habe ich genug Zeit.|Ja, heute bin ich zeitlich ungebunden.|Vâng, hôm nay tôi có thời gian.
Dort am Fenster ist Platz.|Am Fenster ist noch ein Tisch frei.|Der Tisch am Fenster wäre noch verfügbar.|Bàn bên cửa sổ còn trống.
Kann ich dort arbeiten?|Darf ich dort am Laptop arbeiten?|Wäre es in Ordnung, dort am Laptop zu arbeiten?|Tôi có thể làm việc ở đó không?
Ja, dort ist auch eine Steckdose.|Ja, dort gibt es sogar eine Steckdose.|Ja, eine Steckdose ist dort ebenfalls vorhanden.|Được ạ, ở đó còn có ổ điện nữa.
Und haben Sie WLAN?|Kann ich hier auch das WLAN benutzen?|Steht mir hier auch WLAN zur Verfügung?|Tôi dùng Wi-Fi ở đây được không?
Ja, das Passwort steht hier.|Das Passwort finden Sie hier auf der Karte.|Das Passwort können Sie dieser Karte entnehmen.|Mật khẩu ở trên thẻ này.
Danke, ich sehe es.|Vielen Dank, ich habe es gefunden.|Besten Dank, ich habe es entdeckt.|Cảm ơn, tôi thấy rồi.
Möchten Sie noch Wasser?|Darf ich Ihnen noch Wasser bringen?|Darf ich Ihnen dazu Wasser anbieten?|Anh có muốn dùng thêm nước không?
Ja, bitte ohne Gas.|Ja, ein stilles Wasser wäre schön.|Gern, vorzugsweise stilles Wasser.|Vâng, cho tôi nước không ga.
Das Wasser ist kostenlos.|Für das Wasser bezahlen Sie nichts.|Das Wasser geht aufs Haus.|Nước này quán mời anh.
Das ist sehr nett.|Das finde ich sehr nett von Ihnen.|Das weiß ich sehr zu schätzen.|Quán chu đáo quá, cảm ơn chị.
Also einen kleinen Kaffee mit Hafermilch?|Ein kleiner Kaffee mit Hafermilch, richtig?|Also ein kleiner Kaffee mit Hafermilch, wie besprochen?|Vậy một cà phê nhỏ với sữa yến mạch nhé?
Genau, danke schön.|Ja, genau so hätte ich ihn gern.|Genau so habe ich mir das vorgestellt.|Vâng, đúng ý tôi rồi.
Hier ist Ihr Kaffee mit Hafermilch.|Hier kommt Ihr Kaffee mit Hafermilch.|Ihr Kaffee mit Hafermilch, wie gewünscht.|Cà phê với sữa yến mạch của anh đây.
Danke, der schmeckt gut!|Danke, der schmeckt mir richtig gut!|Vielen Dank, der trifft genau meinen Geschmack!|Cảm ơn chị, cà phê rất hợp khẩu vị tôi!
""",
    "train": """
Ich möchte nach Berlin.|Ich möchte heute nach Berlin fahren.|Ich würde heute gern nach Berlin reisen.|Hôm nay tôi muốn đi Berlin.
Der direkte Zug ist voll.|Der Direktzug ist leider schon voll.|Der Direktzug ist leider bereits ausgebucht.|Tiếc là chuyến tàu thẳng đã hết chỗ.
Gibt es noch einen Zug?|Gibt es noch eine andere Verbindung?|Welche alternative Verbindung käme für mich infrage?|Còn chuyến nào khác cho tôi không?
Ja, Sie steigen in Hannover um.|Ja, wenn Sie in Hannover umsteigen.|Ja, mit einem Umstieg in Hannover wäre das möglich.|Có, nếu chị đổi tàu ở Hannover.
Wann fährt der erste Zug?|Wann fährt der erste Zug ab?|Wann ist die Abfahrt des ersten Zuges vorgesehen?|Chuyến tàu đầu khởi hành lúc nào?
Er fährt um zehn Uhr.|Der erste Zug fährt um zehn ab.|Die Abfahrt ist für zehn Uhr angesetzt.|Tàu khởi hành lúc mười giờ.
Wann bin ich in Berlin?|Wann komme ich in Berlin an?|Wann erreiche ich voraussichtlich Berlin?|Tôi sẽ đến Berlin lúc nào?
Um zwei Uhr nachmittags.|Sie kommen um vierzehn Uhr an.|Die Ankunft ist für vierzehn Uhr vorgesehen.|Chị sẽ đến nơi lúc hai giờ chiều.
Wie viel Zeit habe ich in Hannover?|Wie viel Zeit habe ich zum Umsteigen?|Wie viel Zeit bleibt mir für den Umstieg?|Tôi có bao nhiêu thời gian để đổi tàu?
Sie haben zwanzig Minuten.|Sie haben dafür zwanzig Minuten Zeit.|Dafür sind zwanzig Minuten eingeplant.|Chị có hai mươi phút.
Ist der Weg weit?|Muss ich zum anderen Gleis weit laufen?|Wie weit liegen die beiden Gleise auseinander?|Tôi phải đi xa để sang đường ray kia không?
Nein, der Zug steht gegenüber.|Nein, Ihr Zug steht gleich gegenüber.|Ihr Anschlusszug hält direkt gegenüber.|Không, tàu nối chuyến đỗ ngay đối diện.
Ich habe einen großen Koffer.|Ich habe einen großen Koffer dabei.|Ich reise mit einem ziemlich großen Koffer.|Tôi có mang theo một chiếc va li lớn.
Im Wagen ist Platz dafür.|Im Wagen ist genug Platz dafür.|Im Wagen ist ausreichend Stauraum dafür vorhanden.|Trên toa có đủ chỗ để va li.
Wo kann ich ihn abstellen?|Wo kann ich ihn genau abstellen?|Wo genau könnte ich den Koffer unterbringen?|Cụ thể tôi có thể để va li ở đâu?
Gleich neben der Tür.|Direkt neben der Tür steht ein Gepäckregal.|Unmittelbar neben der Tür befindet sich die Gepäckablage.|Có giá hành lý ngay cạnh cửa.
Kann ich einen Platz reservieren?|Kann ich auch einen Sitzplatz reservieren?|Ließe sich noch ein Sitzplatz reservieren?|Tôi có thể đặt chỗ ngồi không?
Ja, am Fenster oder am Gang?|Ja, lieber am Fenster oder am Gang?|Würden Sie einen Fenster- oder Gangplatz bevorzugen?|Chị muốn ngồi cạnh cửa sổ hay lối đi?
Am Gang, bitte.|Ich würde gern am Gang sitzen.|Ein Gangplatz wäre mir am liebsten.|Cho tôi chỗ cạnh lối đi.
Gut, ich reserviere den Platz.|Gut, ich reserviere Ihnen einen Gangplatz.|Dann merke ich Ihnen einen Gangplatz vor.|Được, tôi sẽ giữ cho chị một chỗ cạnh lối đi.
Was kostet alles zusammen?|Wie viel kostet die Fahrt mit Reservierung?|Wie hoch ist der Gesamtpreis einschließlich Reservierung?|Tổng cộng cả đặt chỗ là bao nhiêu?
Insgesamt vierzig Euro.|Das macht zusammen vierzig Euro.|Der Gesamtbetrag beläuft sich auf vierzig Euro.|Tổng cộng bốn mươi euro.
Kann ich mit Karte zahlen?|Kann ich den Betrag mit Karte bezahlen?|Wäre eine Zahlung per Karte möglich?|Tôi trả bằng thẻ được không?
Ja, hier am Gerät.|Ja, hier können Sie Ihre Karte benutzen.|Ja, das geht an diesem Kartenterminal.|Được, chị dùng máy quẹt thẻ này nhé.
Brauche ich zwei Fahrkarten?|Brauche ich für jeden Zug eine Fahrkarte?|Benötige ich für beide Züge getrennte Fahrkarten?|Tôi có cần hai vé riêng cho hai chuyến không?
Nein, eine Karte reicht.|Nein, die Fahrkarte gilt für beide Züge.|Nein, eine Fahrkarte deckt beide Teilstrecken ab.|Không, một vé dùng cho cả hai chặng.
Kann ich die Karte ausdrucken?|Können Sie mir die Fahrkarte ausdrucken?|Könnten Sie mir die Fahrkarte in Papierform ausstellen?|Anh có thể in vé cho tôi không?
Ja, das mache ich gerne.|Natürlich, ich drucke sie für Sie aus.|Selbstverständlich, ich veranlasse den Ausdruck für Sie.|Tất nhiên, tôi sẽ in cho chị.
Steht die Zeit auch darauf?|Steht die Abfahrtszeit auch auf der Fahrkarte?|Ist die Abfahrtszeit darauf ebenfalls vermerkt?|Trên vé cũng có giờ khởi hành chứ?
Ja, hier oben links.|Ja, die Uhrzeit steht oben links.|Ja, Sie finden die Angabe oben links.|Vâng, ở góc trên bên trái.
Von welchem Gleis fährt der Zug?|Von welchem Gleis geht es hier los?|An welchem Gleis fährt mein Zug ab?|Chuyến đầu đi từ đường ray nào?
Heute von Gleis fünf.|Heute fährt er von Gleis fünf.|Heute ist dafür Gleis fünf vorgesehen.|Hôm nay tàu đi từ đường ray số năm.
Also über Hannover nach Berlin?|Ich fahre also über Hannover nach Berlin?|Die Verbindung führt also über Hannover nach Berlin?|Vậy tôi đi qua Hannover để đến Berlin đúng không?
Genau, dort wechseln Sie den Zug.|Richtig, in Hannover steigen Sie um.|Genau, in Hannover erfolgt der Zugwechsel.|Đúng rồi, chị đổi tàu ở Hannover.
Gut, ich nehme diese Verbindung.|Dann nehme ich diese Verbindung, bitte.|Dann entscheide ich mich für diese Verbindung.|Vậy tôi chọn chuyến này.
Hier ist Ihre Fahrkarte. Gute Reise!|Hier ist Ihr Ticket. Gute Fahrt!|Hier Ihre Fahrkarte. Ich wünsche Ihnen eine angenehme Reise!|Vé của chị đây. Chúc chị đi đường vui vẻ!
""",
    "hotel": """
Guten Tag! Haben Sie ein Zimmer reserviert?|Willkommen! Haben Sie bei uns ein Zimmer gebucht?|Herzlich willkommen! Liegt uns bereits eine Reservierung vor?|Xin chào, anh đã đặt phòng chưa?
Ja, ein Zimmer für zwei Personen.|Ja, ich habe ein Doppelzimmer gebucht.|Ja, ich habe ein Doppelzimmer reserviert.|Rồi, tôi đã đặt một phòng đôi.
Ihr Zimmer ist leider noch nicht fertig.|Leider wird Ihr Zimmer gerade noch geputzt.|Leider ist Ihr Zimmer noch nicht bezugsfertig.|Tiếc là phòng của anh vẫn chưa sẵn sàng.
Gibt es ein anderes Zimmer?|Hätten Sie vielleicht ein anderes Zimmer frei?|Könnten Sie uns ein anderes Zimmer anbieten?|Chị còn phòng nào khác không?
Ja, ein Zimmer im dritten Stock.|Ja, im dritten Stock ist ein Zimmer frei.|Im dritten Stock stünde ein Zimmer zur Verfügung.|Vâng, còn một phòng trên tầng ba.
Ist es dort ruhig?|Ist es in diesem Zimmer ruhig?|Ist das Zimmer vor Straßenlärm geschützt?|Phòng đó có yên tĩnh không?
Ja, es liegt am Garten.|Ja, das Zimmer geht zum Garten hinaus.|Ja, das Zimmer ist zum Garten hin ausgerichtet.|Có, phòng nhìn ra vườn.
Das gefällt uns sehr.|Das würde uns gut gefallen.|Das käme uns sehr entgegen.|Chúng tôi rất thích như vậy.
Brauchen Sie zwei Betten?|Möchten Sie zwei getrennte Betten?|Wünschen Sie zwei getrennte Betten?|Anh muốn hai giường riêng à?
Nein, wir möchten ein großes Bett.|Wir hätten lieber ein großes Bett.|Wir würden ein großes Doppelbett bevorzugen.|Chúng tôi thích một giường đôi lớn.
Das ist kein Problem.|Das lässt sich problemlos machen.|Dem steht nichts im Wege.|Không vấn đề gì.
Hat das Zimmer einen Balkon?|Gehört zum Zimmer auch ein Balkon?|Verfügt das Zimmer auch über einen Balkon?|Phòng có ban công không?
Ja, mit Blick auf den Garten.|Ja, von dort sehen Sie den Garten.|Ja, der Balkon bietet einen Blick ins Grüne.|Có, từ đó anh nhìn ra vườn được.
Gibt es dort einen Aufzug?|Kommen wir mit dem Aufzug nach oben?|Ist die Etage mit dem Aufzug erreichbar?|Lên tầng đó bằng thang máy được không?
Ja, gleich neben der Treppe.|Ja, der Aufzug ist neben der Treppe.|Ja, der Aufzug befindet sich neben dem Treppenhaus.|Được, thang máy ngay cạnh cầu thang.
Ist das Frühstück im Preis drin?|Ist das Frühstück im Preis enthalten?|Ist das Frühstück im Zimmerpreis inbegriffen?|Giá phòng đã bao gồm bữa sáng chưa?
Ja, ab sieben Uhr.|Ja, Frühstück gibt es ab sieben Uhr.|Ja, ab sieben Uhr steht das Frühstück bereit.|Rồi, bữa sáng bắt đầu từ bảy giờ.
Und wo frühstücken wir?|Wo finden wir den Frühstücksraum?|Wo wird das Frühstück serviert?|Chúng tôi ăn sáng ở đâu?
Unten, gleich hinter der Bar.|Der Raum liegt unten hinter der Bar.|Der Frühstücksraum liegt im Erdgeschoss hinter der Bar.|Phòng ăn ở tầng trệt, sau quầy bar.
Wie lange gibt es Frühstück?|Bis wann können wir frühstücken?|Bis wann steht uns das Frühstück zur Verfügung?|Có thể ăn sáng đến mấy giờ?
Bis zehn Uhr.|Sie können bis zehn Uhr frühstücken.|Das Frühstücksbuffet schließt um zehn Uhr.|Đến mười giờ.
Kostet das neue Zimmer mehr?|Kostet das andere Zimmer etwas mehr?|Fällt für den Zimmerwechsel ein Aufpreis an?|Đổi phòng như vậy có mất thêm tiền không?
Nein, der Preis bleibt gleich.|Nein, für Sie bleibt der Preis gleich.|Nein, der vereinbarte Preis bleibt unverändert.|Không, giá vẫn giữ nguyên.
Gut, wir bleiben zwei Nächte.|Gut, wir bleiben wie geplant zwei Nächte.|Dann bleibt es bei den vereinbarten zwei Nächten.|Vậy chúng tôi vẫn ở hai đêm như đã định.
Darf ich Ihren Ausweis sehen?|Zeigen Sie mir bitte Ihren Ausweis.|Dürfte ich kurz Ihren Ausweis einsehen?|Cho tôi xem giấy tờ tùy thân của anh nhé.
Natürlich, hier ist er.|Natürlich, hier haben Sie meinen Ausweis.|Selbstverständlich, hier ist mein Ausweis.|Tất nhiên, giấy tờ của tôi đây.
Hier ist Ihr Ausweis zurück.|Danke, hier bekommen Sie Ihren Ausweis zurück.|Vielen Dank, hier erhalten Sie Ihren Ausweis zurück.|Cảm ơn anh, tôi gửi lại giấy tờ.
Wann müssen wir gehen?|Bis wann müssen wir am Abreisetag auschecken?|Bis wann müssen wir das Zimmer am Abreisetag räumen?|Hôm trả phòng, chúng tôi phải rời phòng trước mấy giờ?
Bitte bis elf Uhr.|Bitte checken Sie bis elf Uhr aus.|Wir bitten um die Zimmerfreigabe bis elf Uhr.|Mời anh trả phòng trước mười một giờ.
Können die Koffer dann hier bleiben?|Können wir danach die Koffer hier lassen?|Könnten Sie unser Gepäck anschließend aufbewahren?|Sau đó chúng tôi gửi hành lý ở đây được không?
Ja, gerne bis zum Abend.|Natürlich, wir bewahren sie bis abends auf.|Gern, wir verwahren Ihr Gepäck bis zum Abend.|Được, chúng tôi giữ giúp đến tối.
Sehr gut, vielen Dank.|Das hilft uns sehr, vielen Dank.|Damit helfen Sie uns sehr, besten Dank.|Thật tiện cho chúng tôi, cảm ơn chị.
Möchten Sie das Zimmer am Garten?|Soll ich das Gartenzimmer für Sie buchen?|Darf ich Sie auf das Gartenzimmer umbuchen?|Tôi chuyển anh sang phòng nhìn ra vườn nhé?
Ja, das nehmen wir.|Ja, wir nehmen das Zimmer gern.|Ja, das Zimmer sagt uns sehr zu.|Vâng, chúng tôi chọn phòng đó.
Hier ist die Karte für Ihr neues Zimmer.|Hier ist die Schlüsselkarte für Ihr anderes Zimmer.|Hier ist die Schlüsselkarte für Ihr neues Zimmer.|Thẻ khóa phòng mới của anh đây.
Danke, jetzt können wir uns ausruhen.|Vielen Dank, jetzt können wir uns endlich ausruhen.|Besten Dank, nun können wir uns endlich erholen.|Cảm ơn chị, giờ chúng tôi có thể nghỉ ngơi rồi.
""",
    "job": """
Warum möchten Sie hier arbeiten?|Warum möchten Sie in unserem Café arbeiten?|Was reizt Sie an der Stelle in unserem Café?|Vì sao anh muốn làm việc ở quán cà phê của chúng tôi?
Ich arbeite gern mit Menschen.|Ich habe gern Kontakt mit Gästen.|Ich schätze den direkten Kontakt zu den Gästen.|Tôi thích tiếp xúc trực tiếp với khách.
Können Sie am Samstag arbeiten?|Könnten Sie auch samstags bei uns arbeiten?|Wären Sie bereit, samstags eine Schicht zu übernehmen?|Anh có thể làm việc vào thứ Bảy không?
Ja, aber erst ab zwölf Uhr.|Ja, allerdings erst ab zwölf Uhr mittags.|Ja, allerdings stehe ich erst ab Mittag zur Verfügung.|Có, nhưng từ mười hai giờ trưa trở đi.
Was machen Sie am Vormittag?|Was machen Sie denn am Samstagvormittag?|Was nimmt Sie samstagvormittags in Anspruch?|Sáng thứ Bảy anh bận gì vậy?
Ich habe einen Deutschkurs.|Ich besuche vormittags einen Deutschkurs.|Ich nehme vormittags an einem Deutschkurs teil.|Tôi đi học tiếng Đức vào buổi sáng.
Wann ist der Kurs zu Ende?|Um wie viel Uhr endet der Kurs?|Wann ist der Unterricht jeweils zu Ende?|Khi nào lớp học kết thúc?
Er endet um elf Uhr.|Um elf Uhr ist der Unterricht vorbei.|Der Unterricht endet jeweils um elf Uhr.|Buổi học kết thúc lúc mười một giờ.
Ist die Schule weit weg?|Ist die Schule weit von hier entfernt?|Wie weit ist die Sprachschule von hier entfernt?|Trường có xa đây không?
Zu Fuß sind es zehn Minuten.|Von dort gehe ich zehn Minuten zu Fuß.|Zu Fuß brauche ich von dort lediglich zehn Minuten.|Từ đó tôi đi bộ mười phút.
Haben Sie schon in einem Café gearbeitet?|Haben Sie bereits Erfahrung in einem Café?|Haben Sie bereits Erfahrung im Cafébetrieb gesammelt?|Anh đã có kinh nghiệm làm ở quán cà phê chưa?
Ja, ich kenne die Arbeit.|Ja, ich kenne die Arbeit im Café.|Ja, die Abläufe im Café sind mir vertraut.|Có, tôi quen với công việc ở quán.
Wo haben Sie gearbeitet?|Wo haben Sie diese Erfahrung gesammelt?|In welchem Betrieb haben Sie diese Erfahrung gesammelt?|Trước đây anh làm ở đâu?
Im Café von meinem Onkel.|Ich habe im Café meines Onkels gearbeitet.|Ich war im Café meines Onkels tätig.|Tôi làm ở quán của chú tôi.
Was haben Sie dort gemacht?|Welche Aufgaben hatten Sie dort?|Was genau gehörte dort zu Ihren Aufgaben?|Anh phụ trách những việc gì ở đó?
Ich habe Gäste bedient.|Ich habe mich um die Gäste gekümmert.|Ich war für die Betreuung der Gäste zuständig.|Tôi phụ trách phục vụ khách.
Können Sie auch Kaffee machen?|Können Sie auch verschiedene Kaffees zubereiten?|Sind Sie mit der Kaffeezubereitung vertraut?|Anh cũng biết pha cà phê chứ?
Ja, besonders gern mache ich Cappuccino.|Ja, am liebsten mache ich Cappuccino.|Ja, besonders gern bereite ich Cappuccino zu.|Có, tôi thích pha cappuccino nhất.
Und können Sie kassieren?|Haben Sie auch an der Kasse gearbeitet?|Haben Sie auch Erfahrung im Umgang mit Kassensystemen?|Anh có kinh nghiệm thu ngân không?
Ja, jeden Abend.|Ja, ich habe jeden Abend kassiert.|Ja, ich war jeden Abend an der Kasse eingesetzt.|Có, tối nào tôi cũng làm ở quầy thu ngân.
Manchmal warten viele Gäste.|Manchmal müssen viele Gäste gleichzeitig warten.|Gelegentlich bilden sich bei uns längere Warteschlangen.|Đôi khi có rất nhiều khách đang chờ.
Dann bleibe ich ruhig.|Auch dann bleibe ich ruhig.|Auch unter Zeitdruck bewahre ich Ruhe.|Ngay cả lúc đó tôi vẫn giữ bình tĩnh.
Was machen Sie zuerst?|Was würden Sie als Erstes tun?|Welcher Schritt hätte für Sie Vorrang?|Anh sẽ làm gì trước tiên?
Ich sage allen Gästen guten Tag.|Ich würde zuerst alle Gäste begrüßen.|Zunächst würde ich die wartenden Gäste begrüßen.|Trước hết tôi sẽ chào các vị khách đang đợi.
Und wer kommt zuerst dran?|Wen würden Sie als Erstes bedienen?|Wem würden Sie zuerst die Bestellung abnehmen?|Rồi anh sẽ phục vụ ai trước?
Wer zuerst da ist.|Ich bediene die Gäste der Reihe nach.|Ich richte mich nach der Reihenfolge ihres Eintreffens.|Tôi phục vụ theo thứ tự khách đến.
Wann bitten Sie um Hilfe?|Wann würden Sie einen Kollegen um Hilfe bitten?|Wann würden Sie Unterstützung aus dem Team anfordern?|Khi nào anh sẽ nhờ đồng nghiệp hỗ trợ?
Wenn ich es allein nicht schaffe.|Wenn ich es allein nicht mehr schaffe.|Sobald ich allein nicht mehr nachkomme.|Khi tôi không còn xoay xở một mình được.
Das ist gut. Teamarbeit ist wichtig.|Das gefällt mir. Wir arbeiten als Team.|Das begrüße ich. Wir legen Wert auf Teamarbeit.|Tốt lắm, chúng tôi coi trọng tinh thần đồng đội.
Ich helfe auch gern den anderen.|Ich helfe meinen Kollegen ebenfalls gern.|Umgekehrt unterstütze ich meine Kollegen ebenso gern.|Tôi cũng sẵn lòng giúp các đồng nghiệp.
Wie lange können Sie samstags bleiben?|Bis wann könnten Sie samstags arbeiten?|Bis wann wären Sie samstags zeitlich verfügbar?|Thứ Bảy anh có thể làm đến mấy giờ?
Bis sechs Uhr abends.|Ich könnte bis achtzehn Uhr bleiben.|Bis achtzehn Uhr stehe ich zur Verfügung.|Tôi có thể làm đến sáu giờ tối.
Das passt gut für unser Café.|Das passt gut zu unserem Dienstplan.|Das lässt sich gut mit unserem Dienstplan vereinbaren.|Thời gian đó rất hợp với lịch làm của quán.
Wann kann ich anfangen?|Wann könnte ich bei Ihnen anfangen?|Wann käme ein Einstieg für mich infrage?|Tôi có thể bắt đầu khi nào?
Dann kommen Sie am Samstag um zwölf.|Dann fangen Sie am Samstag um zwölf an.|Ihre erste Schicht beginnt dann am Samstagmittag.|Vậy anh bắt đầu vào trưa thứ Bảy nhé.
Vielen Dank, ich freue mich!|Vielen Dank, ich freue mich auf Samstag!|Vielen Dank, ich freue mich auf den ersten Arbeitstag!|Cảm ơn chị, tôi rất mong đến ngày làm đầu tiên!
""",
    "market": """
Entschuldigung, was kosten diese Äpfel?|Entschuldigung, was kosten die Äpfel hier?|Entschuldigung, wie hoch ist der Kilopreis dieser Äpfel?|Xin lỗi, táo này giá bao nhiêu vậy anh?
Vier Euro das Kilo.|Ein Kilo kostet vier Euro.|Der Kilopreis liegt bei vier Euro.|Bốn euro một ký.
Das ist teuer. Haben Sie billigere Äpfel?|Das ist mir zu teuer. Gibt es günstigere?|Das übersteigt mein Budget. Gibt es günstigere Alternativen?|Giá này cao quá. Có táo nào rẻ hơn không?
Ja, die kleinen hier kosten zwei Euro.|Ja, diese kleinen kosten zwei Euro pro Kilo.|Ja, die kleineren kosten lediglich zwei Euro je Kilo.|Có, loại quả nhỏ này chỉ hai euro một ký.
Warum sind sie so billig?|Warum kosten sie so viel weniger?|Wie erklärt sich der erhebliche Preisunterschied?|Sao loại này rẻ hơn nhiều vậy?
Sie sind klein und nicht ganz rund.|Sie sind kleiner und nicht ganz rund.|Sie sind kleiner und etwas unregelmäßig geformt.|Quả nhỏ hơn và không tròn đều.
Schmecken sie auch gut?|Schmecken die kleinen denn genauso gut?|Halten die kleineren geschmacklich mit den großen mit?|Quả nhỏ có ngon bằng quả lớn không?
Ja, sie sind sehr süß.|Ja, sie schmecken sogar besonders süß.|Ja, sie zeichnen sich durch besondere Süße aus.|Có, loại này còn rất ngọt.
Woher kommen sie?|Wo werden diese Äpfel angebaut?|Aus welchem Anbaugebiet stammen diese Äpfel?|Táo này trồng ở đâu?
Von einem Hof hier im Dorf.|Sie kommen von einem Bauernhof im Dorf.|Sie stammen von einem örtlichen Obsthof.|Táo đến từ một trang trại ngay trong làng.
Sind sie frisch?|Sind die Äpfel noch ganz frisch?|Wie frisch ist diese Lieferung?|Lô táo này có tươi không?
Ja, seit heute Morgen sind sie hier.|Ja, wir haben sie heute Morgen bekommen.|Ja, sie wurden erst heute Morgen angeliefert.|Có, sáng nay chúng tôi vừa nhận được.
Kann ich einen Apfel probieren?|Darf ich einen davon probieren?|Dürfte ich einen davon kosten?|Tôi nếm thử một quả được không?
Natürlich, hier ist ein Stück.|Natürlich, nehmen Sie sich ein Stück.|Selbstverständlich, probieren Sie dieses Stück hier.|Tất nhiên, chị thử miếng này nhé.
Der ist schön süß!|Der ist wirklich angenehm süß!|Der hat eine ausgesprochen angenehme Süße!|Quả này ngọt dịu thật!
Wofür brauchen Sie die Äpfel?|Was möchten Sie aus den Äpfeln machen?|Wofür haben Sie die Äpfel vorgesehen?|Chị định dùng táo để làm gì?
Ich möchte einen Kuchen backen.|Ich möchte damit einen Apfelkuchen backen.|Ich habe vor, damit einen Apfelkuchen zu backen.|Tôi định dùng táo để nướng bánh.
Dafür sind sie sehr gut.|Dafür eignen sie sich sehr gut.|Zum Backen sind sie hervorragend geeignet.|Loại này rất hợp để nướng bánh.
Bleiben die Stücke im Kuchen fest?|Bleiben die Stücke beim Backen fest?|Behalten die Stücke beim Backen ihre Form?|Khi nướng, các miếng táo có giữ được hình không?
Ja, sie bleiben schön fest.|Ja, die Stücke fallen nicht auseinander.|Ja, sie zerfallen beim Backen kaum.|Có, miếng táo hầu như không bị nát.
Brauche ich viel Zucker?|Muss ich noch viel Zucker dazugeben?|Ist bei dieser Sorte viel zusätzlicher Zucker nötig?|Tôi có cần cho nhiều đường nữa không?
Nein, nur ein bisschen.|Nein, etwas Zucker reicht völlig.|Nein, eine geringe Menge reicht vollkommen aus.|Không, chỉ một chút là đủ.
Wo finde ich den Zucker?|Wo finde ich hier den Zucker?|Wo steht bei Ihnen der Zucker?|Đường ở đâu vậy anh?
Dort, neben dem Mehl.|Sie finden ihn dort neben dem Mehl.|Sie finden ihn gleich neben dem Mehl.|Ngay kia, bên cạnh bột mì.
Danke, ich sehe ihn schon.|Danke, jetzt sehe ich ihn.|Vielen Dank, jetzt habe ich ihn entdeckt.|Cảm ơn, giờ tôi thấy rồi.
Brauchen Sie auch eine Tüte?|Soll ich Ihnen eine Tüte geben?|Darf ich Ihnen noch eine Tüte anbieten?|Chị có cần túi không?
Nein, ich habe eine Tasche.|Nein danke, ich habe eine Tasche mitgebracht.|Nein danke, ich habe eine eigene Tasche dabei.|Không, cảm ơn anh, tôi mang túi theo rồi.
Dann nehmen wir Ihre Tasche.|Dann benutzen wir einfach Ihre Tasche.|Dann verwenden wir am besten Ihre mitgebrachte Tasche.|Vậy mình dùng túi của chị nhé.
Wo ist die Waage?|Wo kann ich die Äpfel wiegen?|Wo könnte ich die Äpfel abwiegen?|Tôi cân táo ở đâu?
Die Waage steht hier.|Hier vorne steht die Waage.|Die Waage befindet sich gleich hier vorne.|Cân ở ngay đây.
Muss ich das selbst machen?|Muss ich die Äpfel selbst wiegen?|Soll ich die Äpfel selbst abwiegen?|Tôi phải tự cân táo à?
Nein, das mache ich.|Nein, das mache ich gern für Sie.|Nein, das übernehme ich gern für Sie.|Không, để tôi cân giúp chị.
Kann ich mit Karte bezahlen?|Kann ich hier auch mit Karte zahlen?|Wäre bei Ihnen auch Kartenzahlung möglich?|Ở đây tôi trả bằng thẻ được không?
Ja, an jeder Kasse.|Ja, das geht an jeder Kasse.|Ja, Kartenzahlung ist an sämtlichen Kassen möglich.|Được, quầy thu ngân nào cũng nhận thẻ.
Dann ein Kilo von den kleinen Äpfeln, bitte.|Dann nehme ich ein Kilo von den kleinen.|Dann nehme ich ein Kilo von den kleineren Äpfeln.|Vậy tôi lấy một ký táo nhỏ.
Bitte schön, das macht zwei Euro.|Hier, ein Kilo für zwei Euro.|Hier ist Ihr Kilo Äpfel für zwei Euro.|Của chị đây, một ký táo giá hai euro.
""",
    "directions": """
Entschuldigung, wo ist die Bibliothek?|Entschuldigung, wie komme ich zur Stadtbibliothek?|Könnten Sie mir den Weg zur Stadtbibliothek erklären?|Xin lỗi, anh chỉ đường đến thư viện thành phố giúp tôi được không?
Gehen Sie über die Brücke.|Der kürzeste Weg führt über die Brücke.|Am schnellsten erreichen Sie sie über die Brücke.|Đi qua cầu là nhanh nhất.
Aber die Brücke ist heute zu.|Aber heute ist die Brücke doch gesperrt.|Die Brücke ist heute allerdings nicht passierbar.|Nhưng hôm nay cầu bị chặn rồi.
Dann gehen Sie durch den Park.|Dann nehmen Sie den Weg durch den Park.|Dann bietet sich der Weg durch den Park an.|Vậy chị hãy đi xuyên qua công viên.
Wo ist der Park?|Wo finde ich den Eingang zum Park?|Wo genau befindet sich der Parkeingang?|Lối vào công viên ở đâu?
Links neben der Schule.|Der Eingang liegt links neben der Schule.|Der Zugang liegt unmittelbar links neben der Schule.|Lối vào ở ngay bên trái trường học.
Ist das die gelbe Schule?|Meinen Sie die Schule mit der gelben Wand?|Sprechen Sie von der Schule mit der gelben Fassade?|Anh nói ngôi trường màu vàng phải không?
Ja, mit dem roten Dach.|Genau, die mit dem roten Dach.|Ganz recht, Sie erkennen sie am roten Dach.|Đúng rồi, ngôi trường mái đỏ đó.
Muss ich über die Straße gehen?|Muss ich dafür die Straße überqueren?|Muss ich dafür auf die andere Straßenseite wechseln?|Tôi có phải sang đường không?
Ja, an der Ampel.|Ja, gehen Sie an der Ampel hinüber.|Ja, überqueren Sie die Straße an der Ampel.|Có, chị sang đường ở chỗ đèn tín hiệu nhé.
Und dann immer geradeaus?|Gehe ich danach immer geradeaus?|Folge ich anschließend einfach dem geraden Weg?|Rồi tôi cứ đi thẳng phải không?
Ja, bis zum Brunnen.|Ja, bis Sie den Brunnen erreichen.|Genau, bis Sie am Brunnen ankommen.|Đúng rồi, đến chỗ đài phun nước.
Was kommt nach dem Brunnen?|Was kommt hinter dem Brunnen?|Was erwartet mich unmittelbar hinter dem Brunnen?|Phía sau đài phun nước có gì?
Dort sind zwei Wege.|Dort teilt sich der Weg.|Dort gabelt sich der Weg.|Đường ở đó chia làm hai nhánh.
Welchen Weg nehme ich?|Welchen Weg soll ich dort nehmen?|Welchen der beiden Wege würden Sie empfehlen?|Tôi đi theo nhánh nào?
Den Weg nach rechts.|Nehmen Sie den Weg nach rechts.|Halten Sie sich an der Gabelung rechts.|Chị rẽ phải ở chỗ đường chia nhánh.
Gehe ich am See vorbei?|Komme ich dabei am See vorbei?|Führt mich dieser Weg am See vorbei?|Đường này có đi ngang qua hồ không?
Ja, der See ist links.|Ja, der See liegt dann links von Ihnen.|Ja, der See bleibt zu Ihrer Linken.|Có, hồ ở phía bên trái chị.
Kann ich die Bibliothek dann sehen?|Kann ich die Bibliothek von dort sehen?|Ist die Bibliothek von dort aus schon zu sehen?|Từ đó tôi nhìn thấy thư viện chưa?
Noch nicht. Da sind viele Bäume.|Noch nicht, die Bäume stehen davor.|Noch nicht, die Bäume versperren die Sicht.|Chưa, hàng cây vẫn che khuất tầm nhìn.
Wo gehe ich aus dem Park?|Wo verlasse ich dann den Park?|Welchen Ausgang aus dem Park soll ich nehmen?|Tôi nên ra khỏi công viên bằng lối nào?
Am großen Tor.|Gehen Sie durch das große Tor.|Verlassen Sie den Park durch das große Tor.|Chị ra bằng cổng lớn nhé.
Ist das Tor offen?|Ist dieses Tor heute geöffnet?|Ist dieser Ausgang heute frei zugänglich?|Hôm nay cổng đó mở chứ?
Ja, bis sechs Uhr abends.|Ja, es bleibt bis achtzehn Uhr offen.|Ja, es wird erst um achtzehn Uhr geschlossen.|Có, đến sáu giờ tối mới đóng cổng.
Gibt es dort Treppen?|Gibt es auf diesem Weg Treppen?|Muss ich auf dieser Strecke Treppen überwinden?|Trên đường có cầu thang không?
Nein, der Weg ist flach.|Nein, der ganze Weg ist eben.|Nein, die gesamte Strecke verläuft ebenerdig.|Không, cả đường đều bằng phẳng.
Gut, ich habe einen Kinderwagen.|Das ist gut, ich habe einen Kinderwagen dabei.|Das kommt mir mit dem Kinderwagen sehr entgegen.|May quá, tôi đang đẩy xe nôi.
Der Weg ist auch breit.|Der Weg ist auch breit genug dafür.|Die Breite des Weges reicht dafür ebenfalls aus.|Đường cũng đủ rộng để đẩy xe.
Wie sieht die Bibliothek aus?|Woran erkenne ich die Bibliothek?|An welchem Merkmal erkenne ich die Bibliothek?|Tôi nhận ra thư viện bằng cách nào?
Sie hat große blaue Türen.|Sie erkennen sie an den großen blauen Türen.|Die großen blauen Türen sind kaum zu übersehen.|Có mấy cánh cửa lớn màu xanh lam rất dễ nhận ra.
Ist der Eingang vorne?|Liegt der Eingang an der Vorderseite?|Befindet sich der Eingang an der Vorderseite?|Lối vào ở mặt trước phải không?
Ja, direkt an der Straße.|Ja, er liegt direkt an der Straße.|Ja, der Eingang liegt unmittelbar an der Straße.|Đúng rồi, cửa vào sát ngay mặt đường.
Wie lange brauche ich zu Fuß?|Wie lange dauert der Weg zu Fuß?|Wie viel Zeit sollte ich zu Fuß einplanen?|Đi bộ mất bao lâu?
Etwa zehn Minuten.|Sie brauchen ungefähr zehn Minuten.|Rechnen Sie mit etwa zehn Minuten Fußweg.|Khoảng mười phút đi bộ.
Also durch den Park. Vielen Dank!|Dann gehe ich durch den Park. Vielen Dank!|Dann nehme ich den Weg durch den Park. Besten Dank!|Vậy tôi đi qua công viên. Cảm ơn anh!
Gerne! Die Bibliothek ist gleich dahinter.|Gern, hinter dem Park sehen Sie die Bibliothek.|Sehr gern. Gleich hinter dem Park liegt die Bibliothek.|Không có gì. Thư viện ở ngay sau công viên.
""",
    "lost": """
Entschuldigung, bin ich am Alexanderplatz?|Entschuldigung, ist das hier der Alexanderplatz?|Entschuldigen Sie, befinde ich mich hier am Alexanderplatz?|Xin lỗi, tôi đang ở quảng trường Alexanderplatz phải không?
Nein, das ist der Potsdamer Platz.|Nein, Sie sind hier am Potsdamer Platz.|Nein, Sie befinden sich gerade am Potsdamer Platz.|Không, đây là quảng trường Potsdamer Platz.
Oh, mein Handy geht nicht mehr.|Oh, der Akku von meinem Handy ist leer.|Ausgerechnet jetzt ist mein Handyakku leer.|Ôi, điện thoại của tôi lại hết pin rồi.
Ich zeige Ihnen den Weg auf der Karte.|Ich zeige Ihnen die Strecke auf dem Stadtplan.|Ich zeichne Ihnen die Strecke auf dem Stadtplan ein.|Để tôi chỉ đường trên bản đồ cho chị.
Wo sind wir genau?|Wo genau sind wir auf dem Plan?|Wo genau liegt unser jetziger Standort?|Trên bản đồ, chúng ta đang ở đâu?
Hier, bei dem roten Punkt.|Hier, direkt an dem roten Punkt.|Der rote Punkt markiert unseren Standort.|Ngay chỗ chấm đỏ này.
Wie komme ich zum Alexanderplatz?|Wie komme ich von hier zum Alexanderplatz?|Wie gelange ich von hier zum Alexanderplatz?|Từ đây tôi đến Alexanderplatz bằng cách nào?
Am besten mit der U-Bahn.|Nehmen Sie am besten die U-Bahn.|Die U-Bahn wäre die einfachste Lösung.|Đi tàu điện ngầm là tiện nhất.
Wo ist die U-Bahn?|Wo ist der nächste Eingang zur U-Bahn?|Wo finde ich den nächstgelegenen U-Bahn-Eingang?|Lối xuống tàu điện ngầm gần nhất ở đâu?
Dort unter dem blauen Schild.|Dort drüben unter dem blauen Schild.|Gleich dort drüben unter dem blauen Hinweisschild.|Ngay đằng kia, dưới biển màu xanh lam.
Welche Linie nehme ich?|Welche Linie muss ich nehmen?|Welche Linie kommt dafür infrage?|Tôi đi tuyến nào?
Nehmen Sie die U2.|Fahren Sie mit der Linie U2.|Mit der U2 kommen Sie dorthin.|Chị đi tuyến U2 nhé.
In welche Richtung?|In welche Richtung muss ich fahren?|In welcher Fahrtrichtung muss ich einsteigen?|Tôi đi theo hướng nào?
In Richtung Pankow.|Nehmen Sie den Zug Richtung Pankow.|Achten Sie auf die Fahrtrichtung Pankow.|Chị đi hướng Pankow.
Muss ich umsteigen?|Muss ich unterwegs noch umsteigen?|Ist unterwegs ein Umstieg erforderlich?|Tôi có phải đổi tàu dọc đường không?
Nein, bleiben Sie im Zug.|Nein, Sie können einfach sitzen bleiben.|Nein, Sie können ohne Umstieg durchfahren.|Không, chị cứ ngồi trên tàu đến nơi.
Gut, ich habe schon eine Fahrkarte.|Gut, eine Fahrkarte habe ich schon gekauft.|Gut, eine Fahrkarte habe ich bereits besorgt.|Tốt quá, tôi đã mua vé rồi.
Wen treffen Sie dort?|Mit wem sind Sie dort verabredet?|Mit wem haben Sie sich dort verabredet?|Chị hẹn gặp ai ở đó?
Ich treffe meine Schwester.|Ich treffe mich dort mit meiner Schwester.|Ich bin dort mit meiner Schwester verabredet.|Tôi hẹn gặp chị gái ở đó.
Wo genau wartet sie?|Wo genau wartet Ihre Schwester auf Sie?|Wo genau erwartet Sie Ihre Schwester?|Chị gái chị đợi ở chỗ nào?
An der großen Uhr.|An der großen Uhr auf dem Platz.|An der großen Uhr mitten auf dem Platz.|Bên chiếc đồng hồ lớn giữa quảng trường.
Das ist die Weltzeituhr.|Sie meinen bestimmt die Weltzeituhr.|Damit ist vermutlich die Weltzeituhr gemeint.|Chắc chị nói đến đồng hồ thế giới.
Ist das die mit den Städten?|Ist das die Uhr mit den vielen Städten?|Ist das die Uhr mit den zahlreichen Städtenamen?|Có phải chiếc đồng hồ ghi tên nhiều thành phố không?
Ja, genau diese Uhr.|Ja, genau die meine ich.|Ganz richtig, von der spreche ich.|Đúng rồi, chính là chiếc đó.
Und wo gehe ich raus?|Welchen Ausgang nehme ich am Bahnhof?|Welchen Ausgang sollte ich am Bahnhof wählen?|Đến ga tôi nên ra lối nào?
Gehen Sie zum Platz.|Folgen Sie den Schildern zum Platz.|Folgen Sie der Beschilderung zum Platz.|Chị theo biển chỉ ra quảng trường nhé.
Kann ich die Uhr dort sehen?|Kann ich die Uhr von dort erkennen?|Ist die Uhr von dort aus gut sichtbar?|Từ đó tôi nhìn thấy đồng hồ không?
Ja, sie ist sehr groß.|Ja, sie ist kaum zu übersehen.|Ja, dank ihrer Größe fällt sie sofort auf.|Có, đồng hồ rất lớn nên dễ nhận ra.
Wie spät ist es jetzt?|Können Sie mir noch die Uhrzeit sagen?|Dürfte ich Sie noch nach der Uhrzeit fragen?|Anh cho tôi hỏi bây giờ là mấy giờ?
Es ist halb drei.|Es ist jetzt halb drei.|Es ist gerade halb drei geworden.|Bây giờ là hai giờ rưỡi.
Wir treffen uns um drei.|Wir sind um drei Uhr verabredet.|Unser Treffen ist für drei Uhr angesetzt.|Chúng tôi hẹn nhau lúc ba giờ.
Dann haben Sie noch Zeit.|Dann bleibt Ihnen noch etwas Zeit.|Dann haben Sie noch etwas zeitlichen Spielraum.|Vậy chị vẫn còn thời gian.
Darf ich die Karte mitnehmen?|Darf ich den Stadtplan behalten?|Dürfte ich den Stadtplan mitnehmen?|Tôi mang theo bản đồ này được không?
Ja, ich habe noch eine Karte.|Ja, ich habe noch einen zweiten Plan.|Gern, ich habe noch ein weiteres Exemplar.|Được chứ, tôi còn một bản nữa.
Danke, jetzt finde ich den Weg!|Danke, jetzt weiß ich wieder, wohin ich muss!|Vielen Dank, jetzt kann ich mich wieder orientieren!|Cảm ơn, giờ tôi biết đường đi rồi!
Gerne, viel Spaß am Alexanderplatz!|Gern geschehen! Viel Spaß am Alexanderplatz!|Sehr gern. Ich wünsche Ihnen viel Vergnügen am Alexanderplatz!|Không có gì, chúc chị vui ở Alexanderplatz!
""",
    "rent": """
Ist die Wohnung noch frei?|Ist diese Wohnung noch zu haben?|Steht diese Wohnung noch zur Vermietung?|Căn hộ này còn cho thuê không?
Ja, ab Mai.|Ja, ab Mai ist sie frei.|Ja, sie wäre ab Mai verfügbar.|Có, từ tháng Năm căn hộ sẽ trống.
Ich kann erst im Juni einziehen.|Ich könnte aber erst im Juni einziehen.|Für mich käme ein Einzug erst im Juni infrage.|Nhưng đến tháng Sáu tôi mới chuyển vào được.
Im Juni geht es auch.|Ein Einzug im Juni wäre auch möglich.|Ein Mietbeginn im Juni ließe sich ebenfalls einrichten.|Tháng Sáu bắt đầu thuê cũng được.
Was kostet die Wohnung im Monat?|Wie hoch ist die monatliche Miete?|Wie hoch fällt die monatliche Miete aus?|Tiền thuê mỗi tháng là bao nhiêu?
Achthundert Euro mit Heizung.|Mit Heizung bezahlen Sie achthundert Euro.|Einschließlich der Heizkosten sind es achthundert Euro.|Tám trăm euro, đã gồm tiền sưởi.
Ist der Strom auch dabei?|Sind die Stromkosten auch schon enthalten?|Sind die Stromkosten in diesem Betrag ebenfalls enthalten?|Số tiền đó có bao gồm cả tiền điện không?
Nein, den Strom zahlen Sie extra.|Nein, den Strom müssen Sie extra bezahlen.|Nein, der Strom wird gesondert abgerechnet.|Không, tiền điện tính riêng.
Wie viele Zimmer gibt es?|Wie viele Zimmer hat die Wohnung?|Über wie viele Zimmer verfügt die Wohnung?|Căn hộ có mấy phòng?
Zwei Zimmer, eine Küche und ein Bad.|Es gibt zwei Zimmer, Küche und Bad.|Neben Küche und Bad stehen zwei Zimmer zur Verfügung.|Có hai phòng, một bếp và một phòng tắm.
Ist die Küche schon fertig?|Ist die Küche schon eingerichtet?|Ist bereits eine Einbauküche vorhanden?|Bếp đã được lắp sẵn chưa?
Ja, mit Herd und Kühlschrank.|Ja, Herd und Kühlschrank sind schon da.|Ja, Herd und Kühlschrank gehören zur Ausstattung.|Rồi, có cả bếp nấu và tủ lạnh.
Kann ich den Tisch hier haben?|Kann der Tisch hier stehen bleiben?|Könnte ich den vorhandenen Tisch übernehmen?|Tôi giữ lại chiếc bàn ở đây được không?
Ja, der Tisch kann hier bleiben.|Ja, den Tisch können Sie behalten.|Ja, der Tisch kann in der Wohnung verbleiben.|Được, chị có thể giữ lại chiếc bàn.
Passt mein Sofa hier rein?|Ob mein Sofa hier wohl Platz hat?|Würde mein Sofa hier wohl hineinpassen?|Không biết ghế sofa của tôi có vừa chỗ này không?
Wie lang ist Ihr Sofa?|Wie lang ist das Sofa denn?|Welche Länge hat Ihr Sofa genau?|Ghế sofa của chị dài bao nhiêu?
Es ist zwei Meter lang.|Es ist genau zwei Meter lang.|Es misst genau zwei Meter.|Dài đúng hai mét.
Dann passt es ans Fenster.|Dann passt es gut neben das Fenster.|Dann dürfte es neben dem Fenster Platz finden.|Vậy ghế sẽ vừa chỗ cạnh cửa sổ.
Ist es hier abends ruhig?|Ist es hier am Abend ruhig?|Ist es in der Wohnung abends ruhig?|Buổi tối ở đây có yên tĩnh không?
Ja, die Straße ist ruhig.|Ja, abends ist hier kaum Verkehr.|Ja, abends herrscht hier kaum Straßenverkehr.|Có, buổi tối rất ít xe cộ.
Gibt es einen Keller?|Gehört zur Wohnung auch ein Kellerraum?|Gehört zur Wohnung auch ein eigener Kellerraum?|Căn hộ có kho riêng dưới tầng hầm không?
Ja, gleich unter der Küche.|Ja, direkt unter der Küche ist einer.|Ja, er befindet sich unmittelbar unter der Küche.|Có, ngay bên dưới bếp.
Wo kann mein Fahrrad stehen?|Wo kann ich mein Fahrrad abstellen?|Wo könnte ich mein Fahrrad unterstellen?|Tôi có thể để xe đạp ở đâu?
Im Hof ist Platz.|Im Hof gibt es Platz dafür.|Dafür stehen im Hof Stellplätze zur Verfügung.|Trong sân có chỗ để xe.
Darf ich die Wände streichen?|Darf ich die Wände selbst streichen?|Dürfte ich die Wände nach eigenen Vorstellungen streichen?|Tôi được tự sơn tường theo ý mình không?
Ja, welche Farbe möchten Sie?|Ja, an welche Farbe haben Sie gedacht?|Ja, welchen Farbton haben Sie im Sinn?|Được, chị định chọn màu nào?
Ich möchte ein helles Blau.|Ich hätte gern ein helles Blau.|Mir schwebt ein heller Blauton vor.|Tôi thích màu xanh lam nhạt.
Das passt gut zum Boden.|Das würde gut zum Boden passen.|Das dürfte gut mit dem Boden harmonieren.|Màu đó hợp với sàn nhà đấy.
Welche Papiere brauchen Sie?|Welche Unterlagen soll ich Ihnen geben?|Welche Unterlagen benötigen Sie von mir?|Anh cần tôi nộp giấy tờ gì?
Zuerst einen Nachweis über Ihr Einkommen.|Zunächst brauche ich einen Nachweis über Ihr Einkommen.|Zunächst bräuchte ich einen aktuellen Einkommensnachweis.|Trước hết tôi cần giấy chứng minh thu nhập của chị.
Kann ich ihn per E-Mail schicken?|Kann ich Ihnen den Nachweis per E-Mail schicken?|Könnte ich Ihnen den Nachweis per E-Mail zukommen lassen?|Tôi gửi giấy đó qua email được không?
Ja, gerne noch heute.|Ja, am besten schicken Sie ihn heute.|Gern, nach Möglichkeit noch im Laufe des Tages.|Được, nếu tiện thì gửi trong hôm nay nhé.
Wann bekomme ich eine Antwort?|Wann kann ich mit einer Antwort rechnen?|Bis wann kann ich mit Ihrer Rückmeldung rechnen?|Khi nào tôi có thể nhận được hồi âm?
Morgen Nachmittag.|Ich melde mich morgen Nachmittag bei Ihnen.|Sie erhalten morgen Nachmittag eine Rückmeldung von mir.|Chiều mai tôi sẽ báo cho chị.
Dann möchte ich die Wohnung ab Juni.|Dann bewerbe ich mich für die Wohnung ab Juni.|Dann würde ich mich für einen Mietbeginn im Juni bewerben.|Vậy tôi muốn đăng ký thuê căn hộ từ tháng Sáu.
Gut, ich notiere mir den Juni.|Gut, ich notiere Ihren Wunsch für Juni.|Gern, ich halte Juni als gewünschten Mietbeginn fest.|Được, tôi sẽ ghi nhận nguyện vọng bắt đầu thuê từ tháng Sáu.
""",
    "meet": """
Hallo, ist der Platz hier frei?|Hi, darf ich mich hierhin setzen?|Hallo, wäre der Platz neben dir noch frei?|Chào bạn, mình ngồi cạnh bạn được không?
Klar, ich bin Paul.|Klar, setz dich. Ich heiße Paul.|Sehr gern, ich bin übrigens Paul.|Được chứ, mình là Paul.
Ich bin Mia. Ich kenne hier niemanden.|Ich heiße Mia und kenne hier noch niemanden.|Ich bin Mia und kenne hier noch keine Menschenseele.|Mình là Mia. Mình chưa quen ai ở đây cả.
Ich bin auch neu. Gehen wir zusammen spazieren?|Ich bin auch neu. Wollen wir zusammen spazieren gehen?|Ich bin ebenfalls neu. Wie wäre es mit einem Spaziergang?|Mình cũng mới đến. Chúng mình đi dạo cùng nhau nhé?
Gerne! Woher kommst du?|Klingt gut! Woher kommst du eigentlich?|Sehr gern! Woher kommst du ursprünglich?|Mình thích đấy! Bạn đến từ đâu?
Aus Hamburg. Und du?|Ich komme aus Hamburg. Und du?|Ursprünglich aus Hamburg. Und woher kommst du?|Mình đến từ Hamburg. Còn bạn?
Aus Köln. Ich wohne jetzt hier.|Aus Köln. Jetzt wohne ich hier im Viertel.|Aus Köln. Inzwischen wohne ich hier im Viertel.|Mình từ Köln đến. Giờ mình sống ở khu này.
Ich wohne auch hier.|Ich wohne auch in diesem Viertel.|Dann wohnen wir ja im selben Viertel.|Vậy là chúng mình ở cùng khu rồi.
Wo wohnst du genau?|Wo genau wohnst du denn?|In welcher Ecke des Viertels wohnst du genau?|Cụ thể thì bạn sống ở đâu?
Gleich neben dem Kino.|Ich wohne gleich neben dem Kino.|Meine Wohnung liegt unmittelbar neben dem Kino.|Mình ở ngay cạnh rạp chiếu phim.
Das Kino kenne ich!|Ach, das Kino kenne ich schon!|Ach, das Kino kenne ich tatsächlich schon!|À, rạp đó thì mình biết rồi!
Gehst du gern ins Kino?|Gehst du eigentlich gern ins Kino?|Gehst du in deiner Freizeit gern ins Kino?|Bạn có thích đi xem phim không?
Ja, ich liebe lustige Filme.|Ja, am liebsten sehe ich Komödien.|Ja, ich habe eine Schwäche für Komödien.|Có, mình đặc biệt thích phim hài.
Ich auch. Ich lache gern.|Ich auch, ich lache einfach gern.|Geht mir genauso. Ich lache für mein Leben gern.|Mình cũng thế, mình thích cười lắm.
Was machst du noch gern?|Was machst du sonst in deiner Freizeit?|Womit verbringst du sonst deine freie Zeit?|Lúc rảnh bạn còn thích làm gì?
Ich mache gern Fotos.|In meiner Freizeit fotografiere ich gern.|In meiner Freizeit widme ich mich gern der Fotografie.|Lúc rảnh mình thích chụp ảnh.
Was fotografierst du?|Was fotografierst du am liebsten?|Welche Motive faszinieren dich besonders?|Bạn thích chụp gì nhất?
Vögel hier im Park.|Am liebsten fotografiere ich Vögel im Park.|Vor allem die Vögel hier im Park.|Nhất là những chú chim trong công viên này.
Zeigst du mir ein Foto?|Kannst du mir ein Foto zeigen?|Würdest du mir eine deiner Aufnahmen zeigen?|Cho mình xem một tấm ảnh được không?
Ja, hier ist eine Ente.|Klar, hier siehst du eine Ente.|Gern, hier siehst du die Aufnahme einer Ente.|Được chứ, đây là ảnh một chú vịt.
Die Ente hat blaue Federn!|Die Ente hat ja blaue Federn!|Die blauen Federn der Ente fallen sofort auf!|Những chiếc lông xanh lam của chú vịt nổi bật quá!
Ja, sie glänzen in der Sonne.|Ja, die leuchten in der Sonne.|Ja, im Sonnenlicht kommen sie besonders zur Geltung.|Ừ, dưới nắng trông chúng rất nổi bật.
Wo ist der See?|Wo liegt der See auf dem Foto?|Wo liegt der See, den man hier sieht?|Hồ nước trong ảnh nằm ở đâu?
Hinter den Bäumen dort.|Der See liegt gleich hinter diesen Bäumen.|Gleich hinter diesen Bäumen liegt der See.|Ngay sau những hàng cây kia.
Ist es weit bis zum See?|Ist es von hier weit bis zum See?|Ist der See von hier aus weit entfernt?|Từ đây đến hồ có xa không?
Nein, nur fünf Minuten.|Nein, zu Fuß sind es fünf Minuten.|Nein, zu Fuß sind es lediglich fünf Minuten.|Không, đi bộ chỉ năm phút thôi.
Nimmst du deine Kamera mit?|Nimmst du die Kamera zum Spaziergang mit?|Hast du vor, die Kamera mitzunehmen?|Bạn định mang theo máy ảnh chứ?
Ja, sie ist in der Tasche.|Ja, ich habe sie in meiner Tasche.|Ja, ich habe sie bereits in der Tasche verstaut.|Có, mình để máy trong túi rồi.
Kann ich auch ein Foto machen?|Darf ich damit auch ein Foto machen?|Dürfte ich mich auch an einer Aufnahme versuchen?|Mình cũng thử chụp một tấm được không?
Klar, ich zeige dir das.|Natürlich, ich zeige dir, wie es geht.|Sehr gern, ich erkläre dir die Bedienung.|Được chứ, mình sẽ chỉ bạn cách dùng.
Danke, das ist nett!|Das ist wirklich nett von dir, danke!|Vielen Dank, das weiß ich sehr zu schätzen!|Cảm ơn nhé, bạn tốt quá!
Das mache ich gern.|Das mache ich doch gern.|Es macht mir Freude, das weiterzugeben.|Mình rất vui được chia sẻ mà.
Hast du jetzt Zeit?|Hast du jetzt Zeit für den Spaziergang?|Hättest du gerade Zeit für unseren Spaziergang?|Bây giờ bạn có thời gian đi dạo không?
Ja, ich habe eine Stunde Zeit.|Ja, ich habe noch eine Stunde Zeit.|Ja, mir bleibt noch eine ganze Stunde.|Có, mình còn hẳn một tiếng.
Dann gehen wir zusammen, Paul!|Dann lass uns zusammen losgehen, Paul!|Dann machen wir uns gemeinsam auf den Weg, Paul!|Vậy chúng mình cùng đi nhé, Paul!
Gern, Mia. Schön, dich kennenzulernen!|Gern, Mia. Schön, dass wir uns getroffen haben!|Gern, Mia. Schön, dass wir uns begegnet sind!|Đi thôi, Mia. Rất vui được làm quen với bạn!
""",
}
