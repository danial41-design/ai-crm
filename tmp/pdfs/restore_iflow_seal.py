from pathlib import Path

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
BASE = ROOT / "tmp" / "pdfs" / "IFlowCRM_Official_Price_List_scanned.png"
SEAL = Path(
    r"C:\Users\aser\AppData\Local\Temp\codex-clipboard-44dfdb52-d4bf-498b-a185-f319d6a36a63.png"
)
WORK = ROOT / "tmp" / "pdfs"
COMPOSITE = WORK / "IFlowCRM_Official_Price_List_scanned_original_seal.png"
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Official_Price_List_scanned_original_seal.pdf"


def remove_white(image: Image.Image) -> Image.Image:
    image = image.convert("RGBA")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            red, green, blue, _ = pixels[x, y]
            # Fade every near-white photographic background away, while retaining
            # antialiased blue pixels at the edge of the original seal.
            brightness = (red + green + blue) / 3
            alpha = int(max(0, min(255, (235 - brightness) * 12.75)))
            pixels[x, y] = (red, green, blue, alpha)
    bbox = image.getbbox()
    return image.crop(bbox) if bbox else image


def main():
    base = Image.open(BASE).convert("RGBA")
    seal = remove_white(Image.open(SEAL))
    # Replace the seal only. The original bright blue seal is kept untouched;
    # scan treatment remains on the surrounding document.
    background = base.getpixel((1120, 1800))
    base.paste(background, (1130, 1665, 1435, 1965))
    seal = seal.resize((226, 226), Image.Resampling.LANCZOS)
    base.alpha_composite(seal, (1167, 1700))
    base.convert("RGB").save(COMPOSITE, quality=98)

    page_width = 729.6
    page_height = page_width * base.height / base.width
    pdf = canvas.Canvas(str(OUT), pagesize=(page_width, page_height), pageCompression=1)
    pdf.drawImage(ImageReader(COMPOSITE), 0, 0, width=page_width, height=page_height)
    pdf.save()


if __name__ == "__main__":
    main()
