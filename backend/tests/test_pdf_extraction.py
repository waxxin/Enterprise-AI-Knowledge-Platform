"""P2 整改测试：PDF 中文提取伪空格修复。

覆盖：
- _fix_cjk_spacing 纯函数边界（数字/日期/金额/小数/电话/型号/英文/表格）；
- fitz 构造 PDF 的提取回归（原始文件 → parse_document）；
- 端到端：上传 PDF → Chunk 内容已修复。
"""
import fitz
import pytest

from app.parsing import _fix_cjk_spacing, parse_document


class TestFixCjkSpacingUnit:
    def test_broken_digits_joined(self):
        assert _fix_cjk_spacing("密码必须每 9 0 天更换一次") == "密码必须每90天更换一次"
        assert _fix_cjk_spacing("员工密码每 90 天必须更换") == "员工密码每90天必须更换"

    def test_digit_chain_joined(self):
        assert _fix_cjk_spacing("总金额为 3 5 0 元整") == "总金额为350元整"
        assert _fix_cjk_spacing("编号 第 1 2 3 号") == "编号第123号"

    def test_dates(self):
        assert _fix_cjk_spacing("于 2026 年 3 月 15 日发布") == "于2026年3月15日发布"

    def test_english_words_preserved(self):
        assert _fix_cjk_spacing("hello world") == "hello world"
        assert _fix_cjk_spacing("使用 Python 和 Go 开发") == "使用 Python 和 Go 开发"

    def test_ascii_digit_sequence_preserved_without_cjk(self):
        """无中文上下文的数字序列不得合并（如英文文档中的编号）。"""
        assert _fix_cjk_spacing("Chapter 1 2 3 overview") == "Chapter 1 2 3 overview"

    def test_phone_and_version_preserved(self):
        assert _fix_cjk_spacing("热线 400-800-1234。") == "热线400-800-1234。"
        # 中文与英文之间的空格刻意保留（不破坏英文单词），仅数字紧邻中文时合并
        assert _fix_cjk_spacing("版本号 v3.2 支持") == "版本号 v3.2支持"

    def test_decimal_preserved(self):
        assert "1200.5" in _fix_cjk_spacing("金额 1 200.5 元")

    def test_table_pipes_preserved(self):
        assert _fix_cjk_spacing("研发部 | 800 | 500") == "研发部 | 800 | 500"

    def test_cjk_internal_spaces_removed(self):
        assert _fix_cjk_spacing("密码 必 须 每 90 天 更 换") == "密码必须每90天更换"

    def test_mixed_line(self):
        line = "员工密码每 9 0 天必须更换一次，热线 400-800-1234，使用 Python 开发。"
        fixed = _fix_cjk_spacing(line)
        assert "每90天" in fixed
        assert "400-800-1234" in fixed
        assert "Python" in fixed


def _build_pdf(lines: list[str], fontname: str = "china-s") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontname=fontname, fontsize=12)
        y += 24
    data = doc.tobytes()
    doc.close()
    return data


# 中文行用 china-s 字体（真实中文文档场景，验证数字拆分修复）；
# 英文/号码行用标准 helv 字体（真实世界英文 PDF 提取干净，
# china-s 对拉丁字符存在逐字拆分的字体伪影，非本修复的处理范围）。
PDF_LINES_CN = [
    "信息安全管理制度（星辰科技）",
    "员工密码每 90 天必须更换一次，禁止共享账号。",
    "于 2026 年 3 月 15 日发布。",
    "总金额为 3 5 0 元整。",
]
PDF_LINES_EN = ["Version v3.2, hotline 400-800-1234, built with Python."]


class TestPdfRoundtrip:
    def test_parse_pdf_fixes_spacing(self):
        """原始构造 PDF → 提取后数字/日期完整、英文与号码不受影响。"""
        text = parse_document(
            "安全制度.pdf",
            _build_pdf(PDF_LINES_CN) + b"",  # 中文页
        )
        assert "每90天" in text, text
        assert "9 0" not in text
        assert "2026年3月15日" in text, text
        assert "350" in text

    def test_parse_pdf_english_and_numbers_untouched(self):
        """标准字体英文/电话/版本号提取干净，后处理不得破坏。"""
        text = parse_document("release.pdf", _build_pdf(PDF_LINES_EN, fontname="helv"))
        assert "v3.2" in text
        assert "400-800-1234" in text
        assert "Python" in text

    def test_pdf_end_to_end_chunk(self, client, db):
        """端到端：上传 PDF → Chunk 中保存的是修复后的文本。"""
        from app.models.kb import Chunk, Document

        reg = client.post(
            "/api/auth/register",
            json={"company_name": "PDF修复验证企业", "email": "admin@pdf.com", "password": "password123"},
        )
        assert reg.status_code == 200, reg.text
        token = reg.json()["access_token"]
        kb = client.post("/api/kb", json={"name": "PDF库"}, headers={
            "Authorization": f"Bearer {token}"}).json()
        up = client.post(
            f"/api/kb/{kb['id']}/documents",
            files={"file": ("安全制度.pdf", _build_pdf(PDF_LINES_CN), "application/pdf")},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert up.status_code == 201 and up.json()["status"] == "completed", up.text

        doc = db.query(Document).filter(Document.id == up.json()["id"]).one()
        chunks = db.query(Chunk).filter(Chunk.document_id == doc.id).all()
        joined = "\n".join(c.content for c in chunks)
        assert "每90天" in joined, joined
        assert "9 0" not in joined
