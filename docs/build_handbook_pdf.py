#!/usr/bin/env python3
"""Build docs/ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.pdf from Markdown using pdflatex."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
MD_PATH = DOCS_DIR / "ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.md"
PDF_PATH = DOCS_DIR / "ATTENDANCE_MANAGER_TECHNICAL_HANDBOOK.pdf"

LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

UNICODE_REPLACEMENTS = {
    "—": "---",
    "–": "--",
    "→": r"$\rightarrow$",
    "≥": r"$\ge$",
    "≤": r"$\le$",
    "“": "``",
    "”": "''",
    "‘": "`",
    "’": "'",
}


def escape_latex(text: str) -> str:
    """Escape plain text for LaTeX outside code spans."""
    out = []
    for ch in text:
        if ch in LATEX_SPECIAL:
            out.append(LATEX_SPECIAL[ch])
        elif ch in UNICODE_REPLACEMENTS:
            out.append(UNICODE_REPLACEMENTS[ch])
        else:
            out.append(ch)
    return "".join(out)


def escape_code(text: str) -> str:
    """Escape text for \\texttt{...} inline code spans."""
    out = []
    for ch in text:
        if ch in LATEX_SPECIAL:
            out.append(LATEX_SPECIAL[ch])
        elif ch in UNICODE_REPLACEMENTS:
            out.append(UNICODE_REPLACEMENTS[ch])
        else:
            out.append(ch)
    return "".join(out)


def render_inline(text: str) -> str:
    """Convert inline Markdown (**bold**, `code`, [label](url)) to LaTeX."""
    # Tokenize inline code first so markdown inside backticks isn't parsed.
    parts = re.split(r"(`[^`]+`)", text)
    rendered: list[str] = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            code_body = escape_code(part[1:-1])
            rendered.append(rf"\texttt{{\small {code_body}}}")
            continue

        # Handle markdown links [label](url)
        pos = 0
        segment_out: list[str] = []
        for match in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", part):
            segment_out.append(_format_emphasis(part[pos : match.start()]))
            label = _format_emphasis(match.group(1))
            url = match.group(2).replace("%", r"\%").replace("#", r"\#")
            segment_out.append(rf"\href{{{url}}}{{{label}}}")
            pos = match.end()
        segment_out.append(_format_emphasis(part[pos:]))
        rendered.append("".join(segment_out))
    return "".join(rendered)


def _format_emphasis(text: str) -> str:
    tokens = re.split(r"(\*\*[^*]+\*\*)", text)
    out: list[str] = []
    for tok in tokens:
        if tok.startswith("**") and tok.endswith("**") and len(tok) >= 4:
            out.append(rf"\textbf{{{escape_latex(tok[2:-2])}}}")
        else:
            out.append(escape_latex(tok))
    return "".join(out)


def is_table_separator(line: str) -> bool:
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")):
        return False
    cells = [c.strip() for c in stripped.strip("|").split("|")]
    return all(bool(re.fullmatch(r":?-{3,}:?", c)) for c in cells)


def parse_table_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def compute_col_widths(num_cols: int) -> list[float]:
    """Return fractional \\textwidth widths summing ~0.92 for clean A4 longtables."""
    if num_cols == 2:
        return [0.28, 0.64]
    if num_cols == 3:
        return [0.18, 0.44, 0.30]
    if num_cols == 4:
        return [0.18, 0.28, 0.20, 0.26]
    w = round(0.92 / max(num_cols, 1), 3)
    return [w] * num_cols


def render_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    header = rows[0]
    body = rows[1:]
    num_cols = len(header)
    widths = compute_col_widths(num_cols)
    col_spec = " ".join(rf"p{{{w:.3f}\textwidth}}" for w in widths)

    lines = [
        r"\begingroup",
        r"\small",
        r"\setlength{\LTleft}{0pt}",
        r"\setlength{\LTright}{0pt}",
        rf"\begin{{longtable}}{{{col_spec}}}",
        r"\toprule",
        " & ".join(rf"\textbf{{{render_inline(c)}}}" for c in header) + r" \\",
        r"\midrule",
        r"\endfirsthead",
        r"\toprule",
        " & ".join(rf"\textbf{{{render_inline(c)}}}" for c in header) + r" \\",
        r"\midrule",
        r"\endhead",
        r"\bottomrule",
        r"\endfoot",
    ]
    for row in body:
        padded = (row + [""] * num_cols)[:num_cols]
        lines.append(" & ".join(render_inline(c) for c in padded) + r" \\")
        lines.append(r"\addlinespace[3pt]")
    lines.extend([r"\end{longtable}", r"\endgroup", ""])
    return "\n".join(lines)


def convert_markdown_to_latex(md_text: str) -> str:
    lines = md_text.splitlines()
    out: list[str] = []

    i = 0
    # Skip top title block (lines before first ---) since we build a dedicated cover page.
    while i < len(lines) and lines[i].strip() != "---":
        i += 1
    if i < len(lines) and lines[i].strip() == "---":
        i += 1

    in_code = False
    code_lang = ""
    code_lines: list[str] = []
    list_stack: list[str] = []  # "itemize" or "enumerate"

    def close_lists(target_depth: int = 0) -> None:
        while len(list_stack) > target_depth:
            env = list_stack.pop()
            out.append(rf"\end{{{env}}}")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Fenced code blocks
        if stripped.startswith("```"):
            if not in_code:
                close_lists()
                in_code = True
                code_lang = stripped[3:].strip()
                code_lines = []
            else:
                in_code = False
                caption = f"Diagram / Source ({escape_latex(code_lang)})" if code_lang else "Listing"
                out.append(rf"\begin{{lstlisting}}[caption={{{caption}}}]")
                out.extend(code_lines)
                out.append(r"\end{lstlisting}")
                out.append("")
            i += 1
            continue

        if in_code:
            code_lines.append(line)
            i += 1
            continue

        # Horizontal rule
        if stripped == "---":
            close_lists()
            out.append(r"\vspace{4pt}\noindent\rule{\textwidth}{0.4pt}\vspace{6pt}")
            i += 1
            continue

        # Tables
        if stripped.startswith("|") and i + 1 < len(lines) and is_table_separator(lines[i + 1]):
            close_lists()
            table_rows = [parse_table_row(line)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_rows.append(parse_table_row(lines[i]))
                i += 1
            out.append(render_table(table_rows))
            continue

        # Headings
        if stripped.startswith("# "):
            close_lists()
            title = render_inline(stripped[2:].strip())
            out.append(rf"\chapter{{{title}}}")
            i += 1
            continue
        if stripped.startswith("## "):
            close_lists()
            title = render_inline(stripped[3:].strip())
            out.append(rf"\section{{{title}}}")
            i += 1
            continue
        if stripped.startswith("### "):
            close_lists()
            title = render_inline(stripped[4:].strip())
            out.append(rf"\subsection{{{title}}}")
            i += 1
            continue

        # Bullet / numbered lists (supports 1-level nesting via 2+ leading spaces)
        bullet_m = re.match(r"^(\s*)-\s+(.*)$", line)
        num_m = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if bullet_m or num_m:
            indent = len((bullet_m or num_m).group(1))
            body = (bullet_m or num_m).group(2).strip()
            env = "itemize" if bullet_m else "enumerate"
            depth = 2 if indent >= 2 else 1

            while len(list_stack) > depth:
                out.append(rf"\end{{{list_stack.pop()}}}")
            if len(list_stack) == depth and list_stack[-1] != env:
                out.append(rf"\end{{{list_stack.pop()}}}")
            while len(list_stack) < depth:
                list_stack.append(env)
                out.append(rf"\begin{{{env}}}")

            out.append(rf"\item {render_inline(body)}")
            i += 1
            continue

        # Blank line
        if not stripped:
            close_lists()
            out.append("")
            i += 1
            continue

        # Normal paragraph
        close_lists()
        out.append(render_inline(stripped))
        i += 1

    close_lists()
    return "\n".join(out)


PREAMBLE = r"""\documentclass[11pt,a4paper]{report}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage[margin=20mm,headheight=14pt]{geometry}
\usepackage{xcolor}
\usepackage{booktabs}
\usepackage{longtable}
\usepackage{array}
\usepackage{fancyhdr}
\usepackage{listings}
\usepackage{titlesec}
\usepackage[hidelinks,bookmarks=true,colorlinks=true,linkcolor=blue!55!black,urlcolor=blue!55!black]{hyperref}

\definecolor{codebg}{HTML}{F6F8FA}
\definecolor{codeframe}{HTML}{D0D7DE}
\definecolor{accent}{HTML}{1D4ED8}

\lstset{
  backgroundcolor=\color{codebg},
  frame=single,
  rulecolor=\color{codeframe},
  basicstyle=\ttfamily\footnotesize,
  breaklines=true,
  breakatwhitespace=false,
  columns=flexible,
  keepspaces=true,
  showstringspaces=false,
  captionpos=b
}

\titleformat{\chapter}[display]
  {\normalfont\Large\bfseries\color{accent}}
  {\chaptername\ \thechapter}{6pt}{\LARGE}
\titlespacing*{\chapter}{0pt}{-10pt}{12pt}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\textcolor{gray}{Attendance Manager \& AttendCrew --- Technical Handover Handbook}}
\fancyhead[R]{\small\textcolor{gray}{v1.0}}
\fancyfoot[L]{\small\textcolor{gray}{Internal Engineering Documentation (No Secrets)}}
\fancyfoot[R]{\small\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\renewcommand{\footrulewidth}{0.4pt}

\setlength{\parindent}{0pt}
\setlength{\parskip}{5pt}

\begin{document}

\begin{titlepage}
\centering
\vspace*{2.5cm}
{\Huge\bfseries\color{accent} Attendance Manager \& AttendCrew\par}
\vspace{0.5cm}
{\Large\bfseries Complete Technical Handover Handbook\par}
\vspace{1.5cm}
\begin{tabular}{ll}
\toprule
\textbf{Project Name} & Attendance Manager (Web Admin Dashboard \& Backend API) \\
\textbf{Mobile Product} & AttendCrew (Android Application) \\
\textbf{Repositories} & \texttt{WasimKaunain/AttendanceManager} \& \texttt{WasimKaunain/AttendCrew} \\
\textbf{Version} & 1.0 \\
\textbf{Date} & 2026-12-12 \\
\textbf{Intended Audience} & Software Engineering, DevOps, QA, and Technical Operations Teams \\
\textbf{Confidentiality} & Internal Engineering Handover --- Contains No Secrets or Credentials \\
\bottomrule
\end{tabular}
\vfill
{\small Generated reproducibly from \texttt{docs/ATTENDANCE\_MANAGER\_TECHNICAL\_HANDBOOK.md}}
\end{titlepage}

\tableofcontents
\clearpage
"""

POSTAMBLE = r"""
\end{document}
"""


def build_pdf() -> None:
    md_text = MD_PATH.read_text(encoding="utf-8")
    body = convert_markdown_to_latex(md_text)
    tex_source = PREAMBLE + body + POSTAMBLE

    with tempfile.TemporaryDirectory(prefix="handbook_pdf_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        tex_file = tmp_path / "handbook.tex"
        tex_file.write_text(tex_source, encoding="utf-8")

        for run_idx in (1, 2):
            result = subprocess.run(
                [
                    "pdflatex",
                    "-interaction=nonstopmode",
                    "-halt-on-error",
                    "-output-directory",
                    str(tmp_path),
                    str(tex_file),
                ],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                tail = "\n".join(result.stdout.splitlines()[-40:])
                raise RuntimeError(f"pdflatex pass {run_idx} failed:\n{tail}\n{result.stderr}")

        built_pdf = tmp_path / "handbook.pdf"
        if not built_pdf.exists():
            raise RuntimeError("pdflatex did not produce handbook.pdf")
        shutil.copy2(built_pdf, PDF_PATH)
        print(f"Generated {PDF_PATH} ({PDF_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    build_pdf()
