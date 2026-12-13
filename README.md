## Gra go, szachy i gta V


### Limity i panel admina

- Tworzenie gier, dołączanie, ruchy, logowanie i prośby mają limity (`limity.py`, `DOMYSLNE_LIMITY`).
- Jak gracz wyczerpie limit, może poprosić admina o dodatkowe requesty (przy błędzie albo na stronie „Moje limity”).
- Panel admina: `/web/admin.html`, hasło z `ADMIN_HASLO` w `/etc/gra.env`. Można tam przyznawać/odrzucać prośby,
  zmieniać limity, dawać graczom requesty, blokować graczy i IP oraz usuwać gry.
- Wszystko jest w pamięci, więc restart serwera zeruje limity, prośby i blokady.

### Wychodzenie z gry

Jak któryś gracz wyjdzie z gry (Go albo szachy), gra jest usuwana, a drugi gracz dostaje komunikat i wraca do lobby.
- przycisk „Lobby” w grze - od razu,
- zamknięcie karty - po 5 s (`NA_POWROT`), żeby odświeżenie strony nie kasowało gry,
- brak jakichkolwiek zapytań od gracza przez 90 s (`BEZ_ODZEWU`), np. padł mu internet.

### Testy

```
python -m unittest
```
(z folderu `Go`, w aktywnym `.venv`). Sprawdzają zasady Go i szachów oraz API: logowanie, limity, prośby, panel admina, wychodzenie z gry.
