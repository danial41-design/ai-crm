from pathlib import Path

from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
SOURCE = Path(r"C:\Users\aser\Downloads\IFlowCRM_Price_List 2.pdf")
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Price_List_updated.pdf"
WORK = ROOT / "tmp" / "pdfs"
SIGNATURE = WORK / "signature_and_seal.png"
FONT = Path(r"C:\Windows\Fonts\arial.ttf")
FONT_BOLD = Path(r"C:\Windows\Fonts\arialbd.ttf")

NAVY = HexColor("#101B35")
BLUE = HexColor("#2364E8")
MINT = HexColor("#19C37D")
PALE = HexColor("#EDF4FF")
LIGHT = HexColor("#F6F8FC")
TEXT = HexColor("#26324A")
MUTED = HexColor("#667793")
LINE = HexColor("#DCE5F3")


def crop_signature() -> None:
    """Keep the original signature and seal together, pixel-for-pixel."""
    rendered = WORK / "iflow_source_300-1.png"
    if not rendered.exists():
        raise FileNotFoundError(rendered)
    image = Image.open(rendered)
    # The original is a Letter page rendered at 300 dpi. This crop contains only
    # the original handwritten signature and the original circular seal.
    image.crop((1140, 1800, 2075, 2240)).save(SIGNATURE)


def text(c, x, y, value, size=10, color=TEXT, bold=False, align="left"):
    c.setFont("Arial-Bold" if bold else "Arial", size)
    c.setFillColor(color)
    if align == "right":
        c.drawRightString(x, y, value)
    elif align == "center":
        c.drawCentredString(x, y, value)
    else:
        c.drawString(x, y, value)


def wrap(c, value, max_width, size=10, bold=False):
    c.setFont("Arial-Bold" if bold else "Arial", size)
    words = value.split()
    lines, current = [], ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if c.stringWidth(candidate, "Arial-Bold" if bold else "Arial", size) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def paragraph(c, x, y, value, width, size=10, leading=14, color=TEXT, bold=False):
    for line in wrap(c, value, width, size, bold):
        text(c, x, y, line, size, color, bold)
        y -= leading
    return y


def rounded(c, x, y, w, h, fill, radius=12, stroke=None):
    c.setFillColor(fill)
    c.setStrokeColor(stroke or fill)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=bool(stroke))


def header(c, page, title, subtitle):
    w, h = A4
    c.setFillColor(NAVY)
    c.rect(0, h - 52, w, 52, fill=1, stroke=0)
    text(c, 44, h - 32, "IFlowCRM", 17, white, True)
    text(c, w - 44, h - 31, f"ПРАЙС-ЛИСТ  •  {page}/3", 9, HexColor("#CDD9F8"), True, "right")
    text(c, 44, h - 91, title, 23, NAVY, True)
    text(c, 44, h - 112, subtitle, 10, MUTED)
    c.setStrokeColor(LINE)
    c.line(44, h - 127, w - 44, h - 127)


def footer(c):
    w, _ = A4
    c.setStrokeColor(LINE)
    c.line(44, 39, w - 44, 39)
    text(c, 44, 23, "IFlowCRM  •  AI-автоматизация продаж и коммуникаций с клиентами", 8, MUTED)
    text(c, w - 44, 23, "+7 706 600 40 10", 8, MUTED, True, "right")


def bullet(c, x, y, value, width):
    c.setFillColor(MINT)
    c.circle(x + 4, y + 3, 3, fill=1, stroke=0)
    return paragraph(c, x + 16, y, value, width - 16, 9.4, 13, TEXT)


def feature_card(c, x, y, w, h, num, title, body):
    rounded(c, x, y - h, w, h, LIGHT, 12, LINE)
    rounded(c, x + 14, y - 35, 25, 25, BLUE, 8)
    text(c, x + 26.5, y - 28, str(num), 10, white, True, "center")
    text(c, x + 49, y - 26, title, 10.5, NAVY, True)
    paragraph(c, x + 16, y - 50, body, w - 32, 8.7, 11.6, TEXT)


def build():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pdfmetrics.registerFont(TTFont("Arial", str(FONT)))
    pdfmetrics.registerFont(TTFont("Arial-Bold", str(FONT_BOLD)))
    crop_signature()
    c = canvas.Canvas(str(OUT), pagesize=A4, pageCompression=1)
    w, h = A4

    # Page 1
    c.setFillColor(NAVY)
    c.rect(0, h - 235, w, 235, fill=1, stroke=0)
    text(c, 44, h - 61, "IFlowCRM", 25, white, True)
    text(c, 44, h - 91, "AI-автоматизация продаж и коммуникаций с клиентами", 13, HexColor("#D7E3FF"))
    text(c, w - 44, h - 61, "+7 706 600 40 10", 10, white, True, "right")
    text(c, w - 44, h - 78, "Мәңгілік Ел, 55/1", 9, HexColor("#D7E3FF"), False, "right")
    text(c, w - 44, h - 95, "danialamangeldi56@gmail.com", 9, HexColor("#D7E3FF"), False, "right")
    text(c, 44, h - 148, "ПРАЙС-ЛИСТ", 30, white, True)
    text(c, 44, h - 175, "CRM, которая помогает находить клиентов и вести диалог", 12, HexColor("#D7E3FF"))
    rounded(c, 44, h - 218, 254, 27, MINT, 13)
    text(c, 171, h - 208, "СПЕЦИАЛЬНЫЕ УСЛОВИЯ ДО 30.09.2026", 8.5, NAVY, True, "center")

    text(c, 44, h - 276, "Тестовый запуск на вашем бизнесе", 19, NAVY, True)
    paragraph(c, 44, h - 300, "Проверьте IFlowCRM на реальной клиентской базе: первые сообщения, ответы, повторные касания и движение лидов по воронке.", 500, 10.5, 15, TEXT)

    rounded(c, 44, h - 405, 507, 75, PALE, 16)
    text(c, 66, h - 360, "3 ДНЯ", 23, BLUE, True)
    text(c, 66, h - 379, "бесплатно", 11, NAVY, True)
    paragraph(c, 205, h - 354, "Полноценный тестовый запуск IFlowCRM. За 3 дня вы увидите, как система работает именно с вашим бизнесом.", 315, 10, 14, TEXT)

    text(c, 44, h - 447, "Стоимость подключения", 17, NAVY, True)
    cards = [("ПЕРВЫЕ 3 МЕСЯЦА", "9 990 ₸", "/ месяц"), ("С 4-ГО МЕСЯЦА", "15 990 ₸", "/ месяц")]
    for i, (label, price, suffix) in enumerate(cards):
        x = 44 + i * 260
        rounded(c, x, h - 585, 247, 112, white, 15, LINE)
        text(c, x + 20, h - 505, label, 9, MUTED, True)
        text(c, x + 20, h - 545, price, 24, BLUE if i == 0 else NAVY, True)
        text(c, x + 20, h - 565, suffix, 10, MUTED)
    text(c, 44, h - 612, "Условия действуют для новых подключений до 30 сентября 2026 года.", 9, MUTED)

    text(c, 44, h - 657, "Что получите за время теста", 15, NAVY, True)
    points = [
        "AI делает первое персонализированное касание.",
        "AI отвечает на сообщения и учитывает контекст переписки.",
        "Менеджер видит воронку, историю общения и клиентов, требующих внимания.",
    ]
    y = h - 682
    for item in points:
        y = bullet(c, 48, y, item, 490) - 7
    footer(c)
    c.showPage()

    # Page 2
    header(c, 2, "Что входит в IFlowCRM", "Инструменты для системной работы с клиентской базой")
    features = [
        (1, "AI первым пишет клиентам", "Система начинает общение с новыми клиентами без ручной отправки каждого первого сообщения."),
        (2, "Автоматические ответы", "AI отвечает на вопросы, продолжает диалог и передаёт клиента менеджеру, когда нужен человек."),
        (3, "Повторные касания", "Если клиент не ответил, CRM ставит следующее касание по заданному графику."),
        (4, "Движение по воронке", "Клиенты проходят этапы: новый, контакт установлен, интерес, прайс, тестовый заказ, клиент."),
        (5, "Карточка клиента", "Имя, компания, контакты, город, заметки, ответственный и вся история работы - в одной карточке."),
        (6, "Вся переписка в CRM", "Менеджер видит диалог в одном окне и не теряет контекст между мессенджерами."),
    ]
    y = h - 155
    for idx, feature in enumerate(features):
        col = idx % 2
        row = idx // 2
        x = 44 + col * 257
        feature_card(c, x, y - row * 167, 244, 145, *feature)
    rounded(c, 44, 91, 507, 54, PALE, 12)
    text(c, 62, 121, "В результате", 10, BLUE, True)
    text(c, 62, 103, "меньше ручной рутины, меньше потерянных клиентов и больше контроля над продажами.", 10, NAVY)
    footer(c)
    c.showPage()

    # Page 3
    header(c, 3, "Контроль, аналитика и настройка", "IFlowCRM адаптируется под процессы вашей компании")
    features = [
        (7, "AI помогает менеджеру", "Система показывает диалоги и клиентов, где требуется участие сотрудника."),
        (8, "Аналитика продаж", "Количество клиентов в работе, ответы, переходы по этапам, города и результаты касаний."),
        (9, "Kanban-воронка", "Карточки клиентов по этапам продаж дают понятную картину текущей работы."),
        (10, "Импорт клиентской базы", "Загрузите существующую базу и начинайте работу без ручного переноса каждого клиента."),
        (11, "Настройка AI под бизнес", "Добавьте услуги, цены, преимущества, правила общения, FAQ и сценарии продаж."),
        (12, "Работа с большой базой", "AI помогает одновременно работать с большим количеством клиентов и лидов."),
    ]
    y = h - 155
    for idx, feature in enumerate(features):
        col = idx % 2
        row = idx // 2
        x = 44 + col * 257
        feature_card(c, x, y - row * 137, 244, 118, *feature)

    c.setStrokeColor(LINE)
    c.line(44, 243, w - 44, 243)
    text(c, 44, 218, "Руководитель", 9.5, MUTED)
    text(c, 44, 197, "Амангелді Д.С.", 12, NAVY, True)
    text(c, 44, 176, "+7 706 600 40 10", 9.5, TEXT, True)
    text(c, 44, 160, "Мәңгілік Ел, 55/1", 9.5, TEXT)
    text(c, 44, 144, "danialamangeldi56@gmail.com", 9.5, TEXT)
    # The original seal and signature are embedded together without redraw or text editing.
    c.drawImage(str(SIGNATURE), 286, 126, width=214, height=101, preserveAspectRatio=True, mask="auto")
    footer(c)
    c.save()


if __name__ == "__main__":
    build()
