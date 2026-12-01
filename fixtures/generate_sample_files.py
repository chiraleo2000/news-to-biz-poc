"""Generate sample PDF, scanned PNG (for OCR), and 5-file ZIP fixtures."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int = 28) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def generate_all(out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Valid extractable PDF
    pdf_path = out_dir / "sample_report.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=14)
    pdf.cell(0, 10, "News-to-Biz Cybercrime & Deepfake Report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(
        0,
        7,
        (
            "Ministry of Digital Economy (DE) assigned NCSA as lead agency for "
            "Deepfake detection and scammer monitoring pilot starting 2027-02-01. "
            "Presales opportunity OPP-2570-014 targets SOC and AI verification tools "
            "with estimated budget 12,000,000 THB."
        ),
    )
    pdf.output(str(pdf_path))

    # 2. High-contrast PNG for Tesseract OCR
    png_path = out_dir / "sample_scanned.png"
    img = Image.new("RGB", (1100, 320), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = _load_font(28)
    draw.text(
        (40, 50),
        "N2B-SCAN-2026: NCSA Deepfake Pilot\nStart Date: 2027-02-01\nBudget: 12,000,000 THB\nAgency: Ministry of Digital Economy",
        fill=(0, 0, 0),
        font=font,
    )
    img.save(png_path)

    # 3. ZIP bundle with 5 distinct files
    zip_path = out_dir / "sample_bundle.zip"
    entries = {
        "01_news.txt": "Breaking Cybercrime Alert: NCSA launches anti-scammer platform in Q1 2027.",
        "02_policy.md": "# AI Governance Draft\nAll agencies must log model updates and keep audit evidence.",
        "03_agency.html": "<html><body><h2>ETDA Notice</h2><p>Digital ID and AI Risk guidelines published.</p></body></html>",
        "04_budget.csv": "agency,program,budget_thb\nNCSA,Deepfake SOC,12000000\nETDA,AI Governance,8500000\n",
        "05_brief.json": json.dumps(
            {
                "title": "Consortium Readiness Brief",
                "domain": "cyber",
                "capabilities": ["AI Gateway", "SOC", "Evidence Vault"],
            },
            ensure_ascii=False,
        ),
    }
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in entries.items():
            zf.writestr(fname, content)

    return {
        "pdf": str(pdf_path),
        "png": str(png_path),
        "zip": str(zip_path),
    }


if __name__ == "__main__":
    result = generate_all(Path(__file__).resolve().parent / "sample_docs")
    print(json.dumps(result, indent=2))
