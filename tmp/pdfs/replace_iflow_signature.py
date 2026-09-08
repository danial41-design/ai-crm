from pathlib import Path

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
BASE = Path(r"C:\Users\aser\Downloads\IFlowCRM-Official-Price-List.png")
SIGNATURE = Path(
    r"C:\Users\aser\AppData\Local\Temp\codex-clipboard-1d29f744-54c4-4ab3-9a5c-46e3dc10ffd7.png"
)
WORK = ROOT / "tmp" / "pdfs"
COMPOSITE = WORK / "IFlowCRM_Official_Price_List_signed.png"
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Official_Price_List_signed.pdf"


def transparent_signature(source: Image.Image) -> Image.Image:
    """Keep every non-white pixel from the supplied signature photograph unchanged."""
    image = source.convert("RGBA")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            red, green, blue, _alpha = pixels[x, y]
            # The provided image has a plain white background. Only that background
            # becomes transparent; the signature strokes themselves are untouched.
            alpha = 0 if red > 245 and green > 245 and blue > 245 else 255
            pixels[x, y] = (red, green, blue, alpha)
    bbox = image.getbbox()
    return image.crop(bbox) if bbox else image


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    base = Image.open(BASE).convert("RGBA")
    sign = transparent_signature(Image.open(SIGNATURE))

    # Cover only the old signature; its neighbouring seal stays intact.
    # Coordinates are in the original 1520 x 2140 design supplied by the user.
    base.paste((255, 255, 255, 255), (872, 1710, 1116, 1908))
    target_width = 174
    target_height = round(sign.height * target_width / sign.width)
    sign = sign.resize((target_width, target_height), Image.Resampling.LANCZOS)
    base.alpha_composite(sign, (906, 1740))
    base.convert("RGB").save(COMPOSITE, quality=100)

    # One PDF page, retaining the reference layout at its original proportions.
    page_width = 729.6
    page_height = page_width * base.height / base.width
    pdf = canvas.Canvas(str(OUT), pagesize=(page_width, page_height), pageCompression=1)
    pdf.drawImage(ImageReader(COMPOSITE), 0, 0, width=page_width, height=page_height)
    pdf.save()


if __name__ == "__main__":
    main()
