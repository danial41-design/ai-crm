from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
SOURCE = ROOT / "tmp" / "pdfs" / "IFlowCRM_Official_Price_List_signed.png"
WORK = ROOT / "tmp" / "pdfs"
COMPOSITE = WORK / "IFlowCRM_Official_Price_List_scanned.png"
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Official_Price_List_scanned.pdf"


def main():
    image = Image.open(SOURCE).convert("RGB")
    # A restrained office-scanner treatment: colours are less saturated, whites
    # have a faint warm paper cast, and micro-noise removes the digital-flat look.
    image = ImageEnhance.Color(image).enhance(0.58)
    image = ImageEnhance.Contrast(image).enhance(0.92)
    image = ImageEnhance.Brightness(image).enhance(0.985)
    paper = Image.new("RGB", image.size, (246, 243, 237))
    image = Image.blend(image, paper, 0.042)
    grain = Image.effect_noise(image.size, 3.0)
    grain = ImageOps.colorize(grain, black=(225, 223, 218), white=(255, 254, 249))
    image = Image.blend(image, grain, 0.025)
    # The radius is intentionally tiny: typography, signature, and seal remain crisp.
    image = image.filter(ImageFilter.GaussianBlur(radius=0.08))
    image.save(COMPOSITE, quality=98)

    page_width = 729.6
    page_height = page_width * image.height / image.width
    pdf = canvas.Canvas(str(OUT), pagesize=(page_width, page_height), pageCompression=1)
    pdf.drawImage(ImageReader(COMPOSITE), 0, 0, width=page_width, height=page_height)
    pdf.save()


if __name__ == "__main__":
    main()
