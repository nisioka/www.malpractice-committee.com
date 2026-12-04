#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""トップ + ページ送り（page/N）の一覧を再生成する（非破壊シフト方式）。

背景:
  既存サイトのページ送りは page/11・page/12 が欠落した既存バグを持つ。番号を振り直すと
  全記事URLが変わり SEO を壊すため、**ページ番号体系と各ページのページ送りnavには触れず**、
  「各ページのカード列を1件ずつ後ろへずらす」だけの非破壊更新にする。

方針:
  掲載順は公開済みページの実体を正とする。存在するページ番号を昇順に並べ
  ([1,2..10,13..30] のように欠番はそのまま)、各ページからカードを順に集約 → 新規カードを
  先頭に差し込み → 公開日時の新しい順に並べ直す → 10件ずつ再チャンク → 各ページの
  prefix / pagination(suffix) は元のまま、カード列だけ差し替えて書き戻す。

  並べ直しは安定ソートなので、公開日時が同じカードは今の掲載順のまま。新規カードは
  入力JSONの並びに関わらず公開日時の新しい順に入る（同時刻は post_id の大きい順）。

  入力の記事と同じ post_id のカードが一覧に既にあれば、足さずにそのカードを入力から
  作り直したものに置き換える。同じ `_generated.json` で2回実行しても（記事を直して
  手順を掛け直したときなど）、カードは二重にならない。

  回帰テスト: 新規0件なら全ページがバイト単位で元に戻る（--check）。

  地図の読み込み: WordPress 時代の病院記事のカードには地図（simple-map プラグインの
  `class="simplemap"`）入りのものがあり、地図はページ末尾の Google Maps と simple-map の
  読み込みで描かれる。カードだけ別のページへ送ると、送り先に読み込みが無く地図が出ない。
  そこでカード列を差し替えた後、地図入りのカードがあるページには読み込みを入れ、無い
  ページからは外す（読み込みの行は今ある一覧ページから取るので、キーをここに書かない）。

使い方:
  python3 _automation/rebuild_listings.py [new_articles.json] [--check]
"""
import datetime
import json
import pathlib
import re
import sys

import sitelib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PER_PAGE = 10

WRAP_RE = re.compile(r'(<div class="post-loop-wrap">)(.*?)(</div><!-- /post-loop-wrap -->)', re.S)
CARD_START_RE = re.compile(r'<article id="post-\d+"')
ARTICLE_TAG_RE = re.compile(r'<article\b|</article>')
CLASS_RE = re.compile(r'(<article id="post-\d+" class="[^"]*)"')
CARD_DATE_RE = re.compile(r'itemprop="datePublished" datetime="([^"]+)"')


CARD_ID_RE = re.compile(r'<article id="post-(\d+)"')

MAP_CARD = 'class="simplemap"'
MAP_SCRIPTS_RE = re.compile(
    r'\n<script type="text/javascript" src="[^"]*" id="google-maps-api-js"></script>'
    r'\n<script type="text/javascript" src="[^"]*/simple-map\.min\.js[^"]*" id="simplemap-js"></script>')
# 地図の読み込みを入れる位置（この行の直後。無ければ </body> の直前）
MAP_ANCHOR_RE = re.compile(r'<script type="text/javascript" src="[^"]*" id="amazonjs-js"></script>')


def sync_map_scripts(html: str, body: str, scripts: str) -> str:
    """カード列 body に地図があればページ末尾 html に地図の読み込みを入れ、無ければ外す。"""
    has = MAP_SCRIPTS_RE.search(html)
    if MAP_CARD in body:
        if has:
            return html
        m = MAP_ANCHOR_RE.search(html)
        if m:
            return html[:m.end()] + scripts + html[m.end():]
        i = html.rindex("</body>")
        return html[:i] + scripts.lstrip("\n") + "\n" + html[i:]
    return MAP_SCRIPTS_RE.sub("", html, count=1) if has else html


def card_post_id(card: str) -> int:
    return int(CARD_ID_RE.match(card).group(1))


def card_time(card: str) -> datetime.datetime:
    """カード見出しの公開日時。"""
    m = CARD_DATE_RE.search(card)
    if not m:
        raise SystemExit(f"カードに公開日時が無い: {card[:80]}")
    return datetime.datetime.fromisoformat(m.group(1))


def find_cards(inner: str):
    """カード境界を検出する。

    一部の記事（例: post-1042）は本文中に入れ子の <article class="module...">
    （引用埋め込み等、id無し）を含む。単純な非貪欲正規表現 `.*?</article>` だと
    その内側の </article> で止まってしまい、カード末尾の共有ボタン等が
    カード外へ漏れる。ここでは <article>/</article> のネスト深さを数えて、
    深さが0に戻った位置を真のカード終端とする。
    """
    spans = []
    pos = 0
    while True:
        m = CARD_START_RE.search(inner, pos)
        if not m:
            break
        start = m.start()
        depth = 0
        end = None
        for tag in ARTICLE_TAG_RE.finditer(inner, start):
            if tag.group(0) == "</article>":
                depth -= 1
                if depth == 0:
                    end = tag.end()
                    break
            else:
                depth += 1
        if end is None:
            raise SystemExit(f"カード終端が見つからない: {m.group(0)}")
        spans.append((start, end, inner[start:end]))
        pos = end
    return spans


def page_path(n: int) -> pathlib.Path:
    return ROOT / "index.html" if n == 1 else ROOT / "page" / str(n) / "index.html"


def existing_pages():
    nums = [1]
    for d in (ROOT / "page").iterdir():
        if d.is_dir() and d.name.isdigit() and (d / "index.html").is_file():
            nums.append(int(d.name))
    return sorted(set(nums))


def split_wrap(html: str):
    """post-loop-wrap を分解。

    gaps[i] = カード間の文字列（gaps[0]=先頭カード前, gaps[len(cards)]=末尾カード後=pagination等）。
    カード間に固定モジュール（module--share等）が挟まる場合も gaps に保持され、位置ごとに復元される。
    """
    m = WRAP_RE.search(html)
    if not m:
        raise SystemExit("post-loop-wrap が見つからない")
    inner = m.group(2)
    spans = find_cards(inner)
    cards = [s[2] for s in spans]
    gaps = [inner[:spans[0][0]]]  # prefix
    for a, b in zip(spans, spans[1:]):
        gaps.append(inner[a[1]:b[0]])
    gaps.append(inner[spans[-1][1]:])  # suffix
    # 標準セパレータ = 最頻の中間ギャップ
    mids = gaps[1:-1]
    sep = max(set(mids), key=mids.count) if mids else "\n\n        "
    # 標準と異なる中間ギャップ（＝固定モジュール等）を序数付きで保持
    specials = {i: g for i, g in enumerate(gaps) if 0 < i < len(gaps) - 1 and g != sep}
    return {
        "before": html[:m.start()], "open": m.group(1), "prefix": gaps[0], "cards": cards,
        "sep": sep, "specials": specials, "suffix": gaps[-1], "close": m.group(3),
        "after": html[m.end():],
    }


def join_cards(cards, sep, prefix, specials, suffix):
    out = [prefix]
    for i, c in enumerate(cards):
        if i > 0:
            out.append(specials.get(i, sep))
        out.append(c)
    out.append(suffix)
    return "".join(out)


def strip_firstpost(card: str) -> str:
    return card.replace(' firstpost"', '"', 1)


def add_firstpost(card: str) -> str:
    return CLASS_RE.sub(r'\1 firstpost"', card, count=1)


def main(argv):
    check = "--check" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    new_data = []
    if not check:
        # 引数優先、無ければ generate_article の引き継ぎファイルを既定で使う
        src = pathlib.Path(args[0]) if args else (ROOT / "_automation" / "_generated.json")
        if src.is_file():
            new_data = json.loads(src.read_text(encoding="utf-8"))
            if isinstance(new_data, dict):
                new_data = [new_data]

    pages = existing_pages()
    parts = {n: split_wrap(page_path(n).read_text(encoding="utf-8")) for n in pages}

    # 全カードを掲載順に集約
    all_cards = []
    for n in pages:
        all_cards.extend(parts[n]["cards"])

    # 新規カード（先頭へ）+ 既存(firstpost除去) → 公開日時の新しい順。先頭のみ firstpost 付与。
    # 一覧に同じ post_id のカードが既にある記事（同じ入力での再実行）は、
    # 足さずにそのカードを置き換える。二重に載せない。
    new_data = sorted(new_data, key=lambda a: a["post_id"], reverse=True)
    # カードの文字列は <article から始める（字下げはカード間の区切りが持つ）。
    built = {a["post_id"]: sitelib.build_list_card(a, first=False).lstrip() for a in new_data}
    existing = [strip_firstpost(c) for c in all_cards]
    replaced = 0
    for i, c in enumerate(existing):
        pid = card_post_id(c)
        if pid in built:
            existing[i] = built.pop(pid)
            replaced += 1
    new_cards = [built[a["post_id"]] for a in new_data if a["post_id"] in built]
    ordered = new_cards + existing
    ordered.sort(key=card_time, reverse=True)
    if ordered:
        ordered[0] = add_firstpost(ordered[0])

    # 既存ページ数ぶんの10件チャンクに割り当て（末尾ページのみ 10件超過を許容）
    total = len(ordered)
    n_pages = len(pages)
    chunks = [ordered[i * PER_PAGE:(i + 1) * PER_PAGE] for i in range(n_pages)]
    overflow = ordered[n_pages * PER_PAGE:]
    if overflow:
        # ページ数を増やさない方針: あふれ分は最終ページに載せる（nav不変を維持）
        chunks[-1].extend(overflow)

    # 地図の読み込みの行（今ある一覧ページのどれかから取る）
    map_scripts = next((m.group(0) for m in (MAP_SCRIPTS_RE.search(parts[n]["after"]) for n in pages) if m), None)

    bodies = [join_cards(chunks[i], parts[n]["sep"], parts[n]["prefix"], parts[n]["specials"],
                         parts[n]["suffix"]) for i, n in enumerate(pages)]
    if map_scripts is None:
        # 1ページも書き込む前に止める（途中まで書くと一覧が食い違う）
        bad = [n for n, body in zip(pages, bodies) if MAP_CARD in body]
        if bad:
            raise SystemExit(f"地図入りのカードがあるが、地図の読み込みの行がどの一覧ページにも無い: page {bad}")

    mismatches = 0
    for i, n in enumerate(pages):
        p = parts[n]
        body = bodies[i]
        after = p["after"]
        if map_scripts is not None:
            after = sync_map_scripts(after, body, map_scripts)
        new_html = p["before"] + p["open"] + body + p["close"] + after
        path = page_path(n)
        if check:
            if new_html != path.read_text(encoding="utf-8"):
                mismatches += 1
                _first_diff(path, path.read_text(encoding="utf-8"), new_html)
        else:
            path.write_text(new_html, encoding="utf-8")

    if check:
        print("CHECK:", "OK 全ページ既存とバイト一致" if mismatches == 0 else f"NG {mismatches}ページ差分")
        return 1 if mismatches else 0
    print(f"再生成: {n_pages}ページ / 全{total}カード（新規{len(new_cards)}件は公開日時の位置に追加、"
          f"置き換え{replaced}件）")
    return 0


def _first_diff(path, a, b):
    for i, (ca, cb) in enumerate(zip(a, b)):
        if ca != cb:
            print(f"  差分 {path.relative_to(ROOT)} @ {i}: 既存{a[max(0,i-30):i+30]!r} / 生成{b[max(0,i-30):i+30]!r}")
            return
    if len(a) != len(b):
        print(f"  長さ差 {path.relative_to(ROOT)}: {len(a)} vs {len(b)}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
