#!/usr/bin/env python3
"""Read-only release checks for the NAB static guidance package."""

from __future__ import annotations

import re
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quick_rules as qr  # noqa: E402


ROOT = Path(__file__).resolve().parent.parent
CHAPTERS_DIR = ROOT / "chapters"
EXPECTED_SLUGS = [
    "chapter-01-tong-quan.html",
    "chapter-02-nguyen-tac-su-dung-ai-an-toan.html",
    "chapter-03-ky-thuat-viet-prompt.html",
    "chapter-04-ms365-tong-quan.html",
    "chapter-05-ms365-copilot.html",
    "chapter-06-ms365-teams.html",
    "chapter-07-ms365-outlook.html",
    "chapter-08-ms365-word.html",
    "chapter-09-ms365-excel.html",
    "chapter-10-ms365-powerpoint.html",
    *qr.QUICK_GROUP_SLUGS.values(),
    "chapter-16-chon-ai-theo-nhu-cau.html",
    "chapter-17-ai-hoi-thoai-tro-ly-da-nang.html",
    "chapter-18-notebooklm-lam-viec-voi-tai-lieu.html",
    "chapter-19-ai-thiet-ke-trinh-bay.html",
    "chapter-20-ai-tao-hinh-anh-video.html",
    "chapter-21-ai-agent-tu-dong-hoa.html",
    "chapter-22-du-lieu-duoc-phep-khong-duoc-phep.html",
    "chapter-23-giai-thich-thuat-ngu.html",
]
EXPECTED_CHAPTERS = [CHAPTERS_DIR / slug for slug in EXPECTED_SLUGS]
EXPECTED_QUICK_TASKS = [CHAPTERS_DIR / slug for slug in qr.QUICK_TASK_PAGES]
EXPECTED_HTML = [ROOT / "index.html", *EXPECTED_CHAPTERS, *EXPECTED_QUICK_TASKS]
RELEASE_DIRS = ["chapters", "assets", "logo"]
TEXT_SUFFIXES = {".html", ".css", ".js", ".json", ".svg", ".md", ".txt"}
PUBLIC_DATA_WARNING = "Chỉ sử dụng công cụ AI tham khảo với dữ liệu công khai. Không sử dụng dữ liệu của Nam A Bank, dữ liệu khách hàng hoặc bất kỳ dữ liệu nội bộ nào."
EXTERNAL_SCHEMES = {"http", "https", "mailto", "tel"}
RESOURCE_TAG_ATTRS = {
    "script": "src",
    "img": "src",
    "link": "href",
    "iframe": "src",
    "source": "src",
}


class DocumentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.resources: list[tuple[str, str]] = []
        self.images_without_alt: list[str] = []
        self.videos: list[tuple[str, str]] = []
        self.h1_count = 0
        self.heading_levels: list[int] = []
        self.title_depth = 0
        self.title_text: list[str] = []
        self.html_lang: str | None = None
        self.has_main = False
        self.has_skip_link = False
        self.chapter_nav_current = 0
        self.walkthrough_count = 0
        self.faq_count = 0
        self.table_count = 0
        self.danger_callout_count = 0
        self.doc_figures_missing_elements: list[str] = []
        self._chapter_nav_depth = 0
        self._doc_figure_stack: list[dict[str, bool]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        classes = set(values.get("class", "").split())
        if "walkthrough" in classes:
            self.walkthrough_count += 1
        if "faq-item" in classes:
            self.faq_count += 1
        if tag == "table" and "content-table" in classes:
            self.table_count += 1
        if "danger" in classes and ({"callout", "status-notice"} & classes):
            self.danger_callout_count += 1
        if tag == "html":
            self.html_lang = values.get("lang")
        if tag == "main":
            self.has_main = True
        if tag == "h1":
            self.h1_count += 1
        if re.fullmatch(r"h[1-6]", tag):
            self.heading_levels.append(int(tag[1]))
        if tag == "title":
            self.title_depth += 1
        if values.get("id"):
            self.ids.append(values["id"])
        if tag == "nav" and "nav-group" in classes:
            self._chapter_nav_depth += 1
        if tag == "figure" and "doc-figure" in classes:
            self._doc_figure_stack.append({"img": False, "figcaption": False})
        if self._doc_figure_stack:
            if tag == "img":
                self._doc_figure_stack[-1]["img"] = True
            elif tag == "figcaption":
                self._doc_figure_stack[-1]["figcaption"] = True
        if tag == "a":
            href = values.get("href", "")
            self.links.append((tag, href))
            if "skip-link" in classes and href.startswith("#"):
                self.has_skip_link = True
            if self._chapter_nav_depth and values.get("aria-current") == "page":
                self.chapter_nav_current += 1
        if tag == "img" and "alt" not in values:
            self.images_without_alt.append(values.get("src", "<unknown>"))
        resource_attr = RESOURCE_TAG_ATTRS.get(tag)
        if resource_attr and values.get(resource_attr):
            self.resources.append((tag, values[resource_attr]))
        if tag == "video":
            self.videos.append((values.get("src", ""), values.get("poster", "")))
            if values.get("src"):
                self.resources.append(("video", values["src"]))
            if values.get("poster"):
                self.resources.append(("video-poster", values["poster"]))
        if tag == "script" and values.get("type", "").lower() == "module":
            self.resources.append(("module-script", values.get("src", "<inline>")))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self.title_depth:
            self.title_depth -= 1
        if tag == "nav" and self._chapter_nav_depth:
            self._chapter_nav_depth -= 1
        if tag == "figure" and self._doc_figure_stack:
            figure = self._doc_figure_stack.pop()
            if not figure["img"]:
                self.doc_figures_missing_elements.append("img")
            if not figure["figcaption"]:
                self.doc_figures_missing_elements.append("figcaption")

    def handle_data(self, data: str) -> None:
        if self.title_depth:
            self.title_text.append(data)

    def finish(self) -> None:
        while self._doc_figure_stack:
            figure = self._doc_figure_stack.pop()
            if not figure["img"]:
                self.doc_figures_missing_elements.append("img")
            if not figure["figcaption"]:
                self.doc_figures_missing_elements.append("figcaption")


def parse_documents(paths: list[Path]) -> dict[Path, DocumentParser]:
    parsed: dict[Path, DocumentParser] = {}
    for path in paths:
        parser = DocumentParser()
        parser.feed(path.read_text(encoding="utf-8"))
        parser.finish()
        parsed[path] = parser
    return parsed


def local_target(source: Path, href: str) -> tuple[Path, str] | None:
    parts = urlsplit(href)
    if parts.scheme.lower() in EXTERNAL_SCHEMES or href.startswith("//"):
        return None
    if parts.scheme or parts.netloc:
        return None
    raw_path = unquote(parts.path)
    target = source if not raw_path else (source.parent / raw_path).resolve()
    return target, unquote(parts.fragment)


def live_tool_rule_applies(name: str) -> bool:
    """Luật 2–3 walkthrough + 5–8 FAQ chỉ áp cho chương Microsoft 365 (04–10)."""
    match = re.match(r"chapter-(\d{2})-[a-z]", name)
    return bool(match) and 4 <= int(match.group(1)) <= 10


def release_text_files(root: Path) -> list[Path]:
    """File văn bản thuộc gói phát hành: index.html, chapters/, assets/, logo/."""
    files = [root / "index.html"] if (root / "index.html").is_file() else []
    for folder in RELEASE_DIRS:
        base = root / folder
        if base.is_dir():
            files.extend(p for p in sorted(base.rglob("*")) if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES)
    return files


_LINK_A = r'<a\b[^>]*?\bhref="(?P<href>[^"]+)"[^>]*>.*?</a>'
_LINK_CODE = r'<(?P<tag>code|pre)\b[^>]*>\s*(?P<text>[^<]+?)\s*</(?P=tag)>'
_LINK_THEN_CODE = re.compile(_LINK_A + r"\s*" + _LINK_CODE, re.S)
_CODE_THEN_LINK = re.compile(_LINK_CODE + r"\s*" + _LINK_A, re.S)


def duplicated_link_urls(html: str) -> list[str]:
    """URL hiển thị lặp: vừa trong <a href> vừa trong <code>/<pre> đứng ngay cạnh (chỉ cách nhau khoảng trắng)."""
    found: list[str] = []
    for pattern in (_LINK_THEN_CODE, _CODE_THEN_LINK):
        for match in pattern.finditer(html):
            if match.group("href") == match.group("text") and match.group("href") not in found:
                found.append(match.group("href"))
    return found


def run() -> list[str]:
    errors: list[str] = []

    # tmp.html is the explicitly retained visual reference, not a release page.
    root_html_paths = sorted(path for path in ROOT.glob("*.html") if path.name != "tmp.html")
    chapter_html_paths = sorted(CHAPTERS_DIR.glob("*.html"))
    html_paths = [*root_html_paths, *chapter_html_paths]
    expected_paths = EXPECTED_HTML
    if root_html_paths != [ROOT / "index.html"]:
        errors.append("Root must contain only index.html; chapters belong in chapters/")
    expected_count = 23 + len(qr.QUICK_TASK_PAGES)
    if len(chapter_html_paths) != expected_count:
        errors.append(f"Expected {expected_count} chapter HTML files, found {len(chapter_html_paths)}")
    unexpected = sorted(set(html_paths) - set(expected_paths))
    if unexpected:
        errors.append("Unexpected HTML: " + ", ".join(str(path.relative_to(ROOT)) for path in unexpected))
    missing = sorted(set(expected_paths) - set(html_paths))
    if missing:
        errors.append("Missing HTML: " + ", ".join(path.name for path in missing))
        return errors

    parsed = parse_documents(html_paths)
    chapter_names = set(EXPECTED_SLUGS) | set(qr.QUICK_TASK_PAGES)
    quick_videos: list[tuple[Path, str, str]] = []
    login_pages: dict[str, str] = {}
    source_register_text = (ROOT / "qa" / "source-register.md").read_text(encoding="utf-8")
    registered_source_ids = set(re.findall(r"^\| ((?:NAB|VEN)-[A-Z]+-\d{3}) \|", source_register_text, re.M))
    stylesheet = (ROOT / "assets" / "css" / "style.css").read_text(encoding="utf-8")
    for selector in [".nav-badge", ".tag-live", ".tag-reference"]:
        if selector in stylesheet:
            errors.append(f"assets/css/style.css: obsolete label style is still present: {selector}")

    for path, doc in parsed.items():
        rel = path.relative_to(ROOT)
        if doc.html_lang != "vi":
            errors.append(f"{rel}: html lang must be vi")
        if doc.h1_count != 1:
            errors.append(f"{rel}: expected one h1, found {doc.h1_count}")
        if not doc.heading_levels or doc.heading_levels[0] != 1:
            errors.append(f"{rel}: first heading must be h1")
        for previous, current in zip(doc.heading_levels, doc.heading_levels[1:]):
            if current > previous + 1:
                errors.append(f"{rel}: heading level jumps from h{previous} to h{current}")
                break
        if not "".join(doc.title_text).strip():
            errors.append(f"{rel}: missing non-empty title")
        if not doc.has_main:
            errors.append(f"{rel}: missing main landmark")
        if not doc.has_skip_link:
            errors.append(f"{rel}: missing skip link")
        if doc.images_without_alt:
            errors.append(f"{rel}: images missing alt: {', '.join(doc.images_without_alt)}")
        if doc.doc_figures_missing_elements:
            errors.append(f"{rel}: documentation figures missing required elements: {', '.join(doc.doc_figures_missing_elements)}")
        duplicates = sorted({item for item in doc.ids if doc.ids.count(item) > 1})
        if duplicates:
            errors.append(f"{rel}: duplicate ids: {', '.join(duplicates)}")

        href_names = {Path(urlsplit(href).path).name for _, href in doc.links if urlsplit(href).path}
        missing_chapter_links = sorted(chapter_names - href_names)
        if missing_chapter_links:
            errors.append(f"{rel}: missing links to {len(missing_chapter_links)} chapter(s)")

        if path.name.startswith("chapter-") and doc.chapter_nav_current != 1:
            errors.append(f"{rel}: expected one current item in chapter navigation, found {doc.chapter_nav_current}")

        if path.name.startswith("chapter-"):
            text = path.read_text(encoding="utf-8")
            forbidden_labels = [
                'class="nav-badge',
                "Dự thảo 0.9",
                "Kiểm chứng nguồn:",
                '<span class="tag">Đối tượng:',
                '<span class="tag">Owner:',
                "— TRỌNG TÂM",
                "— THAM KHẢO",
                ">NÂNG CAO<",
            ]
            for label in forbidden_labels:
                if label in text:
                    errors.append(f"{rel}: obsolete label is still rendered: {label!r}")
            tenant_confirmation_patterns = [
                r"SME (?:phải |cần )?xác nhận",
                r"xác nhận[^.<]{0,120}tenant NAB",
                r"tenant NAB[^.<]{0,120}xác nhận",
                r"cần xác nhận[^.<]{0,120}tenant",
                r"SME[^.<]{0,80}(?:confirm|điền)",
                r"checklist SME",
            ]
            for pattern in tenant_confirmation_patterns:
                if re.search(pattern, text, re.I):
                    errors.append(f"{rel}: tenant confirmation note is still rendered: {pattern!r}")
            if "Mã nguồn kiểm soát:" not in text:
                errors.append(f"{rel}: missing required metadata label 'Mã nguồn kiểm soát:'")
            if not re.search(r"\b(?:NAB|VEN)-[A-Z]+-\d{3}\b", text):
                errors.append(f"{rel}: missing Source ID value")
            page_source_ids = set(re.findall(r"\b(?:NAB|VEN)-[A-Z]+-\d{3}\b", text))
            unknown_source_ids = sorted(page_source_ids - registered_source_ids)
            if unknown_source_ids:
                errors.append(f"{rel}: Source ID not declared in source register: {', '.join(unknown_source_ids)}")

            number_match = re.match(r"chapter-(\d{2})-", path.name)
            number = int(number_match.group(1)) if number_match else 0
            if path.name in qr.QUICK_GROUP_SLUGS.values():
                errors.extend(qr.check_quick_group_page(path.name, text))
            elif path.name in qr.QUICK_TASK_PAGES:
                errors.extend(qr.check_quick_task_page(path.name, text))
            if qr.is_quick_slug(path.name):
                quick_videos.extend((path, src, poster) for src, poster in doc.videos)
                login_pages[path.name] = text
            if live_tool_rule_applies(path.name):
                if not 2 <= doc.walkthrough_count <= 3:
                    errors.append(f"{rel}: live-tool page needs 2-3 walkthroughs, found {doc.walkthrough_count}")
                if not 5 <= doc.faq_count <= 8:
                    errors.append(f"{rel}: live-tool page needs 5-8 FAQs, found {doc.faq_count}")
            if 16 <= number <= 21:
                if doc.walkthrough_count != 1:
                    errors.append(f"{rel}: reference-tool page needs one walkthrough, found {doc.walkthrough_count}")
                if not 3 <= doc.faq_count <= 5:
                    errors.append(f"{rel}: reference-tool page needs 3-5 FAQs, found {doc.faq_count}")
            if number in {2, 3, 16, 17, 19, 20, 21, 22, 23} and doc.table_count < 1:
                errors.append(f"{rel}: expected at least one content table")
            if number in {2, 16, 17, 18, 19, 20, 21, 22} and doc.danger_callout_count < 1:
                errors.append(f"{rel}: expected at least one prominent danger warning")

        for tag, resource in doc.resources:
            parts = urlsplit(resource)
            if parts.scheme.lower() in EXTERNAL_SCHEMES or resource.startswith("//"):
                errors.append(f"{rel}: external auto-loaded resource in {tag}: {resource}")
            if tag == "module-script":
                errors.append(f"{rel}: ES module script is not allowed for file://")

        for _, href in doc.links:
            if not href:
                errors.append(f"{rel}: empty href")
                continue
            target_info = local_target(path, href)
            if target_info is None:
                continue
            target, fragment = target_info
            try:
                target.relative_to(ROOT)
            except ValueError:
                errors.append(f"{rel}: local link escapes package: {href}")
                continue
            if not target.exists():
                errors.append(f"{rel}: broken local link: {href}")
                continue
            if fragment and target.suffix.lower() == ".html":
                target_doc = parsed.get(target)
                if target_doc is None:
                    parser = DocumentParser()
                    parser.feed(target.read_text(encoding="utf-8"))
                    target_doc = parser
                if fragment not in target_doc.ids:
                    errors.append(f"{rel}: missing fragment {fragment!r} in {target.name}")

        for _, resource in doc.resources:
            target_info = local_target(path, resource)
            if target_info is None:
                continue
            target, _ = target_info
            if not target.exists():
                errors.append(f"{rel}: missing local resource: {resource}")

        text = path.read_text(encoding="utf-8")
        if re.search(r"(?:src|href)=[\"'](?:file:|[A-Za-z]:\\|/(?!/))", text, re.I):
            errors.append(f"{rel}: contains absolute/root local path")

    for number in range(16, 22):
        path = EXPECTED_CHAPTERS[number - 1]
        text = path.read_text(encoding="utf-8")
        if PUBLIC_DATA_WARNING not in text:
            errors.append(f"{path.name}: missing public-data-only warning")

    errors.extend(qr.check_locked_content(ROOT / "tools"))
    errors.extend(qr.check_login_pages(login_pages))
    errors.extend(qr.check_videos(ROOT, quick_videos))
    errors.extend(qr.check_banned_patterns(release_text_files(ROOT), ROOT))

    live_paths = [*EXPECTED_CHAPTERS[3:10], *(CHAPTERS_DIR / slug for slug in qr.QUICK_GROUP_SLUGS.values()), *EXPECTED_QUICK_TASKS]
    for path in live_paths:
        if "Đang sử dụng tại NAB" not in path.read_text(encoding="utf-8"):
            errors.append(f"{path.name}: missing live-tool status")

    for path in EXPECTED_HTML:
        text = path.read_text(encoding="utf-8")
        if "Phụ lục: Giải thích thuật ngữ" not in text:
            errors.append(f"{path.name}: navigation is missing the glossary appendix label")

    glossary_text = EXPECTED_CHAPTERS[22].read_text(encoding="utf-8")
    glossary_section = re.search(
        r'<section id="bang-thuat-ngu".*?<tbody>(.*?)</tbody>',
        glossary_text,
        re.S,
    )
    if glossary_section is None:
        errors.append("chapter-23-giai-thich-thuat-ngu.html: missing glossary table body")
    else:
        rows = re.findall(r"<tr>(.*?)</tr>", glossary_section.group(1), re.S)
        cells = [re.findall(r"<td>(.*?)</td>", row, re.S) for row in rows]
        if len(rows) < 30:
            errors.append(
                "chapter-23-giai-thich-thuat-ngu.html: glossary must contain at least 30 terms"
            )
        if any(len(row_cells) != 5 for row_cells in cells):
            errors.append(
                "chapter-23-giai-thich-thuat-ngu.html: every glossary row must have five columns"
            )
        terms = [re.sub(r"<[^>]+>", "", row_cells[0]).strip() for row_cells in cells if row_cells]
        if terms != sorted(terms, key=str.casefold):
            errors.append(
                "chapter-23-giai-thich-thuat-ngu.html: glossary terms must be alphabetically sorted"
            )

    required_glossary_headers = ["Thuật ngữ", "Tên đầy đủ", "Giải thích", "Ví dụ", "Lưu ý"]
    for header in required_glossary_headers:
        if f'<th scope="col">{header}</th>' not in glossary_text:
            errors.append(
                f"chapter-23-giai-thich-thuat-ngu.html: missing glossary column {header!r}"
            )

    vietnamese_ui_labels = {
        "Use case và cách chọn phạm vi": "Tình huống sử dụng và cách chọn phạm vi",
        "Walkthrough ": "Hướng dẫn ",
        "Mở tất cả FAQ": "Mở tất cả câu hỏi",
    }
    for path in EXPECTED_HTML:
        text = path.read_text(encoding="utf-8")
        for old_label, replacement in vietnamese_ui_labels.items():
            if old_label in text:
                errors.append(
                    f"{path.name}: replace {old_label!r} with Vietnamese label {replacement!r}"
                )

    malformed_localization_fragments = [
        "kho kiến thứcs",
        "out-of-phạm vi",
        "Co-người chịu trách nhiệm",
        "dữ liệu classification",
        "hết hạn xác thực check",
        "User acceptance kiểm thử",
        "assignment works",
        "sensitive/môi trường chính thức system",
        "partial/misinterpreted",
        "check chính thống",
        "môi trường chính thức system",
        "không accept",
        "Access yêu cầu",
        "không chọn all",
        "nếu applicable",
        "NAB-được phê duyệt storage",
        "không upload trực tiếp sensitive",
        "Research execute",
        "expected kết quả",
        "sau khi complete",
        "Citations có",
        "full bối cảnh",
        "Research/Scenarios kết quả",
        "phân loại dữ liệu label",
        "không bypass",
        "Review do AI đề xuất",
        "match nguồn",
        "sign-off",
        "có thể skip",
        "có thể include",
        "Production automation",
        "Write action",
        "use kiểm thử target",
        "môi trường chính thức ghi dữ liệu",
        "Test environment",
        "dữ liệu representative",
        "được handle",
        "AI luôn map",
        "không autonomous",
        "explicit phê duyệt gate",
        "human kiểm tra",
        "Task assignment",
        "clean up partial writes",
        "restore previous phiên bản",
        "impacted users",
        "sensitivity chính sách",
        "brand/accessibility kiểm tra",
        "Research kế hoạch",
        "Research kết quả",
        "Scenarios kết quả",
        "mục tiêu/mục tiêu",
        "date cutoff",
        "partial match",
        "misinterpreted",
        "exploratory vùng làm việc",
        "môi trường chính thức dashboards",
        "full control",
        "inventory kết nối",
        "thông tin xác thực phạm vi",
        "resource giới hạn",
        "kiểm thử phase",
        "backup người chịu trách nhiệm",
        "đầu vào default",
        "confirmation setting",
        "người chịu trách nhiệm hoặc admin",
        "dữ liệu quyền",
        "fact-check",
        "mục đích và access",
        "Review kế hoạch",
        "Approval bởi",
        "risk/ATTT",
        "automation ghi",
        "Topics là",
        "members hỏi đáp",
        "Thêm members",
        "mời user hoặc group",
        "Review access",
        "cùng biên tập hoặc view",
        "Permissions:",
        "Dataset settings",
        "Refresh lịch chạy",
        "Monitor refresh history",
        "phát hiện failures",
        "restrict viewer controls",
        "không thay thế verification",
        "definitions",
        "control totals",
        "cross-check",
        "source type",
        "ngày publish",
        "based on your",
        "đề xuất alternatives",
        "change cách tổng hợp",
        "ask follow-up",
        "Add more",
        "cross-dataset phân tích",
        "Refine vùng",
        "format labels",
        "Save Scenario",
        "business judgment",
        "entry point",
        "context menu",
        "đối thủ phân tích",
        "trend báo cáo",
        "policy summaries",
        "multi-nguồn",
        "liên nhóm kết quả",
        "analyze documents",
        "user upload files",
        "Research mục tiêu",
        "Context giúp",
        "source preferences",
        "search terms",
        "AI kế hoạch",
        "Steps/tác vụ",
        "Expected format",
        "expected thời gian",
        "Adjust phạm vi",
        "nguồn count",
        "Inspect trích dẫn",
        "verify evidence",
        "full paragraph",
        "highlighted snippet",
        "chính thống nguồn",
        "regulator announcement",
        "cross-nguồn",
        "workpaper",
        "Edit và",
        "Export vào",
        "users/groups",
        "aggregation logic",
        "chart type",
        "calculated fields",
        "join logic",
        "definition document",
        "downstream effect",
        "response logic",
        "Runtime cần",
        "missing/đầu vào",
        "detect intent",
        "staging/môi trường",
        "centralized lịch chạy",
        "operational dashboard",
        "risk rating",
        "rollback tài liệu",
        "lease privilege",
        "responder action",
        "pass cả happy",
        "partial/bị",
        "trước khi execute",
        "dữ liệu as of",
        "nguồn notes",
        "Remove nhận định",
        "nguồn register",
        "Plan rộng",
        "Report có",
        "phân tích có AI hỗ trợ vùng làm việc",
        "do AI đề xuất kết quả phân tích",
        "scenario vùng làm việc",
        "AI đề xuất ban đầu biểu đồ",
        "AI đề xuất analysis canvas",
        "phân tích mục tiêu",
        "AI kết quả phân tích",
        "kiểm tra Kế hoạch",
    ]
    for path in EXPECTED_HTML:
        text = path.read_text(encoding="utf-8")
        for fragment in malformed_localization_fragments:
            if fragment in text:
                errors.append(
                    f"{path.name}: malformed Vietnamese localization remains: {fragment!r}"
                )

    chapter_02_reference = re.compile(
        r"(?:Đọc|đọc) Chương 02(?! \(Nguyên tắc sử dụng AI an toàn\))"
    )
    for path in EXPECTED_HTML:
        if chapter_02_reference.search(path.read_text(encoding="utf-8")):
            errors.append(
                f"{path.name}: Chapter 02 reference must include its Vietnamese title"
            )

    for path in html_paths:
        duplicates = duplicated_link_urls(path.read_text(encoding="utf-8"))
        if duplicates:
            errors.append(
                f"{path.relative_to(ROOT)}: link shown twice (<a> plus adjacent <code>/<pre>): {', '.join(duplicates)}"
            )

    code_files = html_paths + list((ROOT / "assets" / "js").glob("*.js"))
    forbidden = re.compile(r"\bfetch\s*\(|XMLHttpRequest|navigator\.serviceWorker|type=[\"']module[\"']")
    for path in code_files:
        if forbidden.search(path.read_text(encoding="utf-8")):
            errors.append(f"{path.relative_to(ROOT)}: contains file://-incompatible runtime pattern")

    for required in [
        ROOT / "assets/css/style.css",
        ROOT / "assets/js/site.js",
        ROOT / "logo/NAB-logo.png",
        ROOT / "logo/background.png",
        ROOT / "qa/source-register.md",
        ROOT / "qa/review-log.md",
        ROOT / "qa/release-checklist.md",
        ROOT / "qa/project-control.md",
        ROOT / "qa/technical-test-report.md",
        ROOT / ".codex/plan.md",
    ]:
        if not required.is_file() or required.stat().st_size == 0:
            errors.append(f"Missing or empty required file: {required.relative_to(ROOT)}")

    documents_dir = ROOT / "documents"
    notice_docx = documents_dir / "thong-bao-noi-bo.docx"
    notice_pdf = documents_dir / "thong-bao-noi-bo.pdf"
    if documents_dir.is_dir():
        for notice in [notice_docx, notice_pdf]:
            if not notice.is_file() or notice.stat().st_size == 0:
                errors.append(f"Missing or empty required file: {notice.relative_to(ROOT)}")

    if notice_docx.is_file():
        try:
            with zipfile.ZipFile(notice_docx) as archive:
                names = set(archive.namelist())
                if "word/media/NAB-logo.png" not in names:
                    errors.append("Notice DOCX does not embed the NAB logo")
                relationships = archive.read("word/_rels/document.xml.rels")
                if b"TargetMode=\"External\"" in relationships or b"file:///" in relationships:
                    errors.append("Notice DOCX contains an external file relationship")
                document_xml = archive.read("word/document.xml")
                match = re.search(rb'Id="([^"]+)"[^>]+Target="media/NAB-logo\.png"', relationships)
                if not match or b'r:embed="' + match.group(1) + b'"' not in document_xml:
                    errors.append("Notice DOCX drawing is not linked to the embedded logo")
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            errors.append(f"Notice DOCX is invalid: {exc}")

    if notice_pdf.is_file() and not notice_pdf.read_bytes().startswith(b"%PDF-"):
        errors.append("Notice PDF does not have a valid PDF header")

    return errors


if __name__ == "__main__":
    failures = run()
    if failures:
        print(f"FAIL: {len(failures)} release check(s) failed")
        for failure in failures:
            print(f"- {failure}")
        sys.exit(1)
    print("PASS: static release checks completed")
    print(f"- index.html and {23 + len(qr.QUICK_TASK_PAGES)} files in chapters/ present")
    print("- internal links, fragments and local resources resolved")
    print("- required metadata, navigation, tables and data warnings present")
    print("- no external auto-loaded resources or forbidden file:// runtime APIs")
