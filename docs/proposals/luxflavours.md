# LuxFlavours – motivy, ikony a vzhledy plochy ke stažení

Nápad z Discordu (#ideas, 2026-12-13, tester LuxOS 1.0.6). Vlastník: „dobrý nápad, můžu udělat pro 1.1.0“.
Stav (2026-12-22): **hotové v LuxOS Studio 1.1** – sady ikon a ukazatelů (náhled, instalace z repozitářů, import ze
souboru) a sdílení vlastního vzhledu souborem `.luxlook`. **Zbývá:** veřejná galerie vzhledů od uživatelů (server a
moderování), tapeta uvnitř `.luxlook`. GTK motivy se nenabízejí.

## Co uživatel chce

- Vestavěná aplikace (pracovní název **LuxFlavours**), ve které jde **stahovat motivy a sady ikon**.
- **Import vlastních** motivů a ikon (ze souboru).
- **Stahovat celé „workspaces“** – kompletní vzhled plochy (lišta, Dock, okna, tapeta, ikony) jako jeden balíček.

## Co už v LuxOS je (1.1, Wayland)

- **LuxOS Studio** (`luxos_studio_model.lsl`, `luxos_studio_pages.lsl`): hotové vzhledy `PRESETS`
  (kompletní sada stylových voleb) a **vlastní profily** uložené v `studio-profiles.json`
  (`save_profile` / `delete_profile`, bez připnutých aplikací). To je základ pro „workspaces“.
- **Nastavení › Vzhled** (`luxos_page_appearance.lsl`): výběr nainstalovaných **sad ikon a kurzorů**
  (čte `index.theme` ze složek s motivy).

Chybí tedy hlavně: zdroj ke stažení, import ze souboru a sdílení profilu Studia.

## Návrh (pro 1.1.0)

1. **Žádná nová samostatná aplikace, pokud to jde:** nová stránka v LuxOS Studio (nebo Nastavení › Vzhled),
   aby to vypadalo jako zbytek systému (pravidlo: nové konfigurační věci používají okno a řádky Nastavení).
2. **Ikony a kurzory:** katalog z ověřeného zdroje – nejlépe **balíky z repozitářů** (`papirus-icon-theme`,
   `tela-icon-theme`, kurzory `bibata` …) instalované přes `lux`, ne libovolné archivy z internetu.
   Volitelně katalog z KDE Store / pling.com (OCS API) – ten je ale neověřený obsah, tedy jen s varováním
   a rozbalením do `~/.local/share/icons`, nikdy do systému a nikdy se skripty.
3. **Import:** archiv `.tar.gz`/`.tar.xz`/`.zip` se sadou ikon nebo kurzorů → kontrola (`index.theme`, jen
   obrázky a textové soubory, žádné spustitelné soubory ani odkazy mimo složku, limit velikosti) →
   `~/.local/share/icons/<název>`.
4. **„Workspaces“ = export a import profilu Studia:** jeden soubor (např. `.luxlook`, JSON + tapeta + případně
   název sady ikon), který jde poslat dál. Při importu: náhled, pak `apply`; chybějící sadu ikon nabídnout
   ke stažení z bodu 2.
5. **GTK motivy:** na Waylandu LuxOS kreslí vlastní lištu, Dock a okna (luxcomp/luxwm), takže cizí GTK motivy
   rozbijí jednotný vzhled. Spíš nenabízet, nebo jen akcentní barvy. Rozhodnout s vlastníkem.

## Otevřené otázky

- Samostatná aplikace „LuxFlavours“ (přání testera), nebo stránka ve Studiu?
- Galerie sdílených vzhledů od uživatelů (server lux-ai.cz, moderace) – až později.
- 1.0 (Xfce/X11): jen ikony a kurzory, nebo vůbec?
