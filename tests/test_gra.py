"""Testy zasad Go i szachów. Odpalanie (z folderu Go):  python -m unittest"""

import unittest

from gra import Gra
from szachy import Partia


def postaw(gra, *ruchy):
    """Stawia kamienie na zmianę (czarne zaczynają). Ruch None = pas."""
    for ruch in ruchy:
        if ruch is None:
            gra.pas()
        else:
            assert gra.klik(*ruch), f"ruch {ruch} powinien być legalny"


class TestGo(unittest.TestCase):
    def test_zbicie(self):
        gra = Gra(9, 6.5)
        # białe na (2,2) otoczone przez czarne
        postaw(gra, (2, 1), (2, 2), (1, 2), (9, 9), (3, 2), (9, 8))
        self.assertTrue(gra.klik(2, 3))
        self.assertEqual(gra.stan()["plansza"][1][1], "empty")

    def test_samobojstwo_niedozwolone(self):
        gra = Gra(9, 6.5)
        postaw(gra, (2, 1), (9, 9), (1, 2), (9, 8), (7, 7))
        # białe nie mogą postawić w (1,1), bo nie mają tam oddechów
        self.assertFalse(gra.klik(1, 1))

    def test_ko(self):
        gra = Gra(9, 6.5)
        # klasyczne ko w okolicy (3,2)/(4,2)
        postaw(gra, (3, 1), (4, 1), (2, 2), (5, 2), (3, 3), (4, 3), (9, 9), (3, 2))
        self.assertTrue(gra.klik(4, 2))           # czarne zbijają białe na (3,2)
        self.assertFalse(gra.klik(3, 2))          # białe nie mogą od razu odbić
        self.assertTrue(gra.klik(9, 1))           # białe grają gdzie indziej
        self.assertTrue(gra.klik(9, 2))           # czarne odpowiadają
        self.assertTrue(gra.klik(3, 2))           # teraz już mogą

    def test_liczenie_i_koniec(self):
        gra = Gra(5, 0.5)
        # czarne murują kolumnę 2, białe kolumnę 4
        postaw(gra, *[r for y in range(1, 6) for r in ((2, y), (4, y))])
        postaw(gra, None, None)
        self.assertEqual(gra.faza, "liczenie")
        gra.akceptuj("czarne")
        gra.akceptuj("biale")
        self.assertEqual(gra.faza, "koniec")
        # czarne: 5 kamieni + 5 pól, białe: 5 + 5 + 0.5 komi
        self.assertEqual(gra.punkty_czarne, 10)
        self.assertEqual(gra.punkty_biale, 10.5)
        self.assertEqual(gra.wygrywa, "biały")

    def test_martwe_kamienie(self):
        gra = Gra(5, 0.5)
        postaw(gra, *[r for y in range(1, 6) for r in ((2, y), (4, y))])
        postaw(gra, (5, 3), None, None)  # samotny czarny kamień na terenie białych
        przed = gra.punkty_biale
        gra.oznacz(5, 3)
        self.assertGreater(gra.punkty_biale, przed)


class TestSzachy(unittest.TestCase):
    def partia(self, minuty=0):
        p = Partia("x", {"id": "a", "nazwa": "ala"}, minuty, 0)
        p.czarny = {"id": "b", "nazwa": "bob"}
        return p

    def test_mat_glupca(self):
        p = self.partia()
        for kolor, ruch in [("biale", "f2f3"), ("czarne", "e7e5"), ("biale", "g2g4"), ("czarne", "d8h4")]:
            self.assertTrue(p.ruch(kolor, ruch))
        self.assertEqual(p.status(), "koniec")
        self.assertEqual(p.wynik, "Mat! Wygrywają czarne")

    def test_zly_ruch_i_nie_twoja_tura(self):
        p = self.partia()
        self.assertFalse(p.ruch("czarne", "e7e5"))
        self.assertFalse(p.ruch("biale", "e2e5"))
        self.assertFalse(p.ruch("biale", "bzdura"))

    def test_remis_za_zgoda(self):
        p = self.partia()
        p.zaproponuj_remis("biale")
        p.zaproponuj_remis("czarne")
        self.assertEqual(p.wynik, "Remis za zgodą graczy")


if __name__ == "__main__":
    unittest.main()
