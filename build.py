#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
扫描总览 Markdown 文件中的本地 .md 链接，按出现顺序自动拼接，
并将跨文件链接自动替换为文件内锚点导航（缺失文件仅告警、不报错中止）。
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

# ==================== 默认配置 ====================
DEFAULT_ENTRY = "亲族与共约4.1.md"   # 默认总览入口文件
DEFAULT_TARGET = "亲族与共约.md"     # 默认输出合并文件
SECTION_SEP = "\n\n---\n\n"         # 拼接章节之间的分隔符（不想加分割线可改为 "\n\n"）
# =================================================

OPEN_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}\s+(?P<title>.+?)\s*$")
# 匹配普通 Markdown 链接（排除 ![图片](...)，兼容同行多链接与带括号的文件名）
LINK_RE = re.compile(
    r"(?<!!)\[(?P<text>(?:[^\[\]]|\[[^\[\]]*\])+)\]"
    r"\((?P<target><[^>]+>|(?:[^()\s]|\([^()\s]*\))+)(?P<title>\s+[\"'][^\"']*[\"'])?\)"
)
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")


class GfmSlugger:
    """按 VS Code / GitHub / Typora 通用的 GFM 规则生成标题锚点，并自动处理重名冲突。"""

    def __init__(self) -> None:
        self._used: set[str] = set()

    @staticmethod
    def base_slug(heading_text: str) -> str:
        text = re.sub(r"\s+#+\s*$", "", heading_text.strip())
        text = re.sub(r"`([^`]*)`", r"\1", text)
        text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"(\*{1,3}|~{2})", "", text)
        text = text.strip().lower()

        chars: list[str] = []
        for ch in text:
            if ch in ("-", "_"):
                chars.append(ch)
            elif ch.isspace():
                chars.append("-")
            else:
                cat = unicodedata.category(ch)
                # 保留中日韩与拉丁字母(L*)、数字(Nd/Nl)及组合符号(M*)，剔除标点
                if cat.startswith(("L", "M")) or cat in ("Nd", "Nl"):
                    chars.append(ch)
        return "".join(chars) or "section"

    def register(self, heading_text: str) -> str:
        base = self.base_slug(heading_text)
        candidate = base
        idx = 1
        while candidate in self._used:
            candidate = f"{base}-{idx}"
            idx += 1
        self._used.add(candidate)
        return candidate


@dataclass
class DocSection:
    path: Path
    content: str
    top_anchor: str = ""
    sub_anchors: dict[str, str] = field(default_factory=dict)


def map_non_code_lines(text: str, transform) -> str:
    """仅对围栏代码块（``` / ~~~）以外的行执行扫描或替换。"""
    out: list[str] = []
    fence_char = ""
    fence_len = 0

    for line in text.splitlines(keepends=True):
        if not fence_char:
            m = OPEN_FENCE_RE.match(line)
            if m:
                fence = m.group(1)
                fence_char, fence_len = fence[0], len(fence)
                out.append(line)
            else:
                out.append(transform(line))
        else:
            stripped = line.lstrip(" ")
            if (
                len(line) - len(stripped) <= 3
                and stripped.startswith(fence_char * fence_len)
                and stripped.rstrip("\r\n").strip(fence_char) == ""
            ):
                fence_char, fence_len = "", 0
            out.append(line)
    return "".join(out)


def parse_md_link(raw_target: str, current_dir: Path) -> tuple[Path, str] | None:
    """解析本地 .md 链接，返回 (目标绝对路径, #子锚点)；非本地 .md 返回 None。"""
    target = raw_target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()

    if not target or target.startswith("#") or SCHEME_RE.match(target):
        return None

    path_part, _, frag_part = target.partition("#")
    path_part = unquote(path_part)
    frag_part = unquote(frag_part)

    if not path_part.lower().endswith(".md"):
        return None

    resolved = (current_dir / path_part).resolve()
    return resolved, frag_part


def register_headings(section: DocSection, slugger: GfmSlugger) -> None:
    """扫描单篇文档的标题，生成全文唯一的页内锚点；若全文无标题则自动插入 HTML 锚点兜底。"""
    def scan_line(line: str) -> str:
        m = HEADING_RE.match(line)
        if m:
            raw_title = m.group("title")
            actual_slug = slugger.register(raw_title)
            base = GfmSlugger.base_slug(raw_title)
            section.sub_anchors.setdefault(base, actual_slug)
            if not section.top_anchor:
                section.top_anchor = actual_slug
        return line

    map_non_code_lines(section.content, scan_line)

    if not section.top_anchor:
        fallback = slugger.register(section.path.stem)
        section.top_anchor = fallback
        section.content = f'<a id="{fallback}"></a>\n\n' + section.content


def rewrite_links(
    section: DocSection,
    sections_by_path: dict[Path, DocSection],
) -> tuple[str, int]:
    """将指向已收录 .md 文件的链接替换为 #页内锚点。"""
    replaced_count = 0
    cur_dir = section.path.parent

    def replace_in_line(line: str) -> str:
        nonlocal replaced_count

        def _sub(match: re.Match[str]) -> str:
            nonlocal replaced_count
            parsed = parse_md_link(match.group("target"), cur_dir)
            if parsed is None:
                return match.group(0)

            target_path, frag = parsed
            target_sec = sections_by_path.get(target_path)
            if target_sec is None:
                # 目标文件缺失（未收录），保持原样不动
                return match.group(0)

            if frag:
                frag_base = GfmSlugger.base_slug(frag)
                anchor = target_sec.sub_anchors.get(frag_base, frag_base)
            else:
                anchor = target_sec.top_anchor

            replaced_count += 1
            title_attr = match.group("title") or ""
            return f"[{match.group('text')}](#{anchor}{title_attr})"

        return LINK_RE.sub(_sub, line)

    new_text = map_non_code_lines(section.content, replace_in_line)
    return new_text, replaced_count


def format_rel(path: Path, base_dir: Path) -> str:
    try:
        return path.relative_to(base_dir).as_posix()
    except ValueError:
        return str(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="按总览文件链接自动拼接 Markdown 并生成页内导航")
    parser.add_argument("entry", nargs="?", default=DEFAULT_ENTRY, help="总览入口 Markdown 文件")
    parser.add_argument("-o", "--output", default=DEFAULT_TARGET, help="合并输出文件名")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    entry_path = (base_dir / args.entry).resolve()
    target_path = (base_dir / args.output).resolve()

    if not entry_path.is_file():
        print(f"[错误] 找不到总览入口文件：{entry_path}", file=sys.stderr)
        return 1

    entry_text = entry_path.read_text(encoding="utf-8-sig").rstrip() + "\n"
    entry_sec = DocSection(path=entry_path, content=entry_text)

    # 1. 扫描总览文件中的本地 .md 链接（按首次出现顺序去重）
    ordered_paths: list[Path] = []
    seen_paths: set[Path] = {entry_path, target_path}
    missing_paths: list[Path] = []
    seen_missing: set[Path] = set()

    def collect_links(line: str) -> str:
        for match in LINK_RE.finditer(line):
            parsed = parse_md_link(match.group("target"), entry_path.parent)
            if parsed is None:
                continue
            target_md, _ = parsed
            if target_md in seen_paths or target_md in seen_missing:
                continue
            if target_md.is_file():
                seen_paths.add(target_md)
                ordered_paths.append(target_md)
            else:
                seen_missing.add(target_md)
                missing_paths.append(target_md)
        return line

    map_non_code_lines(entry_sec.content, collect_links)

    # 2. 读取所有存在的子文件并注册全文标题锚点
    slugger = GfmSlugger()
    register_headings(entry_sec, slugger)

    all_sections: list[DocSection] = [entry_sec]
    for md_path in ordered_paths:
        content = md_path.read_text(encoding="utf-8-sig").rstrip() + "\n"
        sec = DocSection(path=md_path, content=content)
        register_headings(sec, slugger)
        all_sections.append(sec)

    sections_by_path = {sec.path: sec for sec in all_sections}

    # 3. 将总览及各子文件中的跨文件 .md 链接统一替换为 #页内锚点
    final_parts: list[str] = []
    total_rewritten = 0
    for sec in all_sections:
        rewritten_text, count = rewrite_links(sec, sections_by_path)
        total_rewritten += count
        final_parts.append(rewritten_text.rstrip())

    # 4. 写出合并后的文件
    merged = SECTION_SEP.join(final_parts) + "\n"
    target_path.write_text(merged, encoding="utf-8")

    # 5. 输出统计与缺失警告（不报错中止）
    if missing_paths:
        print(f"[警告] 以下 {len(missing_paths)} 个链接文件尚未找到，已自动跳过：", file=sys.stderr)
        for m in missing_paths:
            print(f"  - {format_rel(m, base_dir)}", file=sys.stderr)

    print(
        f"已生成：{target_path}\n"
        f"共拼接 {len(all_sections)} 个文件（含总览），"
        f"转换页内导航链接 {total_rewritten} 处，总计 {len(merged)} 字符。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
