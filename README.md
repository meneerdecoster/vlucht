# Vluchtinfo voor mama

Pagina: https://meneerdecoster.github.io/vlucht/

- `index.html` – de pagina (leest `vlucht.json` via de GitHub API, dus altijd de laatste stand).
- `vlucht.json` – geplande uren + automatisch bijgewerkte status. Handmatig aanpassen kan ook (bv. `bericht`).
- `tools/vlucht.py` + `.github/workflows/vlucht.yml` – zoekt op 18–20 dec elke 5 min de status op.
  Secret `ADB_KEY` = sleutel van AeroDataBox op api.market (gratis Basic-plan).
