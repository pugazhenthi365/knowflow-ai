"""Regenerates the binary sample documents (``python -m knowflow_api.evaluation.build_samples``).

The Markdown and text samples are edited by hand; the PDF and DOCX are written from the text here.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
from docx import Document

SAMPLES = Path(__file__).parent / "samples"

PDF_PAGES = [
    (
        "PickPal User Guide",
        [
            "Fictional sample document of Northwind Robotics.",
            "PickPal is a mobile picking robot for small warehouses. It drives to a shelf, "
            "recognises products with its camera and places them in a tray.",
            "The maximum payload of the PickPal robot is 12 kilograms. The robot reaches shelves "
            "up to 2.1 metres high and drives at a top speed of 1.5 metres per second.",
            "PickPal may only be used indoors on level floors. The permitted temperature range is "
            "5 to 35 degrees Celsius.",
        ],
    ),
    (
        "Battery and charging",
        [
            "On one charge, the battery runs for 10 hours of normal operation.",
            "A full battery charge takes 90 minutes. The robot returns to its charging dock on its "
            "own when the battery level falls below 15 percent.",
            "Use only the supplied charging dock. The dock needs 40 centimetres of free space on each side.",
        ],
    ),
    (
        "Maintenance and error codes",
        [
            "Clean the camera lens once a week with a dry microfibre cloth. Do not use alcohol or "
            "other solvents.",
            "Error code E17 means that the robot has lost its Wi-Fi connection. Move it closer to an "
            "access point and restart it.",
            "Error code E42 means that the gripper is blocked. Switch the robot off, remove the "
            "object and switch it on again.",
            "Error code E58 means that the emergency stop button was pressed. Turn the red button "
            "clockwise to release it.",
        ],
    ),
]

DOCX_SECTIONS = [
    (
        "Passwords and sign-in",
        [
            "Passwords must be at least 14 characters long. Passwords must never be shared or "
            "reused, and are kept in the company password manager.",
            "Multi-factor authentication is mandatory for email, the VPN and all administration tools.",
        ],
    ),
    (
        "Devices",
        [
            "A lost laptop or phone must be reported to the security team within 2 hours. The team "
            "locks and wipes the device remotely.",
            "Laptops are encrypted and lock automatically after 5 minutes without activity.",
        ],
    ),
    (
        "Data classification",
        [
            "Confidential data may only be stored in the Vault system. It must not be sent by email "
            "or copied to USB drives.",
        ],
    ),
    (
        "Access reviews",
        [
            "Access rights are reviewed every quarter by the owner of each system. Access that is no "
            "longer needed is removed within 5 working days.",
        ],
    ),
]
DOCX_TABLE = [
    ("Class", "Examples", "Sharing"),
    ("Public", "Website, brochures", "No restrictions"),
    ("Internal", "Handbook, meeting notes", "Employees only"),
    ("Confidential", "Contracts, salaries", "Named people only"),
]


def build_pdf(path: Path) -> None:
    pdf = pymupdf.open()
    for title, paragraphs in PDF_PAGES:
        page = pdf.new_page()
        page.insert_text((72, 90), title, fontsize=20)
        top = 120.0
        for paragraph in paragraphs:
            box = pymupdf.Rect(72, top, 523, top + 90)
            page.insert_textbox(box, paragraph, fontsize=11, lineheight=1.4)
            top += 72
    pdf.set_metadata({"title": "PickPal User Guide", "author": "Northwind Robotics (fictional)"})
    pdf.save(path, garbage=4, deflate=True)


def build_docx(path: Path) -> None:
    document = Document()
    document.add_heading("Information Security Policy", level=0)
    document.add_paragraph("Fictional sample policy of Northwind Robotics.")
    for heading, paragraphs in DOCX_SECTIONS:
        document.add_heading(heading, level=1)
        for paragraph in paragraphs:
            document.add_paragraph(paragraph)
        if heading == "Data classification":
            table = document.add_table(rows=0, cols=3)
            for row in DOCX_TABLE:
                for cell, value in zip(table.add_row().cells, row, strict=True):
                    cell.text = value
    document.save(str(path))


if __name__ == "__main__":
    build_pdf(SAMPLES / "pickpal-user-guide.pdf")
    build_docx(SAMPLES / "information-security-policy.docx")
