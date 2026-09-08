from pathlib import Path

from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Price_List_updated.pdf"
WORK = ROOT / "tmp" / "pdfs"
SOURCE_SIGN = WORK / "iflow_source_300-1.png"
SIGNATURE = WORK / "signature_and_seal.png"
FONT = Path(r"C:\Windows\Fonts\arial.ttf")
FONT_BOLD = Path(r"C:\Windows\Fonts\arialbd.ttf")

NAVY = HexColor("#101B35")
BLUE = HexColor("#2364E8")
MINT = HexColor("#19C37D")
PALE = HexColor("#EDF4FF")
TEXT = HexColor("#26324A")
MUTED = HexColor("#667793")
LINE = HexColor("#DCE5F3")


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
    face = "Arial-Bold" if bold else "Arial"
    c.setFont(face, size)
    words, lines, current = value.split(), [], ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if c.stringWidth(candidate, face, size) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def paragraph(c, x, y, value, width, size=10, leading=14, color=TEXT):
    for line in wrap(c, value, width, size):
        text(c, x, y, line, size, color)
        y -= leading
    return y


def rounded(c, x, y, w, h, fill, radius=12, stroke=None):
    c.setFillColor(fill)
    c.setStrokeColor(stroke or fill)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=bool(stroke))


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pdfmetrics.registerFont(TTFont("Arial", str(FONT)))
    pdfmetrics.registerFont(TTFont("Arial-Bold", str(FONT_BOLD)))
    # Preserve the original handwritten signature and original circular seal as one crop.
    Image.open(SOURCE_SIGN).crop((1140, 1800, 2075, 2240)).save(SIGNATURE)

    c = canvas.Canvas(str(OUT), pagesize=A4, pageCompression=1)
    w, h = A4
    c.setFillColor(NAVY)
    c.rect(0, h - 173, w, 173, fill=1, stroke=0)
    text(c, 44, h - 49, "IFlowCRM", 23, white, True)
    text(c, 44, h - 74, "AI-автоматизация продаж и коммуникаций с клиентами", 11, HexColor("#D7E3FF"))
    text(c, w - 44, h - 48, "+7 706 600 40 10", 9.5, white, True, "right")
    text(c, w - 44, h - 65, "Мәңгілік Ел, 55/1", 8.5, HexColor("#D7E3FF"), False, "right")
    text(c, w - 44, h - 82, "danialamangeldi56@gmail.com", 8.5, HexColor("#D7E3FF"), False, "right")
    text(c, 44, h - 123, "ПРАЙС-ЛИСТ", 27, white, True)
    rounded(c, 44, h - 158, 244, 24, MINT, 12)
    text(c, 166, h - 150, "СПЕЦИАЛЬНЫЕ УСЛОВИЯ ДО 30.09.2026", 7.8, NAVY, True, "center")

    text(c, 44, h - 216, "Тестовый запуск на вашем бизнесе", 19, NAVY, True)
    paragraph(
        c,
        44,
        h - 241,
        "Проверьте IFlowCRM на реальной клиентской базе: первые сообщения, ответы, повторные касания и движение лидов по воронке.",
        500,
        10.2,
        14.5,
    )

    rounded(c, 44, h - 353, 507, 72, PALE, 15)
    text(c, 65, h - 311, "3 ДНЯ", 22, BLUE, True)
    text(c, 65, h - 329, "бесплатно", 10.5, NAVY, True)
    paragraph(
        c,
        205,
        h - 306,
        "Полноценный тестовый запуск IFlowCRM. За 3 дня вы увидите, как система работает именно с вашим бизнесом.",
        300,
        9.7,
        13.4,
    )

    text(c, 44, h - 394, "Стоимость подключения", 17, NAVY, True)
    cards = [("ПЕРВЫЕ 3 МЕСЯЦА", "9 990 ₸"), ("С 4-ГО МЕСЯЦА", "15 990 ₸")]
    for index, (label, price) in enumerate(cards):
        x = 44 + index * 260
        rounded(c, x, h - 526, 247, 107, white, 14, LINE)
        text(c, x + 20, h - 450, label, 8.8, MUTED, True)
        text(c, x + 20, h - 488, price, 22, BLUE if index == 0 else NAVY, True)
        text(c, x + 20, h - 508, "/ месяц", 9.5, MUTED)
    text(c, 44, h - 550, "Условия действуют для новых подключений до 30 сентября 2026 года.", 8.8, MUTED)

    text(c, 44, h - 591, "Что получите за время теста", 15, NAVY, True)
    bullets = [
        "AI делает первое персонализированное касание.",
        "AI отвечает на сообщения и учитывает контекст переписки.",
        "Менеджер видит воронку, историю общения и клиентов, требующих внимания.",
    ]
    y = h - 621
    for value in bullets:
        c.setFillColor(MINT)
        c.circle(49, y + 3, 3.5, fill=1, stroke=0)
        text(c, 62, y, value, 9.8, TEXT)
        y -= 25

    c.setStrokeColor(LINE)
    c.line(44, 159, w - 44, 159)
    text(c, 44, 136, "Руководитель", 9, MUTED)
    text(c, 44, 116, "Амангелді Д.С.", 11.5, NAVY, True)
    text(c, 44, 96, "+7 706 600 40 10", 9.3, TEXT, True)
    text(c, 44, 80, "Мәңгілік Ел, 55/1", 9.3, TEXT)
    text(c, 44, 64, "danialamangeldi56@gmail.com", 9.3, TEXT)
    c.drawImage(str(SIGNATURE), 302, 53, width=205, height=96, preserveAspectRatio=True, mask="auto")
    c.save()


if __name__ == "__main__":
    main()
