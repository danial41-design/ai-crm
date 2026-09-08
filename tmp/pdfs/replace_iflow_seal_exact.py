from pathlib import Path

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


ROOT = Path(r"C:\Users\aser\Desktop\crm-ai-main")
BASE = ROOT / "tmp" / "pdfs" / "IFlowCRM_Official_Price_List_scanned.png"
SEAL = Path(
    r"C:\Users\aser\AppData\Local\Temp\codex-clipboard-6f22cb0b-9304-4b1d-b107-cc358e9f0934.png"
)
WORK = ROOT / "tmp" / "pdfs"
COMPOSITE = WORK / "IFlowCRM_Official_Price_List_exact_seal.png"
OUT = ROOT / "output" / "pdf" / "IFlowCRM_Official_Price_List_exact_seal.pdf"


def main():
    base = Image.open(BASE).convert("RGB")
    seal = Image.open(SEAL).convert("RGB")
    # Remove the current seal completely, then paste the supplied seal image as-is.
    background = base.getpixel((1120, 1800))
    base.paste(background, (1120, 1660, 1440, 1970))
    seal = seal.resize((230, 209), Image.Resampling.LANCZOS)
    base.paste(seal, (1160, 1700))
    base.save(COMPOSITE, quality=98)

    page_width = 729.6
    page_height = page_width * base.height / base.width
    pdf = canvas.Canvas(str(OUT), pagesize=(page_width, page_height), pageCompression=1)
    pdf.drawImage(ImageReader(COMPOSITE), 0, 0, width=page_width, height=page_height)
    pdf.save()


if __name__ == "__main__":
    main()
