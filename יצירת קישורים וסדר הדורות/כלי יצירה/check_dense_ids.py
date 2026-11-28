"""בודק שמזהי השורות ורשומות ה-TOC במסד האישי צפופים (1..N), עולים, ושאין הפניה תלויה באוויר.
שימוש: python -X utf8 check_dense_ids.py <קובץ.db>   (קוד יציאה 1 אם נמצאה בעיה)
עובד גם על מסד דחוס (line_content במקום line.content): לא נוגע בתוכן."""
import sqlite3
import sys


def check(path):
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    one = lambda sql: db.execute(sql).fetchone()[0]
    problems = []
    for table in ('line', 'tocEntry'):
        n, lo, hi = db.execute(f'SELECT COUNT(*),MIN(id),MAX(id) FROM {table}').fetchone()
        if n and (lo, hi) != (1, n):
            problems.append(f'{table}: המזהים אינם 1..{n} (min={lo}, max={hi})')
    checks = {
        'tocEntry.lineId לשורה שאינה קיימת':
            'SELECT COUNT(*) FROM tocEntry e LEFT JOIN line l ON l.id=e.lineId WHERE l.id IS NULL',
        'tocEntry.parentId לרשומה שאינה קיימת':
            'SELECT COUNT(*) FROM tocEntry e LEFT JOIN tocEntry p ON p.id=e.parentId '
            'WHERE e.parentId IS NOT NULL AND p.id IS NULL',
        'line.tocEntryId לרשומה שאינה קיימת':
            'SELECT COUNT(*) FROM line l LEFT JOIN tocEntry e ON e.id=l.tocEntryId '
            'WHERE l.tocEntryId IS NOT NULL AND e.id IS NULL',
        'line_toc תלוי באוויר':
            'SELECT COUNT(*) FROM line_toc t LEFT JOIN line l ON l.id=t.lineId '
            'LEFT JOIN tocEntry e ON e.id=t.tocEntryId WHERE l.id IS NULL OR e.id IS NULL',
        'line_toc שונה מ-line.tocEntryId':
            'SELECT COUNT(*) FROM line_toc t JOIN line l ON l.id=t.lineId WHERE l.tocEntryId IS NOT t.tocEntryId',
        'ספר שבו המזהים אינם עולים לפי lineIndex ברצף':
            'SELECT COUNT(*) FROM (SELECT bookId FROM line GROUP BY bookId HAVING MIN(id-lineIndex)!=MAX(id-lineIndex))',
        'book.totalLines שונה ממספר השורות':
            'SELECT COUNT(*) FROM book b WHERE b.totalLines != (SELECT COUNT(*) FROM line l WHERE l.bookId=b.id)',
    }
    for label, sql in checks.items():
        c = one(sql)
        if c:
            problems.append(f'{label}: {c}')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='line_content'").fetchone():
        c = one('SELECT COUNT(*) FROM line l LEFT JOIN line_content c ON c.id=l.id WHERE c.id IS NULL')
        if c:
            problems.append(f'שורות בלי line_content: {c}')
        c = one('SELECT COUNT(*) FROM line_content c LEFT JOIN line l ON l.id=c.id WHERE l.id IS NULL')
        if c:
            problems.append(f'line_content בלי שורה: {c}')
    return problems


if __name__ == '__main__':
    probs = check(sys.argv[1])
    print('\n'.join(probs) if probs else 'תקין: מזהים צפופים ועולים, ללא הפניות תלויות')
    sys.exit(1 if probs else 0)
