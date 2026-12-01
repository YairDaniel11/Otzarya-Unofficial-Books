#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""typo_tool.py - בדיקה ותיקון של טעויות כתיב (הקלדה/OCR) בקבצי הספרים.

שרשרת עבודה (כל שלב אפשר להריץ לבד, או `run` להכול עד הסיווג):

  freq        ספירת תדירות כל המילים במאגר                       -> work/freq.pkl
  candidates  מילים נדירות שרחוקות אות אחת ממילה שכיחה מאוד       -> work/candidates.json
              (או --report <csv>: דוח חיצוני בסגנון hapax_ktiv עם העמודות
               book,line_index,word,correction)
  verify      לכל מועמד: חיפוש קטע מקביל במאגר (אותו הקשר, 3 מילים לפחות)
              ובדיקה אם במקבילה מופיעה המילה המתוקנת           -> work/results.json
  report      קובץ אקסל/CSV של המקרים שדורשים בדיקה אנושית      -> work/review.xlsx
  apply       החלת תיקונים (ברירת מחדל: ניסוי יבש; --apply לכתיבה)
  check       בדיקת שלמות מול git: מספר שורות, גודל שינוי, תגיות

סיווג:
  safe            אושר במקבילה, ובנוסף: מחיקת אות כפולה או החלפה באות דומה בצורה
                  (בלי ו/י, שעלולה לפגוע בכתיב ארמי תקין)
  review-confirmed אושר במקבילה אבל אינו מהסוגים הבטוחים
  review-other     במקבילה מופיעה מילה אחרת (ההצעה כנראה שגויה)
  review-none      אין מקבילה
  unlocated        המילה לא אותרה בשורה בדיוק פעם אחת, או שאין מספיק הקשר

הכלי לא מדפיס גוף טקסט (מסנן הרשת חוסם תוכן תורני): הפלט הוא מספרים בלבד.
טקסט נכתב רק לקבצי work (למשל review.xlsx). הכלי לא עושה commit ולא push.

דוגמאות (מתיקיית המאגר):
  python -X utf8 "<כלי>/typo_tool.py" run --books ספרים --work C:\\temp\\typo
  python -X utf8 "<כלי>/typo_tool.py" run --books ספרים --work C:\\temp\\typo --report דוח.csv
  python -X utf8 "<כלי>/typo_tool.py" apply --books ספרים --work C:\\temp\\typo            (ניסוי יבש)
  python -X utf8 "<כלי>/typo_tool.py" apply --books ספרים --work C:\\temp\\typo --apply
  python -X utf8 "<כלי>/typo_tool.py" check --books ספרים                                  (מול HEAD)
  python -X utf8 "<כלי>/typo_tool.py" report --books ספרים --work C:\\temp\\typo
"""
import argparse
import collections
import csv
import difflib
import io
import json
import os
import pickle
import re
import subprocess
import sys
import time
from multiprocessing import Pool

LET = '\u05d0-\u05ea'
HEB = re.compile('[%s]+' % LET)
TAG = re.compile(r'<[^>]*>')
NIK = re.compile('[\u0591-\u05c7]')
# גרש/גרשיים/מרכאות בין שתי אותיות: נבלעים (המילה מאוחדת), כמו בדוחות הבודק
INQ = re.compile('(?<=[%s])[\u05f3\u05f4\'"\u2019\u201d](?=[%s])' % (LET, LET))
GAP = r'(?:<[^>]*>|[^' + LET + r'<\s])*'
FINALS = 'ךםןףץ'
LETTERS = set(chr(c) for c in range(0x05d0, 0x05eb))
PREFIX = set('והלבמכשד')
SIM = {frozenset(p) for p in ['דר', 'הח', 'חת', 'ון', 'סם', 'כב', 'גנ', 'דב', 'ים']}  # בלי ו/י בכוונה


# ---------------------------------------------------------------- כללי
def norm(line):
    return INQ.sub('', NIK.sub('', TAG.sub(' ', line)))


def toks(line):
    return HEB.findall(norm(line))


def book_files(books):
    out = []
    for root, _, fs in os.walk(books):
        for f in fs:
            if f.endswith('.txt') and f != 'סדר.txt':
                out.append(os.path.join(root, f))
    return sorted(out)


def read_lines(path):
    raw = open(path, 'rb').read()
    return raw.decode('utf-8-sig', 'replace').split('\n'), raw.startswith(b'\xef\xbb\xbf')


def write_lines(path, lines, bom):
    data = '\n'.join(lines).encode('utf-8')
    open(path, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + data)


def pattern(word):
    return re.compile('(?<![%s])' % LET + GAP.join(re.escape(c) for c in word) + '(?![%s])' % LET)


def find(line, word):
    return [m.span() for m in pattern(word).finditer(line)]


def rewrite(seg, w, cw):
    """seg = הטקסט שהותאם למילה w (אותיות + פיסוק/תגיות); מחזיר טקסט למילה cw."""
    pos, i = [], 0
    while i < len(seg):
        if seg[i] == '<':
            i = seg.index('>', i) + 1
            continue
        if seg[i] in LETTERS:
            pos.append(i)
        i += 1
    if len(pos) != len(w):
        return None
    ops = [o for o in difflib.SequenceMatcher(None, w, cw, autojunk=False).get_opcodes() if o[0] != 'equal']
    out = list(seg)

    def blank(k):
        s = pos[k]
        e = s + 1
        while e < len(seg) and NIK.match(seg[e]):
            e += 1
        for q in range(s, e):
            out[q] = ''
    for tag, i1, i2, j1, j2 in reversed(ops):
        if tag == 'replace' and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                out[pos[i1 + k]] = cw[j1 + k]
        elif tag == 'replace':
            for k in range(i1, i2):
                blank(k)
            out[pos[i1]] = cw[j1:j2]
        elif tag == 'delete':
            for k in range(i1, i2):
                blank(k)
        elif tag == 'insert':
            if i1 < len(pos):
                out[pos[i1]] = cw[j1:j2] + out[pos[i1]]
            else:
                out.append(cw[j1:j2])
        else:
            return None
    return ''.join(out)


def edit_class(word, corr):
    """double / similar / other"""
    ops = [o for o in difflib.SequenceMatcher(None, word, corr, autojunk=False).get_opcodes() if o[0] != 'equal']
    if len(ops) != 1:
        return 'other'
    t, i1, i2, j1, j2 = ops[0]
    if t == 'delete' and i2 - i1 == 1:
        ch = word[i1]
        if (i1 > 0 and word[i1 - 1] == ch) or (i2 < len(word) and word[i2] == ch):
            return 'double'
    if t == 'replace' and i2 - i1 == 1 and j2 - j1 == 1 and frozenset((word[i1], corr[j1])) in SIM:
        return 'similar'
    return 'other'


def jload(p):
    return json.load(open(p, encoding='utf-8'))


def jsave(p, o):
    json.dump(o, open(p, 'w', encoding='utf-8'), ensure_ascii=False)


# ---------------------------------------------------------------- freq
def _count(p):
    c = collections.Counter()
    try:
        c.update(HEB.findall(norm(open(p, 'rb').read().decode('utf-8-sig', 'replace'))))
    except Exception:
        pass
    return c


def cmd_freq(a):
    os.makedirs(a.work, exist_ok=True)
    pk = os.path.join(a.work, 'freq.pkl')
    if os.path.exists(pk) and not a.refresh:
        print('freq: משתמש בקובץ קיים', pk)
        return pickle.load(open(pk, 'rb'))
    fl = book_files(a.books)
    print('freq: קבצים', len(fl), flush=True)
    tot = collections.Counter()
    with Pool(a.procs) as pool:
        for n, c in enumerate(pool.imap_unordered(_count, fl, chunksize=4)):
            tot.update(c)
            if n % 500 == 0:
                print('  ', n, 'קבצים', len(tot), 'צורות', flush=True)
    pickle.dump(tot, open(pk, 'wb'))
    print('freq: צורות שונות', len(tot))
    return tot


# ---------------------------------------------------------------- candidates
def _locate(args):
    p, wanted = args
    res = []
    try:
        text = open(p, 'rb').read().decode('utf-8-sig', 'replace')
    except Exception:
        return res
    book = os.path.basename(p)[:-4]
    for i, line in enumerate(text.split('\n')):
        for w in set(toks(line)):
            if w in wanted:
                res.append((book, i, w))
    return res


def cmd_candidates(a, tot=None):
    os.makedirs(a.work, exist_ok=True)
    tot = tot or cmd_freq(a)
    cands = []
    if a.report:
        t = open(a.report, 'rb').read().decode('utf-8-sig')
        for k, r in enumerate(csv.DictReader(io.StringIO(t)), 1):
            w, c = r['word'], r['correction']
            cands.append(dict(id='r%d' % k, book=r['book'], line_index=int(r['line_index']), word=w, correction=c,
                              kind='report', wc=tot.get(w, 0), cc=int(r.get('correction_count') or tot.get(c, 0)), src='report'))
        print('candidates: מהדוח', len(cands))
    else:
        common = {w: n for w, n in tot.items() if n >= a.min_corr}
        idx = collections.defaultdict(list)
        for c in common:
            for i in range(len(c)):
                idx[(i, c[:i] + c[i + 1:])].append(c)
        cw = {}
        for w, n in tot.items():
            if n > a.max_count or len(w) < a.min_len:
                continue
            best = None
            for i in range(len(w)):
                d = w[:i] + w[i + 1:]
                if d in common and (best is None or common[d] > best[1]):
                    best = (d, common[d], 'del', i)
                for c in idx.get((i, d), ()):
                    if len(c) == len(w) and c != w and (best is None or common[c] > best[1]):
                        best = (c, common[c], 'sub', i)
            for i in range(len(w) + 1):
                for c in idx.get((i, w), ()):
                    if len(c) == len(w) + 1 and (best is None or common[c] > best[1]):
                        best = (c, common[c], 'ins', i)
            if best and best[1] >= a.ratio * n:
                kind = best[2]
                if kind == 'del' and best[3] == 0 and w[0] in PREFIX:
                    kind = 'prefix'
                cw[w] = (best[0], best[1], kind)
        print('candidates: מילים נדירות עם תיקון', len(cw), flush=True)
        fl = book_files(a.books)
        rows = []
        with Pool(a.procs) as pool:
            for res in pool.imap_unordered(_locate, [(p, cw) for p in fl], chunksize=4):
                rows.extend(res)
        for k, (book, li, w) in enumerate(sorted(set(rows)), 1):
            c, cn, kind = cw[w]
            cands.append(dict(id='s%d' % k, book=book, line_index=li, word=w, correction=c, kind=kind,
                              wc=tot[w], cc=cn, src='scan'))
        print('candidates: מופעים', len(cands))
    if a.exclude:
        t = open(a.exclude, 'rb').read().decode('utf-8-sig')
        ex = {(r['book'], int(r['line_index']), r['word']) for r in csv.DictReader(io.StringIO(t))}
        before = len(cands)
        cands = [c for c in cands if (c['book'], c['line_index'], c['word']) not in ex]
        print('candidates: הוחרגו', before - len(cands))
    print('candidates:', dict(collections.Counter(c['kind'] for c in cands)))
    jsave(os.path.join(a.work, 'candidates.json'), cands)
    return cands


# ---------------------------------------------------------------- verify
_Q = {}
_META = {}


def _init(qpath):
    global _Q, _META
    _Q, _META = pickle.load(open(qpath, 'rb'))


def _scan(p):
    hits = []
    try:
        text = open(p, 'rb').read().decode('utf-8-sig', 'replace')
    except Exception:
        return hits
    book = os.path.basename(p)[:-4]
    for li, line in enumerate(text.split('\n')):
        t = toks(line)
        n = len(t)
        for i in range(n):
            pv = t[i - 1] if i > 0 else None
            nx = t[i + 1] if i + 1 < n else None
            for key in ((pv, nx), (pv, None), (None, nx)):
                ids = _Q.get(key)
                if not ids:
                    continue
                for cid in ids:
                    L, R, cb, cl = _META[cid]
                    sc = 0
                    for k in range(1, len(L) + 1):
                        if i - k >= 0 and t[i - k] == L[-k]:
                            sc += 1
                        else:
                            break
                    for k in range(len(R)):
                        if i + 1 + k < n and t[i + 1 + k] == R[k]:
                            sc += 1
                        else:
                            break
                    if sc >= 3 and not (book == cb and li == cl):
                        hits.append((cid, t[i], sc))
    return hits


def cmd_verify(a, cands=None):
    cands = cands or jload(os.path.join(a.work, 'candidates.json'))
    if a.max_count_filter is not None:
        cands = [c for c in cands if c['wc'] <= a.max_count_filter]
    byb = collections.defaultdict(list)
    for c in cands:
        byb[c['book']].append(c)
    paths = {}
    for p in book_files(a.books):
        paths.setdefault(os.path.basename(p)[:-4], p)
    q, meta, out = {}, {}, {}
    for b, cs in byb.items():
        lines = read_lines(paths[b])[0] if b in paths else None
        for c in cs:
            out[c['id']] = dict(c, status='unlocated')
            if lines is None or c['line_index'] >= len(lines):
                continue
            t = toks(lines[c['line_index']])
            pos = [i for i, x in enumerate(t) if x == c['word']]
            if len(pos) != 1:
                continue
            i = pos[0]
            L, R = t[max(0, i - 3):i], t[i + 1:i + 4]
            if len(L) + len(R) < 3:
                continue
            meta[c['id']] = (L, R, c['book'], c['line_index'])
            q.setdefault((L[-1] if L else None, R[0] if R else None), []).append(c['id'])
    print('verify: מועמדים', len(cands), 'אותרו', len(meta), flush=True)
    qp = os.path.join(a.work, 'q.pkl')
    pickle.dump((q, meta), open(qp, 'wb'))
    hits = collections.defaultdict(list)
    fl = book_files(a.books)
    t0 = time.time()
    with Pool(a.procs, initializer=_init, initargs=(qp,)) as pool:
        for n, res in enumerate(pool.imap_unordered(_scan, fl, chunksize=4)):
            for cid, w, sc in res:
                hits[cid].append((w, sc))
            if n % 500 == 0:
                print('  ', n, 'קבצים', round(time.time() - t0), 'שניות', flush=True)
    for cid in meta:
        r = out[cid]
        ws = collections.Counter(w for w, _ in hits.get(cid, []))
        if r['correction'] in ws:
            r['status'] = 'confirmed'
        elif any(w != r['word'] for w in ws):
            r['status'] = 'other'
        else:
            r['status'] = 'none'
        r['parallel'] = [w for w, _ in ws.most_common(3)]
        k = edit_class(r['word'], r['correction'])
        sim_vy = False
        if k == 'similar':
            ops = [o for o in difflib.SequenceMatcher(None, r['word'], r['correction'], autojunk=False).get_opcodes() if o[0] != 'equal'][0]
            sim_vy = {r['word'][ops[1]], r['correction'][ops[3]]} == {'ו', 'י'}
        r['edit_class'] = k
        r['cls'] = 'safe' if r['status'] == 'confirmed' and k in ('double', 'similar') and not sim_vy else \
            {'confirmed': 'review-confirmed', 'other': 'review-other', 'none': 'review-none'}[r['status']]
    for r in out.values():
        if r['status'] == 'unlocated':
            r['cls'] = 'unlocated'
    res = list(out.values())
    jsave(os.path.join(a.work, 'results.json'), res)
    print('verify:', dict(collections.Counter(r['cls'] for r in res)))
    return res


# ---------------------------------------------------------------- apply
def cmd_apply(a):
    res = jload(os.path.join(a.work, 'results.json'))
    allowed = {'safe'} if a.only == 'safe' else {'safe', 'review-confirmed'}
    sel = [r for r in res if r['cls'] in allowed]
    if a.ids:
        want = set(open(a.ids, encoding='utf-8').read().split())
        sel = [r for r in res if str(r['id']) in want]
    keyc = collections.Counter((r['book'], r['line_index'], r['word']) for r in res)
    paths = {}
    for p in book_files(a.books):
        paths.setdefault(os.path.basename(p)[:-4], p)
    byf = collections.defaultdict(list)
    skipped = collections.Counter()
    for r in sel:
        if keyc[(r['book'], r['line_index'], r['word'])] > 1:
            skipped['הצעות סותרות לאותה מילה'] += 1
            continue
        if r['book'] not in paths:
            skipped['ספר לא נמצא'] += 1
            continue
        byf[paths[r['book']]].append(r)
    done, applied_ids = 0, []
    for p, rs in byf.items():
        lines, bom = read_lines(p)
        n0 = len(lines)
        changed = False
        for r in rs:
            li = r['line_index']
            if li >= len(lines):
                skipped['שורה מחוץ לטווח'] += 1
                continue
            ms = find(lines[li], r['word'])
            if len(ms) != 1:
                skipped['המילה לא נמצאה בדיוק פעם אחת'] += 1
                continue
            s, e = ms[0]
            if '<' in lines[li][s:e] or NIK.search(lines[li][s:e]):
                skipped['תגית/ניקוד בתוך המילה'] += 1
                continue
            new = rewrite(lines[li][s:e], r['word'], r['correction'])
            if new is None:
                skipped['rewrite נכשל'] += 1
                continue
            lines[li] = lines[li][:s] + new + lines[li][e:]
            done += 1
            changed = True
            applied_ids.append(r['id'])
        assert len(lines) == n0
        if changed and a.apply:
            write_lines(p, lines, bom)
    print('apply:', 'נכתב' if a.apply else 'ניסוי יבש (לא נכתב)', '| נבחרו', len(sel), '| ניתנים להחלה', done,
          '| קבצים', len(byf), '|', dict(skipped))
    if a.apply:
        jsave(os.path.join(a.work, 'applied_ids.json'), applied_ids)
        print('apply: הרץ check כדי לאמת, ואז commit ידני (הכלי לא עושה commit/push)')


# ---------------------------------------------------------------- check
def cmd_check(a):
    base = a.base
    root = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True).stdout.decode().strip()
    files = [f for f in subprocess.run(['git', 'diff', '--name-only', '-z', base, '--', a.books], capture_output=True,
                                       cwd=root).stdout.split(b'\0') if f]
    st = collections.Counter()
    for f in files:
        old = subprocess.run(['git', 'show', b'%s:' % base.encode() + f], capture_output=True, cwd=root).stdout
        if old.startswith(b'version https://git-lfs'):
            old = subprocess.run(['git', 'lfs', 'smudge'], input=old, capture_output=True, cwd=root).stdout
            st['lfs'] += 1
        o = old.decode('utf-8-sig', 'replace').replace('\r\n', '\n').split('\n')
        n = open(os.path.join(root, f.decode()), 'rb').read().decode('utf-8-sig', 'replace').replace('\r\n', '\n').split('\n')
        if len(o) != len(n):
            st['שגיאה: מספר שורות שונה'] += 1
            continue
        for x, y in zip(o, n):
            if x == y:
                continue
            st['שורות ששונו'] += 1
            if TAG.findall(x) != TAG.findall(y):
                st['שגיאה: תגיות שונות'] += 1
            ch = sum(max(i2 - i1, j2 - j1) for t, i1, i2, j1, j2 in
                     difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes() if t != 'equal')
            st['מקסימום תווים בשורה'] = max(st['מקסימום תווים בשורה'], ch)
            if ch > a.max_chars:
                st['שגיאה: שינוי גדול מ-%d תווים' % a.max_chars] += 1
    errs = sum(v for k, v in st.items() if k.startswith('שגיאה'))
    print('check: קבצים', len(files), dict(st), '=>', 'תקין' if errs == 0 else 'יש שגיאות')
    return errs


# ---------------------------------------------------------------- report
def cmd_report(a):
    res = jload(os.path.join(a.work, 'results.json'))
    rev = [r for r in res if r['cls'] in ('review-confirmed', 'review-other', 'review-none')]
    order = {'review-confirmed': 0, 'review-other': 1, 'review-none': 2}
    rev.sort(key=lambda r: (order[r['cls']], r['book']))
    if a.limit:
        rev = rev[:a.limit]
    paths = {}
    for p in book_files(a.books):
        paths.setdefault(os.path.basename(p)[:-4], p)
    cache = {}
    hdr = ['id', 'קבוצה', 'ספר', 'שורה', 'הקשר לפני', 'המילה הקיימת', 'ההצעה', 'הקשר אחרי', 'מילה במקבילה', 'החלטה']
    rows = []
    for r in rev:
        p = paths.get(r['book'])
        before = after = ''
        if p:
            if p not in cache:
                cache = {p: read_lines(p)[0]}
            line = cache[p][r['line_index']]
            t = toks(line)
            if r['word'] in t:
                i = t.index(r['word'])
                before, after = ' '.join(t[max(0, i - 4):i]), ' '.join(t[i + 1:i + 5])
        rows.append([r['id'], r['cls'], r['book'], r['line_index'], before, r['word'], r['correction'], after,
                     ', '.join(r.get('parallel', [])), ''])
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment
        wb = Workbook()
        ws = wb.active
        ws.sheet_view.rightToLeft = True
        ws.append(hdr)
        for r in rows:
            ws.append(r)
        for c in ws[1]:
            c.font = Font(bold=True)
        for col, w in zip('ABCDEFGHIJ', (8, 18, 30, 8, 28, 16, 16, 28, 22, 16)):
            ws.column_dimensions[col].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(horizontal='right', vertical='top')
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
        out = os.path.join(a.work, 'review.xlsx')
        wb.save(out)
    except ImportError:
        out = os.path.join(a.work, 'review.csv')
        with open(out, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(hdr)
            w.writerows(rows)
    print('report:', len(rows), 'שורות לבדיקה ->', out)


# ---------------------------------------------------------------- run
def cmd_run(a):
    tot = cmd_freq(a)
    cands = cmd_candidates(a, tot)
    cmd_verify(a, cands)
    cmd_report(a)
    print('run: הושלם. הצעד הבא: apply (ניסוי יבש), אחר כך apply --apply, check, ו-commit ידני.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['freq', 'candidates', 'verify', 'report', 'apply', 'check', 'run'])
    ap.add_argument('--books', default='ספרים', help='תיקיית הספרים (ברירת מחדל: ספרים)')
    ap.add_argument('--work', default=os.path.join(os.environ.get('TEMP', '.'), 'typo_work'), help='תיקיית עבודה')
    ap.add_argument('--procs', type=int, default=max(1, (os.cpu_count() or 4) - 1))
    ap.add_argument('--refresh', action='store_true', help='freq: לחשב מחדש גם אם יש קובץ')
    ap.add_argument('--report', help='candidates: דוח CSV חיצוני (book,line_index,word,correction)')
    ap.add_argument('--exclude', help='candidates: CSV של רשומות להחרגה')
    ap.add_argument('--max-count', type=int, default=1, help='מילה נדירה: מופיעה עד כמה פעמים')
    ap.add_argument('--min-corr', type=int, default=10000, help='שכיחות מינימלית של המילה המתוקנת')
    ap.add_argument('--ratio', type=int, default=1000, help='יחס מינימלי בין שכיחות התיקון לשכיחות המילה')
    ap.add_argument('--min-len', type=int, default=4)
    ap.add_argument('--max-count-filter', type=int, default=None, help='verify: לסנן מועמדים לפי שכיחות המילה')
    ap.add_argument('--only', choices=['safe', 'confirmed'], default='safe', help='apply: מה להחיל')
    ap.add_argument('--ids', help='apply: קובץ טקסט עם מזהי מועמדים להחלה (במקום --only)')
    ap.add_argument('--apply', action='store_true', help='apply: כתיבה בפועל')
    ap.add_argument('--base', default='HEAD', help='check: ההשוואה מול git ref (ברירת מחדל HEAD)')
    ap.add_argument('--max-chars', type=int, default=3, help='check: מקסימום תווים לשינוי בשורה')
    ap.add_argument('--limit', type=int, default=0, help='report: להגביל מספר שורות')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    {'freq': cmd_freq, 'candidates': cmd_candidates, 'verify': cmd_verify, 'report': cmd_report,
     'apply': cmd_apply, 'check': lambda x: sys.exit(1 if cmd_check(x) else 0), 'run': cmd_run}[a.cmd](a)


if __name__ == '__main__':
    main()
