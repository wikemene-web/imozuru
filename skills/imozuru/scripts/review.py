#!/usr/bin/env python3
"""渡す前の確かめ（確認役）と、「見つからなかった」の根拠づくり。

digest.py と report.py の照合で分かるのは「引用が原文に在ること」までで、
「文が引用の言うとおりか」（言いすぎ・条件の省略・主語の取り違え）は分からない。
書いた本人は自分の文を読み直しても言いすぎに気づきにくいので、書いていない別のエージェント
（確認役）に、文・引用・前後の原文だけを渡して判定させる（試行の詳細は references/theory.md）。

使い方:
    review.py searchlog <topic_dir>
        queries.jsonl から sources/_search-log.md を作る。1行 = 1検索語・ヒットの題名を全件。
        「探したが見つからなかった」と書く文は、この行を引用して根拠にする（digest.py の照合にそのまま通る）。
    review.py packet <topic_dir> [--out <file>]
        確認役に渡す材料（既定 <topic_dir>/review-packet.json）を作る。
        extracts.json の注記と訳、digest.json の全文について、引用とその前後3行の原文を並べる。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

SEARCH_LOG = "_search-log.md"
PAD = 3


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return rows


def label(h: dict) -> str:
    """ヒット1件の見出し。題が Markdown の断片（「> ## …」）のときは場所が分からないので、サイト名を添える。"""
    title = re.sub(r"\s+", " ", str(h.get("title") or "")).strip()[:60]
    host = urlsplit(str(h.get("url") or "")).hostname or ""
    host = host.removeprefix("www.")
    if not title or title == host or title.startswith((">", "#")):
        return host or title
    return f"{title}〔{host}〕" if host else title


def searchlog(topic: Path) -> int:
    rows = load_jsonl(topic / "queries.jsonl")
    if not rows:
        print(f"{topic / 'queries.jsonl'} に記録が無い", file=sys.stderr)
        return 1
    out = ["# 検索の記録（queries.jsonl から機械で作った。手で直さない）", ""]
    for r in rows:
        hits = r.get("hits") or []
        # 全件を載せる。途中で切ると「挙がらなかった」の根拠にならない（2026-12-08 の確認役の指摘）
        titles = " / ".join(label(h) for h in hits)
        more = ""
        out.append(f"周{r.get('round', '?')} | {r.get('by', '不明')} | {r.get('method', '')} | "
                   f"検索語「{r.get('query', '')}」 | ヒット {len(hits)}件"
                   + (f": {titles}{more}" if hits else ""))
    dst = topic / "sources" / SEARCH_LOG
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(rows)}本の検索語を {dst} に書いた")
    return 0


def packet(topic: Path, out: Path) -> int:
    src = topic / "sources"
    cache: dict[str, list[str]] = {}

    def context(q: dict) -> str:
        f = str(q.get("file") or "")
        p = (src / f).resolve()
        if ".." in Path(f).parts or not p.is_relative_to(src.resolve()) or not p.is_file():
            return ""
        if f not in cache:
            cache[f] = p.read_text(encoding="utf-8", errors="replace").split("\n")
        lines = cache[f]
        line = q.get("line") if type(q.get("line")) is int else 1
        end = q.get("end") if type(q.get("end")) is int else line
        return "\n".join(lines[max(0, line - 1 - PAD):min(len(lines), end + PAD)])[:3000]

    def ev(qs) -> list[dict]:
        return [{"file": q.get("file"), "line": q.get("line"), "quote": q.get("text"), "context": context(q)}
                for q in qs or [] if isinstance(q, dict)]

    items = []
    ex_path = topic / "extracts.json"
    ex = json.loads(ex_path.read_text(encoding="utf-8")) if ex_path.is_file() else {"claims": []}
    for c in ex.get("claims") or []:
        if c.get("note"):
            items.append({"kind": "extract_note", "where": c.get("claim"), "text": c["note"], "evidence": ev(c.get("quotes"))})
        for q in c.get("quotes") or []:
            if q.get("ja"):
                items.append({"kind": "translation", "where": c.get("claim"), "text": q["ja"], "evidence": ev([q])})
    dg_path = topic / "digest.json"
    if dg_path.is_file():
        dg = json.loads(dg_path.read_text(encoding="utf-8"))

        def sents(where: str, arr) -> None:
            for s in arr or []:
                if isinstance(s, dict):
                    items.append({"kind": "digest_sentence", "where": where, "text": s.get("text"), "evidence": ev(s.get("quotes"))})

        for lv, ed in (dg.get("levels") or {}).items():
            sents(f"{lv}/summary", ed.get("summary"))
            for t in ed.get("terms") or []:
                sents(f"{lv}/terms/{t.get('term')}", t.get("sentences"))
            for a in ed.get("answers") or []:
                sents(f"{lv}/answers/{a.get('claim')}", a.get("sentences"))
            for qz in ed.get("quiz") or []:
                sents(f"{lv}/quiz", qz.get("answer"))
        sents("people_places", dg.get("people_places"))
    for i, it in enumerate(items):
        it["id"] = i
    out.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(items)}項目を {out} に書いた")
    return 0


def main() -> int:
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "searchlog":
        return searchlog(Path(a[1]).expanduser())
    if len(a) >= 2 and a[0] == "packet":
        topic = Path(a[1]).expanduser()
        out = Path(a[a.index("--out") + 1]).expanduser() if "--out" in a else topic / "review-packet.json"
        return packet(topic, out)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
