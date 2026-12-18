"""Определение объёма загруженных документов в отдельном процессе."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from defusedxml.ElementTree import fromstring
from pypdf import PdfReader

LIMIT = 15 * 1024 * 1024


def office():
    candidates = [
        os.getenv("SOFFICE"),
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        r"C:\Program Files\LibreOffice\program\soffice.com",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    return next((s for s in candidates if s and Path(s).is_file()), None)


def pdf_count(raw):
    if b"%PDF-" not in raw[:1024]:
        raise ValueError()
    doc = PdfReader(io.BytesIO(raw))
    if doc.is_encrypted:
        raise ValueError()
    return len(doc.pages)


def word_count(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if (
            len(names) > 3000
            or len(set(names)) != len(names)
            or "word/document.xml" not in names
            or sum(v.file_size for v in z.infolist()) > 80 * 1024 * 1024
        ):
            raise ValueError()
        for name in names:
            low = name.lower()
            if (
                "vbaproject" in low
                or "/embeddings/" in low
                or ".." in low.split("/")
                or low.startswith("/")
            ):
                raise ValueError()
            if low.endswith(".rels"):
                for el in fromstring(z.read(name)):
                    if el.get("TargetMode", "").lower() == "external" and not el.get(
                        "Type", ""
                    ).endswith("/hyperlink"):
                        raise ValueError()
        exe = office()
        if not exe:
            # Статистика Word может устареть, помечаем её для клиента.
            if "docProps/app.xml" in names:
                for el in fromstring(z.read("docProps/app.xml")):
                    if el.tag.split("}")[-1] == "Pages" and int(el.text or 0) > 0:
                        return int(el.text), "по статистике Word, проверьте число страниц"
            raise ValueError()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        src = root / "input.docx"
        src.write_bytes(raw)
        profile = root / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user" / "registrymodifications.xcu").write_text(
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>',
            encoding="utf-8",
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in (
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "LANG",
                "TEMP",
                "TMP",
                "LD_LIBRARY_PATH",
                "LOCALAPPDATA",
                "APPDATA",
            )
        }
        env["HOME"] = str(root)
        subprocess.run(
            [
                exe,
                "-env:UserInstallation=" + profile.as_uri(),
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(root),
                str(src),
            ],
            cwd=root,
            env=env,
            check=True,
            timeout=40,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return pdf_count((root / "input.pdf").read_bytes()), "LibreOffice"


def count(raw, ext):
    if len(raw) > LIMIT:
        raise ValueError()
    cmd = [sys.executable, str(Path(__file__).resolve()), ext]
    r = subprocess.run(
        cmd, input=raw, timeout=55, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True
    )
    number, method = r.stdout.decode().strip().split("|", 1)
    return int(number), method


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (25, 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (120 * 1024**2, 120 * 1024**2))
        if sys.argv[1] == "pdf":
            resource.setrlimit(resource.RLIMIT_AS, (700 * 1024**2, 700 * 1024**2))
    raw = sys.stdin.buffer.read(LIMIT + 1)
    n, method = (pdf_count(raw), "PDF") if sys.argv[1] == "pdf" else word_count(raw)
    if not 1 <= n <= 1000:
        sys.exit(1)
    sys.stdout.buffer.write(f"{n}|{method}".encode())
