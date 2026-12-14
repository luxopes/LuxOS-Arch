# Známé problémy (neopravené)

Seznam nalezených chyb, které se zatím neopravují. Po opravě záznam smazat a uvést v CHANGELOG.md.

## LuxAI: zaseknutý nástroj agenta, Stop nefunguje (2026-12-14)

- **Příznak:** v Agent módu běžel `search_text` (`{"query": "voxel|minecraft|craft", "regex": true}`, bez `path`,
  tedy celá domovská složka ~ včetně 37 GB her) přes 18 h. Karta nástroje ukazuje „Running…“, po Stop zůstane
  „Stopping…“ navždy; okno jde jen zavřít. Verze 2.1.0-9 (1.1, Wayland), proces běžel 36 h, konverzace
  „Rebuild Minecraft“ (zadání „make ACTUAL minecraft in rust, take as long as you want“).
- **Zjištěno:** jedno pracovní vlákno 100 % CPU v uživatelském prostoru, žádná systémová volání ani čtení souborů
  (zacyklená smyčka v LSL bez kontroly zrušení), žádný podproces `grep`. Do procesu se nejde podívat
  (`perf_event_paranoid=2`, `ptrace_scope=1`).
- **Nereprodukováno:** stejné volání `tools.execute(..., "search_text", ...)` nad stejnou ~ doběhne za 37–74 s;
  simulovaný časový limit grepu (120 s) taky doběhne. Příčina je tedy možná mimo `search_text`
  (zpracování výsledku v agentovi / okně) nebo ve stavu dlouho běžícího procesu.
- **Navržená oprava:** (1) Stop musí fungovat vždy - když nástroj do několika sekund neskončí, krok agenta se
  ukončí a okno se vrátí do klidu (zaseknuté vlákno opustit); (2) pevný časový limit jednoho nástroje
  (např. 10 min) s chybou „nástroj trval příliš dlouho“; (3) kontroly `cancelled()` ve smyčkách nad výstupem
  (`search_text_grep`, pomalá cesta `search_text`, `common.splitlines`).

## Mapy: ve F11 (celá obrazovka) chybí horní lišta - nejde hledat (2026-12-14)

- **Příznak:** po F11 se aplikace Mapy roztáhne přes celou obrazovku a zmizí i její vlastní horní lišta
  s hledáním (a dalšími ovládacími prvky v ní). Zůstane jen boční panel místa a mapa; hledat ani jinak
  ovládat horní lištu nejde, dokud se F11 nevypne.
- **Očekávané:** v celé obrazovce schovat jen systémovou lištu a dekorace okna, hledání aplikace nechat
  (nebo ho ukázat po najetí myší nahoru / Ctrl+F).
