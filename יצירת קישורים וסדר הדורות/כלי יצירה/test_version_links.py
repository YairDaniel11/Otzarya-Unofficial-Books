# -*- coding: utf-8 -*-
"""בדיקות להמרת גרסאות.csv לטבלה book_version_link ב-build_personal_db."""
import unittest

from build_personal_db import version_link_rows

LIB = 'otzarya-unofficial-books'
IDS = {'בראשית (כתאב אלתאג\')': 7, 'בן סירא - נוסח א': 1, 'תולדות בן סירא, נוסח א': 2}


def row(**kw):
    base = {'ראשי': '', 'גרסה': '', 'שם': '', 'הערות': '', 'עדיפות': '', 'מקור_ראשי': '', 'קטגוריית_ראשי': ''}
    base.update(kw)
    return base


class VersionLinks(unittest.TestCase):
    def test_official_primary(self):
        rows, sk = version_link_rows([row(ראשי='בראשית', גרסה="בראשית (כתאב אלתאג')", מקור_ראשי='רשמי',
                                          קטגוריית_ראשי='תנ״ך/תורה', שם='כתאב אלתאג', עדיפות='2')], IDS, LIB)
        self.assertEqual(rows, [(7, 'official', 'בראשית', 'תנ״ך/תורה', 'כתאב אלתאג', None, 2.0)])
        self.assertEqual(sk, {})

    def test_primary_inside_this_db(self):
        rows, _ = version_link_rows([row(ראשי='בן סירא - נוסח א', גרסה='תולדות בן סירא, נוסח א')], IDS, LIB)
        self.assertEqual(rows, [(2, 'db:' + LIB, 'בן סירא - נוסח א', None, None, None, None)])

    def test_skips(self):
        rows, sk = version_link_rows([
            row(ראשי='בראשית', גרסה='ספר שלא במסד', מקור_ראשי='רשמי'),
            row(ראשי='ספר שלא במסד', גרסה='בן סירא - נוסח א'),
            row(ראשי='', גרסה='בן סירא - נוסח א'),
        ], IDS, LIB)
        self.assertEqual(rows, [])
        self.assertEqual(sk, {'version_not_in_db': 1, 'primary_not_in_db': 1, 'empty': 1})

    def test_official_missing_is_counted_but_written(self):
        rows, sk = version_link_rows([row(ראשי='אין כזה', גרסה='בן סירא - נוסח א', מקור_ראשי='רשמי')], IDS, LIB,
                                     official_has=lambda t: False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(sk, {'primary_missing': 1})


if __name__ == '__main__':
    unittest.main()
