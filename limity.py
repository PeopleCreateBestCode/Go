"""Rate limity, dodatkowe requesty od admina i prośby o nie.

Wszystko jest trzymane w pamięci (tak jak gry), więc po restarcie serwera
liczniki, bonusy i prośby się zerują, a limity wracają do DOMYSLNE_LIMITY.

Jak działa limit: dla każdej pary (kto, akcja) pamiętamy czasy ostatnich
użyć. Jeśli w ostatnich `okno` sekundach było już `ile` użyć, to normalny
limit jest wyczerpany. Wtedy, jeśli admin dał temu graczowi dodatkowe
requesty na tę akcję, zużywamy jeden z nich. Jak nie ma, to odmowa (429).
"""

import secrets
import threading
import time
from collections import deque

# akcja -> ustawienia; "opis" widzi gracz i admin
DOMYSLNE_LIMITY = {
    "nowa_gra":    {"ile": 5,   "okno": 3600, "opis": "Tworzenie gier Go"},
    "nowa_partia": {"ile": 5,   "okno": 3600, "opis": "Tworzenie partii szachów"},
    "dolacz":      {"ile": 30,  "okno": 3600, "opis": "Dołączanie do gier"},
    "ruch":        {"ile": 300, "okno": 60,   "opis": "Ruchy i inne akcje w grze"},
    "login":       {"ile": 10,  "okno": 3600, "opis": "Logowanie (liczone na adres IP)"},
    "admin_login": {"ile": 5,   "okno": 900,  "opis": "Próby logowania do panelu admina (na IP)"},
    "prosba":      {"ile": 3,   "okno": 86400, "opis": "Prośby do admina o więcej requestów"},
}

# te limity są liczone na adres IP, nie na gracza
NA_IP = {"login", "admin_login"}

# o te akcje nie można prosić (logowanie jest na IP, a prośba o prośby nie ma sensu)
BEZ_PROSZENIA = NA_IP | {"prosba"}

MAX_PROSBA = 100  # o ile requestów najwyżej można poprosić naraz

blokada = threading.Lock()

limity = {akcja: dict(ust) for akcja, ust in DOMYSLNE_LIMITY.items()}
uzycia = {}     # (kto, akcja) -> deque z czasami użyć
bonusy = {}     # (id gracza, akcja) -> ile dodatkowych requestów zostało
prosby = []     # lista słowników, najnowsze na końcu


def _wyczysc_stare(kolejka, okno, teraz):
    while kolejka and kolejka[0] <= teraz - okno:
        kolejka.popleft()


def sprawdz(kto, akcja, id_gracza=None):
    """Zapisuje użycie akcji. Zwraca None jak wolno, albo słownik z błędem.

    kto       - klucz liczenia (id gracza albo "ip:1.2.3.4")
    id_gracza - czyje bonusy można zużyć (None = bonusów nie ma, np. login)
    """
    with blokada:
        ust = limity[akcja]
        teraz = time.time()

        kolejka = uzycia.setdefault((kto, akcja), deque())
        _wyczysc_stare(kolejka, ust["okno"], teraz)

        if len(kolejka) < ust["ile"]:
            kolejka.append(teraz)
            return None

        klucz_bonusu = (id_gracza, akcja)
        if id_gracza is not None and bonusy.get(klucz_bonusu, 0) > 0:
            bonusy[klucz_bonusu] -= 1
            if bonusy[klucz_bonusu] == 0:
                del bonusy[klucz_bonusu]
            return None

        za_ile = int(kolejka[0] + ust["okno"] - teraz) + 1
        return {
            "blad": f"Limit: {ust['opis']} — max {ust['ile']} na {opis_okna(ust['okno'])}. "
                    f"Spróbuj za {opis_okna(za_ile)}.",
            "limit": akcja,
            "za_ile": za_ile,
            "mozna_prosic": id_gracza is not None and akcja not in BEZ_PROSZENIA,
        }


def wyczysc():
    """Usuwa liczniki, w których nie zostało już żadne świeże użycie (żeby pamięć nie rosła)."""
    with blokada:
        teraz = time.time()
        for klucz in list(uzycia):
            kolejka = uzycia[klucz]
            _wyczysc_stare(kolejka, limity[klucz[1]]["okno"], teraz)
            if not kolejka:
                del uzycia[klucz]


def opis_okna(sekundy):
    if sekundy < 60:
        return f"{sekundy} s"
    if sekundy < 3600:
        return f"{sekundy // 60} min"
    if sekundy < 86400:
        return f"{sekundy // 3600} h"
    return f"{sekundy // 86400} d"


def stan_gracza(id_gracza):
    """Ile gracz zużył / ma jeszcze z każdego limitu (bez loginu, bo to IP)."""
    with blokada:
        teraz = time.time()
        wynik = []
        for akcja, ust in limity.items():
            if akcja in NA_IP:
                continue
            kolejka = uzycia.get((id_gracza, akcja), deque())
            _wyczysc_stare(kolejka, ust["okno"], teraz)
            wynik.append({
                "akcja": akcja,
                "opis": ust["opis"],
                "ile": ust["ile"],
                "okno": opis_okna(ust["okno"]),
                "zuzyte": len(kolejka),
                "bonus": bonusy.get((id_gracza, akcja), 0),
                "mozna_prosic": akcja not in BEZ_PROSZENIA,
            })
        return wynik


def dodaj_bonus(id_gracza, akcja, ile):
    with blokada:
        klucz = (id_gracza, akcja)
        bonusy[klucz] = max(0, bonusy.get(klucz, 0) + ile)
        if bonusy[klucz] == 0:
            del bonusy[klucz]


def bonusy_gracza(id_gracza):
    with blokada:
        return {akcja: ile for (kto, akcja), ile in bonusy.items() if kto == id_gracza}


def ustaw_limit(akcja, ile, okno):
    with blokada:
        limity[akcja]["ile"] = ile
        limity[akcja]["okno"] = okno


def wszystkie_limity():
    with blokada:
        return [{"akcja": a, **u} for a, u in limity.items()]


# ---------- prośby ----------

def ma_czekajaca(id_gracza, akcja):
    return any(p["gracz"] == id_gracza and p["akcja"] == akcja and p["status"] == "czeka" for p in prosby)


def nowa_prosba(id_gracza, nazwa, akcja, ile, powod):
    with blokada:
        if ma_czekajaca(id_gracza, akcja):
            return None, "Masz już czekającą prośbę o tę akcję"

        prosba = {
            "id": secrets.token_urlsafe(6),
            "gracz": id_gracza,
            "nazwa": nazwa,
            "akcja": akcja,
            "ile": ile,
            "powod": powod,
            "status": "czeka",  # czeka / przyznana / odrzucona
            "przyznano": 0,
            "czas": time.time(),
        }
        prosby.append(prosba)

        # żeby lista nie rosła w nieskończoność trzymamy ostatnie 500
        if len(prosby) > 500:
            del prosby[: len(prosby) - 500]

        return dict(prosba), None


def prosby_gracza(id_gracza):
    with blokada:
        return [dict(p) for p in reversed(prosby) if p["gracz"] == id_gracza][:20]


def wszystkie_prosby():
    with blokada:
        return [dict(p) for p in reversed(prosby)]


def rozpatrz(id_prosby, przyznaj, ile=None):
    """Admin przyznaje (ile=None -> tyle, o ile proszono) albo odrzuca prośbę."""
    with blokada:
        prosba = next((p for p in prosby if p["id"] == id_prosby), None)
        if prosba is None:
            return "Nie ma takiej prośby"
        if prosba["status"] != "czeka":
            return "Ta prośba jest już rozpatrzona"

        if przyznaj:
            ile = prosba["ile"] if ile is None else ile
            klucz = (prosba["gracz"], prosba["akcja"])
            bonusy[klucz] = bonusy.get(klucz, 0) + ile
            prosba["status"] = "przyznana"
            prosba["przyznano"] = ile
        else:
            prosba["status"] = "odrzucona"
        return None


def ile_czeka():
    with blokada:
        return sum(1 for p in prosby if p["status"] == "czeka")
