from enums import *
import gra
import webbrowser

#############################
##    KONFIGURACJA         ##
#############################

DEBUG = False    ### Jeśli true: gra uruchamia się bez przeglądarki (jedynie tui w terminalu)
ROZMIAR_PLANSZY = 16  ### Ilość pól na planszy (nie wliczając barierki)
KOMI = 6.5  #### bonus dla białych
POCZATKOWA_POZYCJA = ""   ### Początkowa pozycja gry w formacie SGF z gry playgogame.org

## przykładowa pozycja: W[fb];W[hb];W[jb];B[fc];B[gc];B[hc];B[ic];B[jc];B[kc];W[lc];W[mc];W[ed];B[fd];B[ld];W[md];W[de];W[ee];B[fe];B[le];W[me];W[ef];B[ff];B[gf];B[hf];B[lf];W[mf];B[eg];W[fg];W[gg];W[hg];B[ig];B[lg];W[dh];B[eh];W[gh];W[hh];B[ih];B[kh];B[lh];W[mh];B[fi];B[gi];B[hi];B[ii];B[ji];W[fj];W[gj];W[hj];W[ij];W[jj];W[kj];W[lj]
## przykład 2: B[gh];W[gi];B[hh];W[hi];B[hg];W[ih];B[kg];W[ig];B[hf];W[if];B[kf];W[he];B[gg];W[ge];B[fg];W[ef];B[kd];W[fe];B[bg];W[eg];B[ci];W[fh]
## przykład 3: B[dh];W[mh]

#############################
##    Koniec Konfiguracji  ##
#############################

def main():
    if DEBUG:
        game = gra.Gra(ROZMIAR_PLANSZY, KOMI, POCZATKOWA_POZYCJA, DEBUG)

        while game.faza == "gra":
            x = int(input("Podaj x: "))
            y = int(input("Podaj y: "))

            if x == 0 or y == 0:
                game.pas()
            elif not game.klik(x, y):
                print("NIELEGALNY RUCH!")

            game.plansza.debug_printuj_plansze(game.plansza.plansza)

        game.akceptuj("czarne")
        game.akceptuj("biale")
        print(f"Punkty:\n\tCzarny: {game.punkty_czarne}\n\tBiały: {game.punkty_biale} (Wliczone komi {KOMI})")
    else:
        from app import app

        webbrowser.open("http://127.0.0.1:8000/")
        app.run(port=8000)


if __name__ == "__main__":  # żeby samo zaimportowanie main.py nie odpalało gry
    main()
