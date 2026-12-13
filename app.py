import functools
import os
import secrets
import threading
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, request, redirect, send_from_directory, session
from werkzeug.middleware.proxy_fix import ProxyFix

import limity
from gra import Gra
from pokoj import Pokoj
from szachy import Partia

ROZMIAR_PLANSZY = 16
KOMI = 6.5
MAX_CZEKAJACYCH = 3  # ile naraz gier czekających na przeciwnika może mieć jeden gracz
BEZ_ODZEWU = 90      # po tylu sekundach bez żadnego zapytania gracza uznajemy, że wyszedł
NA_POWROT = 5        # tyle sekund po zamknięciu karty ma gracz na powrót (np. odświeżenie strony)

# hasło do panelu admina, ustawiane w /etc/gra.env; bez niego panel jest wyłączony
ADMIN_HASLO = os.environ.get("ADMIN_HASLO", "")

app = Flask(__name__, static_folder="web", static_url_path="/web")
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
# ciasteczko sesji nie jest wysyłane z cudzych stron (ochrona przed CSRF)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# nginx podaje prawdziwe IP gracza w X-Forwarded-For, bez tego wszyscy mieliby 127.0.0.1
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

pokoje = {}
partie = {}  
blokada = threading.Lock()  
zmiana = threading.Condition(blokada)  

uzytkownicy = {}           # id -> {"nazwa", "ip", "ostatnio"}, żeby admin widział kto gra
obecni = {}                # id gry -> {id gracza: kiedy ostatnio pytał o tę grę}
usuniete = {}              # id usuniętej gry -> powód, żeby gracze zobaczyli czemu jej nie ma
zablokowani = set()        # id graczy zablokowanych przez admina
zablokowane_ip = set()


def blad(tekst, kod):
    return jsonify({"blad": tekst}), kod


def zmieniono(gra):
    """Coś się zmieniło w grze: nowa wersja i budzimy czekające long-polle. Wołać z blokadą."""
    gra.wersja += 1
    zmiana.notify_all()


def czekaj_na_zmiane(gra, wersja):
    """Long-poll: czeka max 25 s, aż gra będzie miała inną wersję niż ta, którą zna gracz.

    Dzięki temu przeglądarka nie musi pytać co sekundę, a ruch przeciwnika widać od razu.
    """
    koniec_czekania = time.time() + 25
    while wersja == gra.wersja:
        czekaj = koniec_czekania - time.time()

        if isinstance(gra, Partia):
            do_konca_czasu = gra.ile_do_konca_czasu()
            if do_konca_czasu is not None:
                czekaj = min(czekaj, do_konca_czasu + 0.05)

        if czekaj <= 0:
            break
        zmiana.wait(czekaj)

        if isinstance(gra, Partia) and gra.sprawdz_czas():
            zmiana.notify_all()


def jestem(id_gry):
    """Zapisuje, że zalogowany gracz jest jeszcze w tej grze. Wołać z blokadą."""
    obecni.setdefault(id_gry, {})[session["id"]] = time.time()


def usun_gre(id_gry, powod):
    """Usuwa grę Go albo partię szachów. Wołać z blokadą."""
    obecni.pop(id_gry, None)
    gra = pokoje.pop(id_gry, None) or partie.pop(id_gry, None)
    if gra is not None:
        zmieniono(gra)  # budzimy long-polle, zobaczą że gry już nie ma

    usuniete[id_gry] = powod
    if len(usuniete) > 1000:
        del usuniete[next(iter(usuniete))]  # najstarszy wpis


def gracze_gry(gra):
    if isinstance(gra, Partia):
        return [g for g in (gra.bialy, gra.czarny) if g]
    return [g for g in (gra.czarny, gra.bialy) if g]


def sprzataj_porzucone():
    """W tle co 2 s usuwa gry, z których ktoś wyszedł (nie pyta o nie od BEZ_ODZEWU sekund).

    Raz na minutę czyści też stare liczniki limitów i graczy niewidzianych od doby,
    bo inaczej te słowniki rosłyby bez końca.
    """
    ostatnie_duze = time.time()
    while True:
        time.sleep(2)
        teraz = time.time()

        if teraz - ostatnie_duze > 60:
            ostatnie_duze = teraz
            limity.wyczysc()
            for id_gracza, u in list(uzytkownicy.items()):
                if teraz - u["ostatnio"] > 86400 and id_gracza not in zablokowani:
                    uzytkownicy.pop(id_gracza, None)

        with zmiana:
            for id_gry, gra in list(pokoje.items()) + list(partie.items()):
                czasy = obecni.get(id_gry, {})
                for gracz in gracze_gry(gra):
                    if teraz - czasy.get(gracz["id"], teraz) > BEZ_ODZEWU:
                        usun_gre(id_gry, f"Gra została usunięta, bo {gracz['nazwa']} z niej wyszedł")
                        break


threading.Thread(target=sprzataj_porzucone, daemon=True).start()


def sprawdz_limit(akcja):
    """None jak wolno, albo gotowa odpowiedź 429. Gracz musi być zalogowany."""
    odp = limity.sprawdz(session["id"], akcja, session["id"])
    if odp:
        return jsonify(odp), 429
    return None


def ile_czeka_gracza():
    ile = sum(1 for p in pokoje.values() if p.status() == "czeka" and p.czarny["id"] == session["id"])
    ile += sum(1 for p in partie.values() if p.status() == "czeka" and p.bialy["id"] == session["id"])
    return ile


@app.before_request
def przed_zapytaniem():
    # CSRF: obca strona nie może kazać przeglądarce gracza (albo admina) wysłać POST-a do nas
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return blad("Zapytanie z innej strony", 403)

    if not request.path.startswith("/api/") or request.path.startswith("/api/admin/"):
        return None

    if request.remote_addr in zablokowane_ip or session.get("id") in zablokowani:
        return blad("Zostałeś zablokowany przez admina", 403)

    if "id" in session:
        zapamietaj_gracza()
    return None


def zapamietaj_gracza():
    uzytkownicy[session["id"]] = {
        "nazwa": session.get("nazwa", "?"),
        "ip": request.remote_addr,
        "ostatnio": time.time(),
    }


def znajdz_pokoj(id_pokoju):
    if "id" not in session:
        return None, None, blad("Nie jesteś zalogowany", 401)

    pokoj = pokoje.get(id_pokoju)
    if pokoj is None:
        if id_pokoju in usuniete:
            return None, None, blad(usuniete[id_pokoju], 410)
        return None, None, blad("Nie ma takiej gry", 404)

    kolor = pokoj.kolor_gracza(session["id"])
    if kolor:
        jestem(id_pokoju)
    return pokoj, kolor, None


def stan_pokoju(pokoj):
    stan = pokoj.gra.stan()
    stan["czarny"] = pokoj.czarny["nazwa"]
    stan["bialy"] = pokoj.bialy["nazwa"] if pokoj.bialy else None
    stan["ja"] = pokoj.kolor_gracza(session["id"])
    stan["status"] = pokoj.status()
    stan["wersja"] = pokoj.wersja
    return stan


def wez_xy():
    dane = request.get_json(silent=True) or {}
    try:
        return int(dane["x"]), int(dane["y"])
    except (KeyError, ValueError, TypeError):
        return None, None


@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def blad_http(e):
    # frontend zawsze czyta JSON, więc dla /api/ nie oddajemy strony HTML z błędem
    if request.path.startswith("/api/"):
        kod = getattr(e, "code", 500)
        teksty = {404: "Nie ma takiego adresu", 405: "Zła metoda zapytania"}
        return blad(teksty.get(kod, "Błąd serwera"), kod)
    return e


@app.route("/")
def strona_glowna():
    return redirect("/web/login.html")


@app.route("/assets/<path:plik>")
def assets(plik):
    return send_from_directory("assets", plik)


@app.route("/api/login", methods=["POST"])
def login():
    dane = request.get_json(silent=True) or {}
    nazwa = str(dane.get("nazwa", "")).strip()

    if nazwa == "":
        return blad("Podaj nazwę", 400)
    if len(nazwa) > 20:
        return blad("Za długa nazwa (max 20 znaków)", 400)

    # login liczymy na IP, bo nowe konto to tylko nowe ciasteczko
    odp = limity.sprawdz("ip:" + str(request.remote_addr), "login")
    if odp:
        return jsonify(odp), 429

    if "id" not in session:
        session["id"] = secrets.token_hex(8)  
    session["nazwa"] = nazwa
    session.permanent = True
    zapamietaj_gracza()  # żeby admin widział go od razu, a nie dopiero po następnym zapytaniu

    return jsonify({"nazwa": nazwa})


@app.route("/api/ja")
def ja():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)
    return jsonify({"nazwa": session["nazwa"]})


@app.route("/api/wyloguj", methods=["POST"])
def wyloguj():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/gry", methods=["GET"])
def lista_gier():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)

    gry = []
    with blokada:
        for pokoj in pokoje.values():
            if pokoj.status() == "czeka":
                gry.append({"id": pokoj.id, "gospodarz": pokoj.czarny["nazwa"]})

    return jsonify({"gry": gry})


@app.route("/api/gry", methods=["POST"])
def nowa_gra():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)

    id_pokoju = secrets.token_urlsafe(6)
    gracz = {"id": session["id"], "nazwa": session["nazwa"]}

    with blokada:
        if ile_czeka_gracza() >= MAX_CZEKAJACYCH:
            return blad(f"Masz już {MAX_CZEKAJACYCH} gry czekające na przeciwnika", 409)
        b = sprawdz_limit("nowa_gra")
        if b:
            return b
        pokoje[id_pokoju] = Pokoj(id_pokoju, Gra(ROZMIAR_PLANSZY, KOMI), gracz)
        jestem(id_pokoju)

    return jsonify({"id": id_pokoju})


@app.route("/api/gry/<id_pokoju>/dolacz", methods=["POST"])
def dolacz(id_pokoju):
    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b

        if kolor is None:
            if pokoj.bialy is not None:
                return blad("Gra jest pełna", 409)
            b = sprawdz_limit("dolacz")
            if b:
                return b
            pokoj.bialy = {"id": session["id"], "nazwa": session["nazwa"]}
            jestem(id_pokoju)
            zmieniono(pokoj)

    return jsonify({"id": id_pokoju})


@app.route("/api/gry/<id_pokoju>")
def stan_gry(id_pokoju):
    wersja = request.args.get("wersja", type=int)

    with zmiana:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b

        czekaj_na_zmiane(pokoj, wersja)

        if pokoje.get(id_pokoju) is not pokoj:  # usunięta, kiedy czekaliśmy
            return blad(usuniete.get(id_pokoju, "Nie ma takiej gry"), 410)
        return jsonify(stan_pokoju(pokoj))


@app.route("/api/gry/<id_pokoju>/ruch", methods=["POST"])
def ruch(id_pokoju):
    x, y = wez_xy()
    if x is None:
        return blad("Zły ruch", 400)

    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b

        if pokoj.status() != "trwa":
            return blad("Teraz nie można stawiać kamieni", 409)
        if kolor != pokoj.gra.stan()["tura"]:
            return blad("Nie twoja tura", 403)

        legalny = pokoj.gra.klik(x, y)
        if legalny:
            zmieniono(pokoj)
        return jsonify({"legalny": legalny, "kolor": kolor, "stan": stan_pokoju(pokoj)})


@app.route("/api/gry/<id_pokoju>/pas", methods=["POST"])
def pas(id_pokoju):
    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b

        if pokoj.status() != "trwa":
            return blad("Teraz nie można pasować", 409)
        if kolor != pokoj.gra.stan()["tura"]:
            return blad("Nie twoja tura", 403)

        pokoj.gra.pas()
        zmieniono(pokoj)
        return jsonify({"stan": stan_pokoju(pokoj)})



@app.route("/api/gry/<id_pokoju>/oznacz", methods=["POST"])
def oznacz(id_pokoju):
    x, y = wez_xy()
    if x is None:
        return blad("Zły ruch", 400)

    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        pokoj.gra.oznacz(x, y)
        zmieniono(pokoj)
        return jsonify({"stan": stan_pokoju(pokoj)})


@app.route("/api/gry/<id_pokoju>/akceptuj", methods=["POST"])
def akceptuj(id_pokoju):
    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        pokoj.gra.akceptuj(kolor)
        zmieniono(pokoj)
        return jsonify({"stan": stan_pokoju(pokoj)})


@app.route("/api/gry/<id_pokoju>/wznow", methods=["POST"])
def wznow(id_pokoju):
    with blokada:
        pokoj, kolor, b = znajdz_pokoj(id_pokoju)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        pokoj.gra.wznow()
        zmieniono(pokoj)
        return jsonify({"stan": stan_pokoju(pokoj)})



def znajdz_partie(id_partii):
    if "id" not in session:
        return None, None, blad("Nie jesteś zalogowany", 401)

    partia = partie.get(id_partii)
    if partia is None:
        if id_partii in usuniete:
            return None, None, blad(usuniete[id_partii], 410)
        return None, None, blad("Nie ma takiej gry", 404)

    kolor = partia.kolor_gracza(session["id"])
    if kolor:
        jestem(id_partii)  # tylko na początku zapytania, patrz wyjdz_z_gry
    return partia, kolor, None


@app.route("/api/szachy", methods=["GET"])
def lista_partii():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)

    gry = []
    with blokada:
        for partia in partie.values():
            if partia.status() == "czeka":
                czas = "bez czasu"
                if partia.czas is not None:
                    czas = f"{int(partia.czas['biale'] // 60)}+{partia.dodatek}"
                gry.append({"id": partia.id, "gospodarz": partia.bialy["nazwa"], "czas": czas})

    return jsonify({"gry": gry})


@app.route("/api/szachy", methods=["POST"])
def nowa_partia():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)

    dane = request.get_json(silent=True) or {}
    try:
        minuty = int(dane.get("minuty", 5))
        dodatek = int(dane.get("dodatek", 0))
    except (ValueError, TypeError):
        return blad("Zły czas", 400)
    if minuty < 0 or minuty > 60 or dodatek < 0 or dodatek > 60:
        return blad("Zły czas", 400)

    id_partii = secrets.token_urlsafe(6)
    gracz = {"id": session["id"], "nazwa": session["nazwa"]}

    with blokada:
        if ile_czeka_gracza() >= MAX_CZEKAJACYCH:
            return blad(f"Masz już {MAX_CZEKAJACYCH} gry czekające na przeciwnika", 409)
        b = sprawdz_limit("nowa_partia")
        if b:
            return b
        partie[id_partii] = Partia(id_partii, gracz, minuty, dodatek)
        jestem(id_partii)

    return jsonify({"id": id_partii})


@app.route("/api/szachy/<id_partii>/dolacz", methods=["POST"])
def dolacz_szachy(id_partii):
    with blokada:
        partia, kolor, b = znajdz_partie(id_partii)
        if b:
            return b

        if kolor is None:
            if partia.czarny is not None:
                return blad("Gra jest pełna", 409)
            b = sprawdz_limit("dolacz")
            if b:
                return b
            partia.czarny = {"id": session["id"], "nazwa": session["nazwa"]}
            jestem(id_partii)
            zmieniono(partia)

    return jsonify({"id": id_partii})


@app.route("/api/szachy/<id_partii>")
def stan_partii(id_partii):
    wersja = request.args.get("wersja", type=int)

    with zmiana:
        partia, kolor, b = znajdz_partie(id_partii)
        if b:
            return b

        czekaj_na_zmiane(partia, wersja)

        if partie.get(id_partii) is not partia:  # usunięta, kiedy czekaliśmy
            return blad(usuniete.get(id_partii, "Nie ma takiej gry"), 410)

        if partia.sprawdz_czas():
            zmiana.notify_all()

        return jsonify(partia.stan(session["id"]))


@app.route("/api/szachy/<id_partii>/ruch", methods=["POST"])
def ruch_szachy(id_partii):
    dane = request.get_json(silent=True) or {}

    with blokada:
        partia, kolor, b = znajdz_partie(id_partii)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        if not partia.ruch(kolor, str(dane.get("ruch", ""))):
            zmiana.notify_all()  ## mógł się skończyć czas
            return blad("Nie można zrobić tego ruchu", 409)

        zmiana.notify_all()
        return jsonify({"stan": partia.stan(session["id"])})


@app.route("/api/szachy/<id_partii>/poddaj", methods=["POST"])
def poddaj(id_partii):
    with blokada:
        partia, kolor, b = znajdz_partie(id_partii)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        partia.poddaj(kolor)
        zmiana.notify_all()
        return jsonify({"stan": partia.stan(session["id"])})


@app.route("/api/szachy/<id_partii>/remis", methods=["POST"])
def remis(id_partii):
    with blokada:
        partia, kolor, b = znajdz_partie(id_partii)
        if b:
            return b
        b = sprawdz_limit("ruch")
        if b:
            return b
        if kolor is None:
            return blad("Nie grasz w tej grze", 403)

        partia.zaproponuj_remis(kolor)
        zmiana.notify_all()
        return jsonify({"stan": partia.stan(session["id"])})



# ---------- wychodzenie z gry ----------

@app.route("/api/gry/<id_gry>/wyjdz", methods=["POST"])
@app.route("/api/szachy/<id_gry>/wyjdz", methods=["POST"])
def wyjdz_z_gry(id_gry):
    """Gracz wychodzi z gry, więc gra się usuwa.

    {"od_razu": true} - kliknął przycisk, usuwamy od razu.
    bez tego - zamknął kartę (sendBeacon), dajemy mu NA_POWROT sekund, bo to mogło
    być tylko odświeżenie strony. Jak w tym czasie zapyta o grę, to zostaje.
    """
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)
    dane = request.get_json(silent=True) or {}

    with zmiana:
        gra = pokoje.get(id_gry) or partie.get(id_gry)
        if gra is None:
            return jsonify({"ok": True})
        if gra.kolor_gracza(session["id"]) is None:
            return jsonify({"ok": True})  # widz, nic nie usuwamy

        if dane.get("od_razu"):
            usun_gre(id_gry, f"Gra została usunięta, bo {session['nazwa']} z niej wyszedł")
        else:
            # cofamy "ostatnio widziany" tak, żeby sprzątanie usunęło grę za NA_POWROT sekund
            obecni.setdefault(id_gry, {})[session["id"]] = time.time() - BEZ_ODZEWU + NA_POWROT

    return jsonify({"ok": True})


# ---------- limity i prośby (strona gracza) ----------

@app.route("/api/limity")
def moje_limity():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)
    return jsonify({
        "limity": limity.stan_gracza(session["id"]),
        "prosby": limity.prosby_gracza(session["id"]),
        "max_prosba": limity.MAX_PROSBA,
    })


@app.route("/api/prosby", methods=["POST"])
def nowa_prosba():
    if "id" not in session:
        return blad("Nie jesteś zalogowany", 401)

    dane = request.get_json(silent=True) or {}
    akcja = str(dane.get("akcja", ""))
    powod = str(dane.get("powod", "")).strip()
    try:
        ile = int(dane.get("ile", 10))
    except (ValueError, TypeError):
        return blad("Zła liczba requestów", 400)

    if akcja not in limity.limity or akcja in limity.BEZ_PROSZENIA:
        return blad("O tę akcję nie można prosić", 400)
    if ile < 1 or ile > limity.MAX_PROSBA:
        return blad(f"Możesz poprosić o 1 do {limity.MAX_PROSBA} requestów", 400)
    if len(powod) > 200:
        return blad("Za długi powód (max 200 znaków)", 400)

    # najpierw duplikat, żeby nieudana prośba nie zużywała limitu
    with limity.blokada:
        if limity.ma_czekajaca(session["id"], akcja):
            return blad("Masz już czekającą prośbę o tę akcję", 409)

    # bez id_gracza, więc na prośby nie da się dostać bonusu
    odp = limity.sprawdz(session["id"], "prosba")
    if odp:
        return jsonify(odp), 429

    prosba, b = limity.nowa_prosba(session["id"], session["nazwa"], akcja, ile, powod)
    if b:
        return blad(b, 409)
    return jsonify({"prosba": prosba})


# ---------- panel admina ----------

def wymaga_admina(funkcja):
    @functools.wraps(funkcja)
    def opakowana(*args, **kwargs):
        if not session.get("admin"):
            return blad("Musisz być zalogowany jako admin", 401)
        return funkcja(*args, **kwargs)
    return opakowana


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    if not ADMIN_HASLO:
        return blad("Panel admina jest wyłączony (ustaw ADMIN_HASLO na serwerze)", 503)

    # przed zgadywaniem hasła
    odp = limity.sprawdz("ip:" + str(request.remote_addr), "admin_login")
    if odp:
        return jsonify(odp), 429

    dane = request.get_json(silent=True) or {}
    haslo = str(dane.get("haslo", ""))
    if not secrets.compare_digest(haslo.encode(), ADMIN_HASLO.encode()):
        return blad("Złe hasło", 403)

    session["admin"] = True
    session.permanent = True
    return jsonify({"ok": True})


@app.route("/api/admin/wyloguj", methods=["POST"])
def admin_wyloguj():
    session.pop("admin", None)
    return jsonify({"ok": True})


@app.route("/api/admin/ja")
def admin_ja():
    return jsonify({"admin": bool(session.get("admin")), "wlaczony": bool(ADMIN_HASLO)})


@app.route("/api/admin/panel")
@wymaga_admina
def admin_panel():
    teraz = time.time()

    with blokada:
        gry_go = [{
            "id": p.id,
            "czarny": p.czarny["nazwa"],
            "bialy": p.bialy["nazwa"] if p.bialy else None,
            "status": p.status(),
        } for p in pokoje.values()]
        gry_szachy = [{
            "id": p.id,
            "bialy": p.bialy["nazwa"],
            "czarny": p.czarny["nazwa"] if p.czarny else None,
            "status": p.status(),
        } for p in partie.values()]

    gracze = []
    for id_gracza, u in sorted(uzytkownicy.items(), key=lambda x: -x[1]["ostatnio"])[:200]:
        gracze.append({
            "id": id_gracza,
            "nazwa": u["nazwa"],
            "ip": u["ip"],
            "ostatnio": int(teraz - u["ostatnio"]),
            "bonusy": limity.bonusy_gracza(id_gracza),
            "zablokowany": id_gracza in zablokowani,
            "ip_zablokowane": u["ip"] in zablokowane_ip,
        })

    return jsonify({
        "statystyki": {
            "aktywni_5min": sum(1 for u in uzytkownicy.values() if teraz - u["ostatnio"] < 300),
            "gry_go": len(gry_go),
            "gry_szachy": len(gry_szachy),
            "prosby_czekaja": limity.ile_czeka(),
        },
        "prosby": limity.wszystkie_prosby(),
        "limity": limity.wszystkie_limity(),
        "gracze": gracze,
        "zablokowane_ip": sorted(zablokowane_ip),
        "gry_go": gry_go,
        "gry_szachy": gry_szachy,
    })


@app.route("/api/admin/prosby/<id_prosby>", methods=["POST"])
@wymaga_admina
def admin_rozpatrz(id_prosby):
    dane = request.get_json(silent=True) or {}
    przyznaj = dane.get("decyzja") == "przyznaj"

    ile = None
    if przyznaj and dane.get("ile") is not None:
        try:
            ile = int(dane["ile"])
        except (ValueError, TypeError):
            return blad("Zła liczba", 400)
        if ile < 1 or ile > 100000:
            return blad("Zła liczba", 400)

    b = limity.rozpatrz(id_prosby, przyznaj, ile)
    if b:
        return blad(b, 409)
    return jsonify({"ok": True})


@app.route("/api/admin/limity/<akcja>", methods=["POST"])
@wymaga_admina
def admin_ustaw_limit(akcja):
    if akcja not in limity.limity:
        return blad("Nie ma takiego limitu", 404)

    dane = request.get_json(silent=True) or {}
    try:
        ile = int(dane["ile"])
        okno = int(dane["okno"])
    except (KeyError, ValueError, TypeError):
        return blad("Złe wartości", 400)
    if ile < 0 or ile > 100000 or okno < 1 or okno > 30 * 86400:
        return blad("Złe wartości", 400)

    limity.ustaw_limit(akcja, ile, okno)
    return jsonify({"ok": True})


@app.route("/api/admin/bonus", methods=["POST"])
@wymaga_admina
def admin_bonus():
    dane = request.get_json(silent=True) or {}
    id_gracza = str(dane.get("gracz", ""))
    akcja = str(dane.get("akcja", ""))
    try:
        ile = int(dane.get("ile"))  # ujemne zabiera
    except (ValueError, TypeError):
        return blad("Zła liczba", 400)

    if id_gracza not in uzytkownicy:
        return blad("Nie ma takiego gracza", 404)
    if akcja not in limity.limity or akcja in limity.BEZ_PROSZENIA:
        return blad("Na tę akcję nie można dać bonusu", 400)
    if abs(ile) > 100000:
        return blad("Zła liczba", 400)

    limity.dodaj_bonus(id_gracza, akcja, ile)
    return jsonify({"bonusy": limity.bonusy_gracza(id_gracza)})


@app.route("/api/admin/blokuj", methods=["POST"])
@wymaga_admina
def admin_blokuj():
    dane = request.get_json(silent=True) or {}
    blokuj = bool(dane.get("blokuj", True))

    if "ip" in dane:
        cel, zbior = str(dane["ip"]), zablokowane_ip
    else:
        cel, zbior = str(dane.get("gracz", "")), zablokowani

    if cel == "":
        return blad("Kogo zablokować?", 400)
    if blokuj:
        zbior.add(cel)
    else:
        zbior.discard(cel)
    return jsonify({"ok": True})


@app.route("/api/admin/gry/<id_pokoju>/usun", methods=["POST"])
@wymaga_admina
def admin_usun_gre(id_pokoju):
    with blokada:
        if id_pokoju not in pokoje:
            return blad("Nie ma takiej gry", 404)
        usun_gre(id_pokoju, "Gra została usunięta przez admina")
    return jsonify({"ok": True})


@app.route("/api/admin/szachy/<id_partii>/usun", methods=["POST"])
@wymaga_admina
def admin_usun_partie(id_partii):
    with zmiana:
        if id_partii not in partie:
            return blad("Nie ma takiej gry", 404)
        usun_gre(id_partii, "Gra została usunięta przez admina")
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True, port=8000)
