// osobna funkcja zamiast zapytanie() z wspolne.js, bo tamta przy 401 wyrzuca na login gracza
async function api(adres, dane) {
  let opcje = {};
  if (dane !== undefined) {
    opcje = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(dane),
    };
  }

  const odp = await fetch(adres, opcje);
  const json = await odp.json();

  if (odp.status === 401) {
    pokazLogowanie();
  }
  if (!odp.ok) {
    throw new Error(json.blad);
  }
  return json;
}

const bladEl = document.getElementById("blad");
let opisyAkcji = {};

function pokazLogowanie() {
  document.getElementById("logowanie").hidden = false;
  document.getElementById("panel").hidden = true;
}

// wykonuje akcję admina i odświeża panel, błąd pokazuje na górze
async function akcja(adres, dane) {
  try {
    await api(adres, dane);
    bladEl.textContent = "";
  } catch (blad) {
    bladEl.textContent = blad.message;
  }
  await odswiez();
}

function el(tag, tekst) {
  const e = document.createElement(tag);
  if (tekst !== undefined) e.textContent = tekst; // textContent, bo nazwy i powody wpisują gracze
  return e;
}

function przycisk(tekst, onclick) {
  const b = el("button", tekst);
  b.onclick = onclick;
  return b;
}

function wiersz(...komorki) {
  const tr = el("tr");
  for (const k of komorki) {
    if (k instanceof HTMLElement && k.tagName === "TD") tr.append(k);
    else if (k instanceof HTMLElement) { const td = el("td"); td.append(k); tr.append(td); }
    else tr.append(el("td", k === null || k === undefined ? "—" : String(k)));
  }
  return tr;
}

function td(...dzieci) {
  const t = el("td");
  t.append(...dzieci);
  return t;
}

function ileTemu(sekundy) {
  if (sekundy < 60) return sekundy + " s temu";
  if (sekundy < 3600) return Math.floor(sekundy / 60) + " min temu";
  return Math.floor(sekundy / 3600) + " h temu";
}

function rysujProsby(prosby) {
  const tbody = document.getElementById("prosby");
  tbody.innerHTML = "";
  if (prosby.length === 0) {
    tbody.append(wiersz("Brak próśb"));
    return;
  }

  const teraz = Date.now() / 1000;
  // najpierw czekające, potem reszta (z serwera przychodzą od najnowszych)
  const posortowane = [...prosby.filter((p) => p.status === "czeka"), ...prosby.filter((p) => p.status !== "czeka")];

  for (const p of posortowane.slice(0, 50)) {
    let decyzja;
    if (p.status === "czeka") {
      const ile = el("input");
      ile.type = "number";
      ile.min = 1;
      ile.value = p.ile;
      decyzja = td(
        ile,
        przycisk("Przyznaj", () => akcja("/api/admin/prosby/" + p.id, { decyzja: "przyznaj", ile: Number(ile.value) })),
        przycisk("Odrzuć", () => akcja("/api/admin/prosby/" + p.id, { decyzja: "odrzuc" })),
      );
    } else {
      decyzja = td(p.status === "przyznana" ? "przyznana (+" + p.przyznano + ")" : "odrzucona");
      decyzja.className = "status-" + p.status;
    }
    tbody.append(wiersz(p.nazwa, opisyAkcji[p.akcja] || p.akcja, p.ile, p.powod || "—", ileTemu(Math.floor(teraz - p.czas)), decyzja));
  }
}

function rysujLimity(limity) {
  const tbody = document.getElementById("limity");
  tbody.innerHTML = "";
  for (const l of limity) {
    const ile = el("input");
    ile.type = "number";
    ile.min = 0;
    ile.value = l.ile;
    const okno = el("input");
    okno.type = "number";
    okno.min = 1;
    okno.value = l.okno;
    tbody.append(wiersz(
      l.opis,
      ile,
      okno,
      przycisk("Zapisz", () => akcja("/api/admin/limity/" + l.akcja, { ile: Number(ile.value), okno: Number(okno.value) })),
    ));
  }
}

function rysujGraczy(gracze, akcjeBonusow) {
  const tbody = document.getElementById("gracze");
  tbody.innerHTML = "";
  if (gracze.length === 0) {
    tbody.append(wiersz("Nikt jeszcze nie grał"));
    return;
  }

  for (const g of gracze) {
    const bonusy = Object.entries(g.bonusy).map(([a, n]) => (opisyAkcji[a] || a) + ": " + n).join(", ") || "—";

    const wybor = el("select");
    for (const a of akcjeBonusow) {
      const o = el("option", opisyAkcji[a]);
      o.value = a;
      wybor.append(o);
    }
    const ile = el("input");
    ile.type = "number";
    ile.value = 10;
    ile.title = "Ujemna liczba zabiera";
    const daj = td(wybor, ile, przycisk("Daj", () => akcja("/api/admin/bonus", { gracz: g.id, akcja: wybor.value, ile: Number(ile.value) })));

    const blokada = td(
      przycisk(g.zablokowany ? "Odblokuj" : "Zablokuj", () => akcja("/api/admin/blokuj", { gracz: g.id, blokuj: !g.zablokowany })),
      przycisk(g.ip_zablokowane ? "Odblokuj IP" : "Zablokuj IP", () => akcja("/api/admin/blokuj", { ip: g.ip, blokuj: !g.ip_zablokowane })),
    );

    const nazwa = td(el("span", g.nazwa));
    if (g.zablokowany || g.ip_zablokowane) nazwa.className = "status-odrzucona";

    tbody.append(wiersz(nazwa, g.ip, ileTemu(g.ostatnio), bonusy, daj, blokada));
  }
}

function rysujGry(id, gry, adres) {
  const tbody = document.getElementById(id);
  tbody.innerHTML = "";
  if (gry.length === 0) {
    tbody.append(wiersz("Brak gier"));
    return;
  }
  for (const g of gry) {
    const pierwszy = id === "gry-go" ? g.czarny : g.bialy;
    const drugi = id === "gry-go" ? g.bialy : g.czarny;
    tbody.append(wiersz(g.id, pierwszy, drugi, g.status, przycisk("Usuń", () => {
      if (confirm("Usunąć grę " + g.id + "?")) akcja(adres + g.id + "/usun", {});
    })));
  }
}

async function odswiez() {
  let dane;
  try {
    dane = await api("/api/admin/panel");
  } catch (blad) {
    return; // 401 już pokazało logowanie
  }

  document.getElementById("logowanie").hidden = true;
  document.getElementById("panel").hidden = false;

  opisyAkcji = {};
  for (const l of dane.limity) opisyAkcji[l.akcja] = l.opis;
  const akcjeBonusow = dane.limity.map((l) => l.akcja).filter((a) => !["login", "admin_login", "prosba"].includes(a));

  const s = dane.statystyki;
  const stat = document.getElementById("statystyki");
  stat.innerHTML = "";
  for (const [tekst, liczba] of [["aktywni (5 min)", s.aktywni_5min], ["gry Go", s.gry_go], ["partie szachów", s.gry_szachy], ["prośby czekają", s.prosby_czekaja]]) {
    const d = el("div");
    d.append(el("b", liczba), tekst);
    stat.append(d);
  }

  rysujProsby(dane.prosby);
  rysujLimity(dane.limity);
  rysujGraczy(dane.gracze, akcjeBonusow);
  rysujGry("gry-go", dane.gry_go, "/api/admin/gry/");
  rysujGry("gry-szachy", dane.gry_szachy, "/api/admin/szachy/");
}

document.getElementById("formularz").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/admin/login", { haslo: document.getElementById("haslo").value });
    document.getElementById("haslo").value = "";
    document.getElementById("blad-logowania").textContent = "";
    await odswiez();
  } catch (blad) {
    document.getElementById("blad-logowania").textContent = blad.message;
  }
});

document.getElementById("odswiez").onclick = odswiez;
document.getElementById("wyloguj").onclick = async () => {
  await api("/api/admin/wyloguj", {});
  pokazLogowanie();
};

odswiez();
