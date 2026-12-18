# Review, véglegesítés és javító körök

A gépi kapu (Whisper + CTC) gyenge: a rejtett torzulásokat nem fogja meg. Ezért **minden magyar klipet ember hallgat meg**, a végső ítélet az övé.
Ez a dokumentum azt írja le, hogyan megy ez a gyakorlatban.

## 1. A review dashboard

```bash
./review.sh start|stop|restart|status|build     # http://127.0.0.1:8765/ (csak a saját gépről érhető el)
```

ASP.NET Core MVC + SQLite (`dashboard/`, `review.html`; a build a `$TF2HU_DATA/dotnet-artifacts` alá kerül, .NET 10 SDK kell). Az ítéletek a `state/review/review.db` fájlba kerülnek.

- **Beszélőnként** látszanak a kész klipek és a take-ek (A–J), mindegyiknél a gépi átirat, az átment-jel és a mérőszámok (Whisper, időzítés, RVC-hasonlóság, érzelem- és szókockázat-jelzők).
- **Döntés:** elfogadás vagy elutasítás megjegyzéssel és okcímkékkel; azonnal mentődik, később átírható.
- **Nézetek:** normál lista, *Végleges (locked)*, *Elutasított (open)*, *Átiratok*, folyamat-oldal (a háttérfolyamatok állapota).
- **Páros lejátszó:** angol eredeti, utána a magyar klip, a kiválasztott beszélőre szűkítve.

| Jel | Jelentés |
|---|---|
| ⚪ szürke | kész, de még nem hallgatott |
| 🔵 kék | elfogadott, véglegesítésre vár |
| 🟡 sárga | javítva, újrahallgatandó (vagy javítási kérés elküldve) |
| 🔴 piros | elutasított |
| 🔒 zöld | végleges (zárolt) |
| 🔧 | javító körben új take-ekkel lecserélt klip |

## 2. Véglegesítés

Egy review-hullám végén az elfogadott klipek **véglegesek** lesznek: a `finals` tábla SHA-256 lenyomattal rögzíti a pontos hangfájlt, és a rendszer többé nem módosítja (a szerver 409-cel utasítja el a módosítást).

```bash
python -m run.finalize_v3 --all [--dry-run|--check]    # véglegesítés / előzetes lista / a lenyomatok ellenőrzése
python -m run.reject_v3   --all [--dry-run|--check]    # az elutasítottak besorolása az „Elutasított (open)” nézetbe
```

- **„Angol maradjon”:** ha egy klip magyarul nem jó, az eredeti angol marad (`mapping/keep_original.tsv`); ez véglegesnek számít, nem nyitott elutasítás.
- Zárolt klipet csak a projekt gazdájának kifejezett kérésére lehet újra megnyitni (`unfinalize`).

## 3. Elutasítás és javítási kérés

Az elutasított klipek az *Elutasított (open)* nézetbe gyűlnek. Egy klipre szabad szöveggel megadható, mi a baj és milyen új változatok kellenek
(az eredeti A–J változatokra betűjellel lehet hivatkozni); ezt a javító kör dolgozza fel (`fix_requests` tábla, API: `/api/fixreq`).

## 4. Javító körök

A javító lánc (`run/repair_*.py`, vezérlés: `./repair.sh`) a normál pipeline-tól független: külön gyökérkönyvtár és állapot van körönként
(`$DATA/v3r1`, `v3r2`, `v3u1`; `$STATE/repair/<kör>`). A zárolt klipeket nem módosítja; az eredmény új jelölt, a régi állapot visszaállítható (`./repair.sh rollback`).

| Kör | Mire való | Take / klip | Állapot |
|---|---|---|---|
| **R1** | az elutasított klipek újragyártása ([REPAIR-R1.md](REPAIR-R1.md)) | 22 take: 2×10 új szövegváltozat két érzelem-címke készlettel + a régi szöveg két újrarendezése; ismétlődő mondat kapuja | kész (61 köteg, 1 194 klip) |
| **R2** | a gazda konkrét kérései a javított klipeken | ugyanaz a lánc | kész (24 köteg, 118 klip) |
| **U1** | egyediség: új szöveg a 710 ismétlődő mondatú / szó-tikes klipre ([UNIQUENESS-PLAN.md](UNIQUENESS-PLAN.md)); a véglegesek érintetlenek | 20 take/klip | jövőbeli frissítés jelölt (36/43 köteg) |

A javító szövegek ellenőrzése: `python -m run.repair_check --all` (R1). R2-re a saját dossziéval és szószűrővel:

```bash
python -m run.repair_check --dossier $STATE/repair/r2/dossier --max-rate 8 \
  --allow "$(paste -sd'|' $STATE/repair/r2/allowed_words.txt)" translation/repair_r2/*.tsv
```

A kétszereplős klipeket szegmensenként rendereli a `run/repair_two_voice.py`; az elavult kötegek újratervezése a `run/repair_plan.py` (`stale_clips()`, `rebatch()`).
A v3 pipeline saját javítókötegei (`fix-*`) a `./v3.sh fixplan add-fixes` paranccsal kerülnek a tervbe.
