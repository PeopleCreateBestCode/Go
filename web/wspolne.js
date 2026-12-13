async function zapytanie(adres, dane) {
  let opcje = {};
  if (dane !== undefined) {
    opcje = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(dane),
    };
  }

  let odp;
  try {
    odp = await fetch(adres, opcje);
  } catch (e) {
    throw new Error("Brak połączenia z serwerem");
  }

  let json;
  try {
    json = await odp.json();
  } catch (e) {
    json = { blad: "Błąd serwera (" + odp.status + ")" }; // np. nginx oddał stronę HTML
  }

  if (odp.status === 401) {
    location.href = "login.html";
  }
  if (!odp.ok) {
    const blad = new Error(json.blad);
    blad.status = odp.status; // 429 = limit
    blad.dane = json; // przy limicie: limit, za_ile, mozna_prosic
    throw blad;
  }

  return json;
}

// pokazuje błąd w elemencie, a jak to był limit, to dokłada formularz prośby do admina
function pokazBlad(el, blad) {
  el.textContent = blad.message;

  if (blad.status === 429 && blad.dane && blad.dane.mozna_prosic) {
    el.append(document.createElement("br"), formularzProsby(blad.dane.limit));
  }
}

function formularzProsby(akcja, poWyslaniu) {
  const form = document.createElement("form");
  form.className = "prosba";

  const ile = document.createElement("input");
  ile.type = "number";
  ile.min = 1;
  ile.max = 100;
  ile.value = 10;
  ile.title = "Ile dodatkowych requestów";

  const powod = document.createElement("input");
  powod.placeholder = "Po co? (opcjonalnie)";
  powod.maxLength = 200;

  const wyslij = document.createElement("button");
  wyslij.textContent = "Poproś admina o więcej";

  const info = document.createElement("span");

  form.append(ile, powod, wyslij, info);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await zapytanie("/api/prosby", { akcja, ile: Number(ile.value), powod: powod.value });
      form.replaceChildren("Wysłano prośbę, poczekaj aż admin ją rozpatrzy.");
      if (poWyslaniu) poWyslaniu();
    } catch (blad) {
      info.textContent = " " + blad.message;
    }
  });
  return form;
}

// wyjście z gry usuwa ją (dla obu graczy)
let wyszedlem = false;

function przyciskWyjscia(api, lobby, czyPytac) {
  return async () => {
    if (czyPytac() && !confirm("Wyjście usunie tę grę. Na pewno?")) return;
    wyszedlem = true;
    try {
      await zapytanie(api + "/wyjdz", { od_razu: true });
    } catch (blad) {}
    location.href = lobby;
  };
}

function wyjdzPrzyZamknieciu(api) {
  // przy zamknięciu karty serwer czeka chwilę, bo to może być tylko odświeżenie strony
  window.addEventListener("pagehide", () => {
    if (!wyszedlem) {
      navigator.sendBeacon(api + "/wyjdz", new Blob(["{}"], { type: "application/json" }));
    }
  });
}

// gra usunięta (410) - pokazujemy powód i po chwili wracamy do lobby
function graUsunieta(blad, el, lobby) {
  if (blad.status !== 410) return false;
  wyszedlem = true;
  el.textContent = blad.message + ". Za chwilę wrócisz do lobby.";
  setTimeout(() => (location.href = lobby), 3000);
  return true;
}
