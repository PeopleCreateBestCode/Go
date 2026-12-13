const OPISY_STATUSU = { czeka: "czeka", przyznana: "przyznana", odrzucona: "odrzucona" };
let opisyAkcji = {};

function komorka(tekst) {
  const td = document.createElement("td");
  td.textContent = tekst; // textContent, bo powód wpisuje gracz
  return td;
}

async function odswiez() {
  const dane = await zapytanie("/api/limity");

  const limityEl = document.getElementById("limity");
  limityEl.innerHTML = "";
  for (const l of dane.limity) {
    opisyAkcji[l.akcja] = l.opis;

    const tr = document.createElement("tr");
    tr.append(komorka(l.opis), komorka(l.zuzyte + " / " + l.ile + " na " + l.okno), komorka(l.bonus));

    const td = document.createElement("td");
    if (l.mozna_prosic) {
      td.append(formularzProsby(l.akcja, odswiez));
    }
    tr.append(td);
    limityEl.append(tr);
  }

  const prosbyEl = document.getElementById("prosby");
  prosbyEl.innerHTML = "";
  if (dane.prosby.length === 0) {
    prosbyEl.innerHTML = "<tr><td colspan='4'>Brak próśb</td></tr>";
  }
  for (const p of dane.prosby) {
    const tr = document.createElement("tr");
    let status = OPISY_STATUSU[p.status];
    if (p.status === "przyznana") status += " (+" + p.przyznano + ")";
    const tdStatus = komorka(status);
    tdStatus.className = "status-" + p.status;
    tr.append(komorka(opisyAkcji[p.akcja] || p.akcja), komorka(p.ile), komorka(p.powod || "—"), tdStatus);
    prosbyEl.append(tr);
  }
}

odswiez();
