"""Testy API: logowanie, limity, prośby, panel admina, wychodzenie z gry.

Odpalanie (z folderu Go):  python -m unittest
"""

import os
import threading
import time
import unittest

os.environ["ADMIN_HASLO"] = "tajne"

import app as A  # noqa: E402  (najpierw musi być ustawione hasło)
import limity  # noqa: E402


class TestApi(unittest.TestCase):
    def setUp(self):
        # każdy test zaczyna od pustego serwera
        for slownik in (A.pokoje, A.partie, A.obecni, A.usuniete, A.uzytkownicy, limity.uzycia, limity.bonusy):
            slownik.clear()
        A.zablokowani.clear()
        A.zablokowane_ip.clear()
        limity.prosby.clear()
        for akcja, ust in limity.DOMYSLNE_LIMITY.items():
            limity.limity[akcja] = dict(ust)

    def gracz(self, nazwa):
        c = A.app.test_client()
        self.assertEqual(c.post("/api/login", json={"nazwa": nazwa}).status_code, 200)
        return c

    def admin(self):
        c = A.app.test_client()
        self.assertEqual(c.post("/api/admin/login", json={"haslo": "tajne"}).status_code, 200)
        return c

    # ---------- logowanie ----------

    def test_login(self):
        c = A.app.test_client()
        self.assertEqual(c.get("/api/ja").status_code, 401)
        self.assertEqual(c.post("/api/login", json={"nazwa": "  "}).status_code, 400)
        self.assertEqual(c.post("/api/login", json={"nazwa": "x" * 21}).status_code, 400)
        self.assertEqual(c.post("/api/login", json={"nazwa": "ala"}).status_code, 200)
        self.assertEqual(c.get("/api/ja").json["nazwa"], "ala")

    def test_limit_logowania_na_ip(self):
        c = A.app.test_client()
        kody = [c.post("/api/login", json={"nazwa": "x"}).status_code for _ in range(11)]
        self.assertEqual(kody[:10], [200] * 10)
        self.assertEqual(kody[10], 429)

    # ---------- limity i prośby ----------

    def test_max_czekajacych_gier(self):
        a = self.gracz("ala")
        for _ in range(A.MAX_CZEKAJACYCH):
            self.assertEqual(a.post("/api/szachy", json={}).status_code, 200)
        self.assertEqual(a.post("/api/gry").status_code, 409)

    def test_limit_prosba_i_bonus(self):
        a = self.gracz("ala")
        limity.limity["nowa_partia"]["ile"] = 1

        self.assertEqual(a.post("/api/szachy", json={}).status_code, 200)
        A.partie.clear()
        r = a.post("/api/szachy", json={})
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.json["mozna_prosic"])

        self.assertEqual(a.post("/api/prosby", json={"akcja": "nowa_partia", "ile": 1}).status_code, 200)
        self.assertEqual(a.post("/api/prosby", json={"akcja": "nowa_partia", "ile": 1}).status_code, 409)
        self.assertEqual(a.post("/api/prosby", json={"akcja": "login", "ile": 1}).status_code, 400)

        adm = self.admin()
        id_prosby = adm.get("/api/admin/panel").json["prosby"][0]["id"]
        self.assertEqual(adm.post(f"/api/admin/prosby/{id_prosby}", json={"decyzja": "przyznaj"}).status_code, 200)

        self.assertEqual(a.post("/api/szachy", json={}).status_code, 200)  # zużywa bonus
        A.partie.clear()
        self.assertEqual(a.post("/api/szachy", json={}).status_code, 429)

    # ---------- admin ----------

    def test_admin_haslo_i_dostep(self):
        c = A.app.test_client()
        self.assertEqual(c.get("/api/admin/panel").status_code, 401)
        self.assertEqual(c.post("/api/admin/login", json={"haslo": "zle"}).status_code, 403)
        self.assertEqual(self.admin().get("/api/admin/panel").status_code, 200)

    def test_blokada(self):
        a = self.gracz("ala")
        adm = self.admin()
        id_gracza = adm.get("/api/admin/panel").json["gracze"][0]["id"]
        adm.post("/api/admin/blokuj", json={"gracz": id_gracza})
        self.assertEqual(a.get("/api/gry").status_code, 403)
        adm.post("/api/admin/blokuj", json={"gracz": id_gracza, "blokuj": False})
        self.assertEqual(a.get("/api/gry").status_code, 200)

    # ---------- bezpieczeństwo ----------

    def test_csrf_z_obcej_strony(self):
        a = self.gracz("ala")
        r = a.post("/api/szachy", json={}, headers={"Origin": "https://zla-strona.pl"})
        self.assertEqual(r.status_code, 403)
        r = a.post("/api/szachy", json={}, headers={"Origin": "http://localhost"})
        self.assertEqual(r.status_code, 200)

    def test_bledy_api_to_json(self):
        c = A.app.test_client()
        r = c.get("/api/nie-ma-mnie")
        self.assertEqual(r.status_code, 404)
        self.assertIn("blad", r.json)
        r = c.get("/api/login")  # tylko POST
        self.assertEqual(r.status_code, 405)
        self.assertIn("blad", r.json)

    # ---------- gra Go przez API ----------

    def test_go_long_poll_widzi_ruch_przeciwnika(self):
        a, b = self.gracz("ala"), self.gracz("bob")
        gid = a.post("/api/gry").json["id"]
        b.post(f"/api/gry/{gid}/dolacz")
        wersja = b.get(f"/api/gry/{gid}?wersja=-1").json["wersja"]

        wynik = {}
        t = threading.Thread(target=lambda: wynik.update(r=b.get(f"/api/gry/{gid}?wersja={wersja}")))
        start = time.time()
        t.start()
        time.sleep(0.3)
        self.assertTrue(a.post(f"/api/gry/{gid}/ruch", json={"x": 3, "y": 3}).json["legalny"])
        t.join()

        self.assertLess(time.time() - start, 5)  # nie czekał 25 s
        self.assertEqual(wynik["r"].json["plansza"][2][2], "black")

    # ---------- wychodzenie ----------

    def test_wyjscie_usuwa_gre(self):
        a, b = self.gracz("ala"), self.gracz("bob")
        gid = a.post("/api/szachy", json={}).json["id"]
        b.post(f"/api/szachy/{gid}/dolacz")
        b.post(f"/api/szachy/{gid}/wyjdz", json={"od_razu": True})
        r = a.get(f"/api/szachy/{gid}?wersja=-1")
        self.assertEqual(r.status_code, 410)
        self.assertIn("bob", r.json["blad"])

    def test_widz_nie_usuwa_gry(self):
        a, w = self.gracz("ala"), self.gracz("widz")
        gid = a.post("/api/gry").json["id"]
        w.post(f"/api/gry/{gid}/wyjdz", json={"od_razu": True})
        self.assertIn(gid, A.pokoje)


if __name__ == "__main__":
    unittest.main()
