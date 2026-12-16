using System.Text.Json;
using Tf2hu.Dashboard.Models;

namespace Tf2hu.Dashboard.Services;

/// <summary>
/// The "Folyamat állapota" page (owner 2026-12-15): everything that happens or exists, in sections: GPU, the v3 pipeline, the R1 repair chain,
/// the authoring of the repair texts, the review state, the preview packs (1st / 2nd generation), the audits and the planned tasks.
/// Read-only; reads the pipelines' marker files and logs, never writes.
/// </summary>
public class ProcessService
{
    readonly DashboardPaths _p;
    readonly StatusService _status;
    readonly ReviewStore _store;
    readonly CatalogService _catalog;
    readonly object _lock = new();
    (DateTime At, int Dups, int Files) _dupCache = (DateTime.MinValue, 0, 0);
    (DateTime At, int Files) _packCache = (DateTime.MinValue, 0);

    public ProcessService(DashboardPaths p, StatusService status, ReviewStore store, CatalogService catalog) => (_p, _status, _store, _catalog) = (p, status, store, catalog);

    record Sec(string Key, string Title, string State, string Summary, List<string> Lines, Table? Table);
    record Table(string[] Cols, List<string[]> Rows);
    record PlanBatch(string Id, string Speaker, string[] Ids);

    static JsonElement? ReadJson(string file)
    {
        try { return File.Exists(file) ? JsonDocument.Parse(File.ReadAllText(file)).RootElement.Clone() : null; }
        catch { return null; }
    }

    static string Str(JsonElement? e, string name) => e is { ValueKind: JsonValueKind.Object } o && o.TryGetProperty(name, out var v) ? (v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : v.ToString()) : "";

    static bool Alive(string dir, string needle)
    {
        try
        {
            var pid = int.Parse(File.ReadAllText(Path.Combine(dir, "loop.pid")).Trim());
            return File.ReadAllText($"/proc/{pid}/cmdline").Contains(needle);
        }
        catch { return false; }
    }

    static List<string> Tail(string file, int n)
    {
        try
        {
            using var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            var take = (int)Math.Min(fs.Length, 60_000);
            fs.Seek(-take, SeekOrigin.End);
            return new StreamReader(fs).ReadToEnd().Split('\n').Select(l => l.TrimEnd('\r')).Where(l => l.Length > 0 && l.Length < 400).TakeLast(n).ToList();
        }
        catch { return new(); }
    }

    static List<PlanBatch> LoadPlan(string file)
    {
        var res = new List<PlanBatch>();
        var j = ReadJson(file);
        if (j is null) return res;
        var arr = j.Value.ValueKind == JsonValueKind.Array ? j.Value : j.Value.TryGetProperty("batches", out var b) ? b : default;
        if (arr.ValueKind != JsonValueKind.Array) return res;
        foreach (var e in arr.EnumerateArray())
            res.Add(new PlanBatch(Str(e, "id"), Str(e, "speaker"), e.TryGetProperty("ids", out var ids) ? ids.EnumerateArray().Select(x => x.GetString() ?? "").ToArray() : Array.Empty<string>()));
        return res;
    }

    static readonly string[] Steps = { "tts", "gate", "rvc", "iso", "master", "measure", "ready" };

    /// <summary>"gate 2/7 · 14 perce" style line about the batch that is being worked on (the newest batch directory without ready.done).</summary>
    static string Current(string root)
    {
        var dir = Path.Combine(root, "batches");
        if (!Directory.Exists(dir)) return "";
        var cur = Directory.GetDirectories(dir).Where(d => !File.Exists(Path.Combine(d, "ready.done"))).OrderByDescending(d => Directory.GetLastWriteTimeUtc(d)).FirstOrDefault();
        if (cur is null) return "";
        var done = Steps.Count(s => File.Exists(Path.Combine(cur, s + ".done")));
        var next = Steps.FirstOrDefault(s => !File.Exists(Path.Combine(cur, s + ".done"))) ?? "ready";
        var failed = Steps.Where(s => File.Exists(Path.Combine(cur, s + ".failed"))).ToList();
        var age = (DateTime.UtcNow - Directory.GetLastWriteTimeUtc(cur)).TotalMinutes;
        return $"{Path.GetFileName(cur)}: lépés {next} ({done}/{Steps.Length} kész){(failed.Count > 0 ? " · HIBA: " + string.Join(", ", failed) : "")} · utolsó változás {age:0} perce";
    }

    static string Ago(DateTime utc)
    {
        var m = (DateTime.UtcNow - utc).TotalMinutes;
        return m < 90 ? $"{m:0} perce" : m < 2880 ? $"{m / 60:0.#} órája" : $"{m / 1440:0.#} napja";
    }

    // ---------------------------------------------------------------- sections
    Sec PipelineSection(string key, string title, string mk, string root, string loopNeedle, string plannedPlan, string[]? extra = null)
    {
        var ap = ReadJson(Path.Combine(mk, "autopilot.json"));
        var stage = Str(ap, "stage");
        var halted = Str(ap, "halted");
        var lastErr = Str(ap, "last_error");
        var alive = Alive(mk, loopNeedle);
        var armed = File.Exists(Path.Combine(mk, "ARMED"));
        var plan = LoadPlan(plannedPlan);
        bool Ready(PlanBatch b) => File.Exists(Path.Combine(root, "batches", b.Id, "ready.done"));
        int Phase(PlanBatch b) => b.Id.Contains("-mvmdup-") ? 3 : b.Id.Contains("-mvm-") ? 2 : 1;
        var lines = new List<string>();
        var rows = new List<string[]>();
        var done = plan.Count(Ready);
        var clipsDone = plan.Where(Ready).Sum(b => b.Ids.Length);
        var clips = plan.Sum(b => b.Ids.Length);
        string state;
        string summary;
        if (halted.Length > 0) { state = "bad"; summary = "LEÁLLT: " + halted; }
        else if (alive) { state = "run"; summary = $"fut · {done}/{plan.Count} köteg kész"; }
        else if (stage == "done" || (plan.Count > 0 && done == plan.Count)) { state = "ok"; summary = $"kész · {done}/{plan.Count} köteg"; }
        else if (armed) { state = "wait"; summary = "élesítve, vár (nem fut a ciklus)"; }
        else { state = "wait"; summary = plan.Count == 0 ? "még nem indult" : $"szünetel · {done}/{plan.Count} köteg kész"; }
        lines.Add($"Ciklus: {(alive ? "FUT" : "nem fut")} · élesítve: {(armed ? "igen" : "nem")} · szakasz: {(stage.Length > 0 ? stage : "–")}" + (File.Exists(Path.Combine(mk, "PARTIAL")) ? " · részleges mód (a kész szerzői fájlokkal, menet közben bővül)" : "") + (File.Exists(Path.Combine(mk, "AFTER_V3")) ? " · a v3 vége után indul" : ""));
        lines.Add($"Kötegek: {done}/{plan.Count} · klipek: {clipsDone}/{clips}");
        var cur = Current(root);
        if (cur.Length > 0) lines.Add("Épp: " + cur);
        var failedB = Directory.Exists(Path.Combine(root, "batches")) ? Directory.GetFiles(Path.Combine(root, "batches"), "*.failed", SearchOption.AllDirectories).Select(f => Path.GetFileName(Path.GetDirectoryName(f)) + "/" + Path.GetFileNameWithoutExtension(f)).ToList() : new();
        if (failedB.Count > 0) lines.Add("Hibás lépés: " + string.Join(", ", failedB.Take(8)));
        if (lastErr.Length > 0) lines.Add("Utolsó hiba: " + (lastErr.Length > 200 ? lastErr[..200] : lastErr));
        foreach (var g in plan.GroupBy(b => b.Speaker).OrderBy(g => g.Key))
        {
            string Cell(int ph)
            {
                var bs = g.Where(b => Phase(b) == ph).ToList();
                return bs.Count == 0 ? "–" : $"{bs.Count(Ready)}/{bs.Count}";
            }
            rows.Add(key == "v3" ? new[] { g.Key, Cell(1), Cell(2), Cell(3) } : new[] { g.Key, $"{g.Count(Ready)}/{g.Count()} köteg", $"{g.Where(Ready).Sum(b => b.Ids.Length)}/{g.Sum(b => b.Ids.Length)} klip" });
        }
        if (extra is not null) lines.AddRange(extra);
        return new Sec(key, title, state, summary, lines, rows.Count > 0 ? new Table(key == "v3" ? new[] { "Beszélő", "1. fázis (normál)", "2. fázis (MvM saját szöveg)", "3. fázis (származtatott MvM)" } : new[] { "Beszélő", "Kötegek", "Klipek" }, rows) : null);
    }

    Sec Repair()
    {
        var rstate = Path.Combine(_p.State, "repair", "r1");
        var root = Path.Combine(_p.Data, "v3r1");
        var plan = LoadPlan(Path.Combine(rstate, "plan.json"));
        var extra = new List<string>();
        // duplicated-sentence guard: how many takes were set aside (cached, gate.json files are big)
        int dups, gates;
        lock (_lock)
        {
            if ((DateTime.UtcNow - _dupCache.At).TotalSeconds > 60)
            {
                var d = 0; var g = 0;
                if (Directory.Exists(Path.Combine(root, "batches")))
                    foreach (var f in Directory.GetFiles(Path.Combine(root, "batches"), "gate.json", SearchOption.AllDirectories))
                    {
                        g++;
                        try { d += System.Text.RegularExpressions.Regex.Matches(File.ReadAllText(f), "\"verdict\": \"dup\"").Count; } catch { }
                    }
                _dupCache = (DateTime.UtcNow, d, g);
            }
            (dups, gates) = (_dupCache.Dups, _dupCache.Files);
        }
        extra.Add($"Duplikált mondat elleni védelem: {dups} take félretéve ({gates} kötegben mérve); az ilyen take nem kap RVC-t és nem látszik");
        var repaired = _catalog.Clips().Count(c => c.Repair.Length > 0);
        extra.Add($"Javított klip a dashboardon (🔧): {repaired} · szürke (meghallgatásra vár), kikerült az Elutasitott listából");
        var sec = PipelineSection("r1", "R1 javító kör (22 take / klip: 10 új szöveg × 2 hangulat + a régi szöveg kétféleképpen)", rstate, root, "run.repair_main", Path.Combine(rstate, "plan.json"), extra.ToArray());
        // ETA from the first batch directory's age and the share of clips done
        var armedFile = Path.Combine(rstate, "ARMED");                 // written at every (re)start: the run's start time
        var started = File.Exists(armedFile) ? File.GetLastWriteTimeUtc(armedFile) : DateTime.MaxValue;
        var clipsDone = plan.Where(b => File.Exists(Path.Combine(root, "batches", b.Id, "ready.done"))).Sum(b => b.Ids.Length);
        var clips = plan.Sum(b => b.Ids.Length);
        if (started != DateTime.MaxValue && clipsDone > 0 && sec.State == "run")
        {
            var el = (DateTime.UtcNow - started).TotalHours;
            sec.Lines.Add($"Becslés: az indítás óta {el:0.#} óra telt el, a hátralévő {clips - clipsDone} klip az eddigi tempóval kb. {el * (clips - clipsDone) / clipsDone:0.#} óra (a tervben lévő klipekre; az újonnan megírtak hozzáadódnak; a tempó az első kötegek után pontosodik)");
        }
        return sec;
    }

    Sec Authoring(string round = "r1")
    {
        var authDir = Path.Combine(_p.Root, "translation", round == "r1" ? "repair_r1" : "repair_u1");
        var batchDir = Path.Combine(_p.Root, "agent", "repair", round, "batches");
        var totals = new SortedDictionary<string, int>();
        if (Directory.Exists(batchDir))
            foreach (var f in Directory.GetFiles(batchDir, "*.txt"))
            {
                var sp = Path.GetFileName(f).Split('.')[0];
                totals[sp] = totals.GetValueOrDefault(sp) + File.ReadLines(f).Count(l => l.Trim().Length > 0);
            }
        var done = new Dictionary<string, int>();
        if (Directory.Exists(authDir))
            foreach (var f in Directory.GetFiles(authDir, "*.tsv"))
            {
                var sp = Path.GetFileName(f).Split('.')[0];
                done[sp] = done.GetValueOrDefault(sp) + File.ReadLines(f).Count(l => l.Length > 0 && !l.StartsWith("id\t") && !l.StartsWith('#'));
            }
        var rows = totals.Select(kv => new[] { kv.Key, $"{done.GetValueOrDefault(kv.Key)}/{kv.Value}", done.GetValueOrDefault(kv.Key) >= kv.Value ? "kész" : "folyamatban / vár" }).ToList();
        var d = done.Values.Sum(); var t = totals.Values.Sum();
        var title = round == "r1" ? "R1 szerzés (új szövegek: 10 változat × 2 hangulat soronként; Claude / DeepSeek / Qwen sáv)"
            : "U1 szerzés: egyedi szövegek az elfogadott, de duplikált vagy tik-szavas klipekhez (a zárolt klipek érintetlenek, a renderelés az owner szavára)";
        var note = round == "r1" ? "A javító kör csak a commitolt, hibátlan (repair_check 0 hiba) fájlokat használja." : "Kiválasztás: python -m run.repair_u_select (468 duplikátum + 256 tik-szó). A renderelés és a zárolás-feloldás később, az owner jóváhagyásával.";
        return new Sec(round == "r1" ? "authoring" : "authoring_u1", title, d >= t ? "ok" : (d > 0 ? "run" : "todo"), $"{d}/{t} sor megírva", new() { note }, new Table(new[] { "Beszélő", "Megírt sor", "Állapot" }, rows));
    }

    Sec Review()
    {
        var finals = _store.Finals(); var rejects = _store.Rejects(); var fix = _store.FixRequests();
        var acc = finals.Values.Count(f => f.Source == "accepted"); var keep = finals.Values.Count(f => f.Source == "keep_original");
        var all = _store.All().Values;
        var lines = new List<string> {
            $"Véglegesített (zárolt): {finals.Count} = {acc} magyar elfogadott + {keep} angol marad",
            $"Elutasított, javításra váró: {rejects.Count} · szöveges javítási kérés: {fix.Count}",
            $"Verdiktek összesen: {all.Count(v => v.Value == "accept")} elfogadva · {all.Count(v => v.Value == "reject")} elutasítva"};
        var rows = finals.Values.GroupBy(f => f.Speaker).OrderBy(g => g.Key).Select(g => new[] { g.Key, g.Count(f => f.Source == "accepted").ToString(), g.Count(f => f.Source == "keep_original").ToString(), rejects.Values.Count(r => r.Speaker == g.Key).ToString() }).ToList();
        return new Sec("review", "Review (az owner döntései)", "ok", $"{acc} magyar végleges · {rejects.Count} javításra vár", lines, new Table(new[] { "Beszélő", "Magyar végleges", "Angol marad", "Javításra vár" }, rows));
    }

    Sec Generations()
    {
        var preview = Path.Combine(_p.Data, "preview");
        var manifest = ReadJson(Path.Combine(preview, "boosted", "manifest.json"));
        var boosted = Directory.Exists(Path.Combine(preview, "boosted")) ? Directory.GetFiles(Path.Combine(preview, "boosted"), "*.wav").Length : 0;
        var bm = Path.Combine(preview, "boosted", "manifest.json");
        var filter = ""; if (manifest is { ValueKind: JsonValueKind.Object } m) foreach (var e in m.EnumerateObject()) { filter = Str(e.Value, "filter"); break; }
        var build = ReadJson(Path.Combine(preview, "finals", "build.json"));
        var gameTf = _p.GameVpk.Length > 0 ? Path.GetDirectoryName(_p.GameVpk) ?? "" : "";
        var inst = gameTf.Length > 0 ? ReadJson(Path.Combine(gameTf, "custom", "tf2hu_preview_vo", "tf2hu_manifest.json")) : null;
        var instFile = gameTf.Length > 0 ? Path.Combine(gameTf, "custom", "tf2hu_preview_vo", "tf2hu_manifest.json") : "";
        var acc = _store.Finals().Values.Count(f => f.Source == "accepted");
        var lines = new List<string> {
            $"1. generáció (baseline): {acc} nyers elfogadott master (zárolt, soha nem módosul): $DATA/v3/mastered/…",
            $"2. generáció (utófeldolgozott): {boosted} másolat · szűrő: {(filter.Length > 0 ? filter : "–")}" + (File.Exists(bm) ? $" · készült: {Ago(File.GetLastWriteTimeUtc(bm))}" : ""),
            "Szabály: a 2. generáció mindig az 1. generációból készül, újrafuttatáskor az előző 2. generáció felülíródik (törlődik).",
            BaselineLine(filter),
            $"Visszhang (mapping/gen2_effects.json, a baseline hangerő + basszus fölött): {EchoClips()} klipen van · beszélők: administrator, bombinomicon, redmond, blutarch, mann_brothers",
            build is null ? "Preview csomag: még nincs build.json" : $"Preview csomag: {Str(build, "generation")}. generáció, {Str(build, "files")} fájl · {Str(build, "at")}",
            inst is null ? "Játékba telepítve: nincs / nem olvasható" : $"Játékba telepítve: igen (tf2hu_preview_vo) · telepítve: {(File.Exists(instFile) ? Ago(File.GetLastWriteTimeUtc(instFile)) : "?")}"};
        return new Sec("gen", "Hangminőség: 1. gen (nyers) és 2. gen (hangerő + basszus), preview a játékban", boosted > 0 ? "ok" : "todo", $"2. gen: {boosted} klip", lines, null);
    }

    /// <summary>The owner-approved 2nd-gen baseline (mapping/gen2_baseline.json) and whether the current 2nd gen equals it.</summary>
    string BaselineLine(string filter)
    {
        var j = ReadJson(Path.Combine(_p.Root, "mapping", "gen2_baseline.json"));
        if (j is null) return "Baseline: nincs rögzítve";
        double.TryParse(Str(j, "gain"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var g);
        double.TryParse(Str(j, "bass_db"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var b);
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        var same = filter.StartsWith($"volume={g.ToString("0.###", inv)},bass=g={b.ToString("0.###", inv)}:");
        return $"Baseline (owner jóváhagyta {Str(j, "approved_at")}): hangerő ×{g.ToString("0.00", inv)}, basszus +{b.ToString("0.#", inv)} dB · a jelenlegi 2. gen {(same ? "ezzel egyezik" : "ELTÉR a baseline-tól")}; további kísérletek ebből indulnak, mindig az 1. genből";
    }

    int EchoClips()
    {
        var m = ReadJson(Path.Combine(_p.Data, "preview", "boosted", "manifest.json"));
        return m is { ValueKind: JsonValueKind.Object } o ? o.EnumerateObject().Count(e => Str(e.Value, "filter").Contains("aecho")) : 0;
    }

    Sec Audits()
    {
        var dir = Path.Combine(_p.State, "audit");
        var lines = new List<string>();
        var dupFile = Path.Combine(dir, "dups_by_speaker.tsv");
        var rows = new List<string[]>();
        if (File.Exists(dupFile))
        {
            var recs = Tsv.Read(dupFile);
            lines.Add($"Egyediségi elemzés (beszélőn belüli azonos szövegű elfogadott klipek): {recs.Count} csoport, {recs.Sum(r => int.TryParse(r.GetValueOrDefault("group_size"), out var n) ? n - 1 : 0)} klip a csoportok első eleme után · készült: {Ago(File.GetLastWriteTimeUtc(dupFile))}");
            rows = recs.GroupBy(r => r.GetValueOrDefault("speaker", "")).OrderByDescending(g => g.Sum(r => int.TryParse(r.GetValueOrDefault("group_size"), out var n) ? n - 1 : 0))
                .Select(g => new[] { g.Key, g.Count().ToString(), g.Sum(r => int.TryParse(r.GetValueOrDefault("group_size"), out var n) ? n - 1 : 0).ToString() }).ToList();
        }
        else lines.Add("Egyediségi elemzés: még nem futott (python -m run.accepted_audit)");
        var wf = Path.Combine(dir, "overused_words.tsv");
        if (File.Exists(wf))
        {
            var top = Tsv.Read(wf).Take(8).Select(r => $"{r.GetValueOrDefault("word")} ({r.GetValueOrDefault("lines")} sor, {r.GetValueOrDefault("speakers")} beszélő)");
            lines.Add("Beszélők közti szóismétlés, legtöbbet használt szavak: " + string.Join(", ", top) + $" · {Tsv.Read(wf).Count} szó a listán");
        }
        lines.Add("Terv: a duplikátumok és a közös szótikek javítása külön menetben, owner jóváhagyásával (lásd: Tervezett feladatok).");
        return new Sec("audit", "Elemzések: egyediség beszélőn belül, szóismétlés beszélők közt", File.Exists(dupFile) ? "wait" : "todo", File.Exists(dupFile) ? "elemzés kész, javítás tervezett" : "nem futott", lines, rows.Count > 0 ? new Table(new[] { "Beszélő", "Duplikált csoport", "Felesleges klip" }, rows) : null);
    }

    Sec Plan()
    {
        var f = Path.Combine(_p.Root, "agent", "plan_items.tsv");
        var rows = File.Exists(f) ? Tsv.Read(f).Select(r => new[] { r.GetValueOrDefault("id", ""), r.GetValueOrDefault("title", ""), r.GetValueOrDefault("status", "") switch { "done" => "kész", "doing" => "folyamatban", "todo" => "tervezett", "wait" => "vár", "blocked" => "blokkolt", var x => x }, r.GetValueOrDefault("note", "") }).ToList() : new();
        var open = rows.Count(r => r[2] != "kész");
        return new Sec("plan", "Tervezett és folyamatban lévő feladatok", open == 0 ? "ok" : "run", $"{rows.Count(r => r[2] == "folyamatban")} folyamatban · {rows.Count(r => r[2] is "tervezett" or "vár")} vár/tervezett · {rows.Count(r => r[2] == "kész")} kész", new(), new Table(new[] { "#", "Feladat", "Állapot", "Megjegyzés" }, rows));
    }

    public object Snapshot()
    {
        var secs = new List<Sec>();
        var v3mk = Path.Combine(_p.State, "v3");
        secs.Add(Repair());
        var u1mk = Path.Combine(_p.State, "repair", "u1");
        var u1staged = _catalog.Clips().Count(c => c.U1Takes is { Count: > 0 });
        secs.Add(PipelineSection("u1", "U1 renderelés (új szövegek a zárolt klipekhez, külön gyökér $DATA/v3u1)", u1mk, Path.Combine(_p.Data, "v3u1"), "run.repair_main", Path.Combine(u1mk, "plan.json"),
            new[] { $"Zárolt klip U1 jelölttel a dashboardon (🆕 U1): {u1staged} · a zárolt take, a verdiktek és a finals érintetlenek, az owner később dönt" }));
        secs.Add(Authoring());
        secs.Add(Authoring("u1"));
        secs.Add(PipelineSection("v3", "v3 pipeline (1. normál, 2. MvM saját szöveg, 3. származtatott MvM)", v3mk, Path.Combine(_p.Data, "v3"), "run.v3_main", Path.Combine(v3mk, "plan.json"),
            new[] { "A 3. fázis (./v3.sh derive) csak akkor indulhat, ha minden elutasított klip ki van javítva (kódból kikényszerítve)." }));
        secs.Add(Review());
        secs.Add(Generations());
        secs.Add(Audits());
        secs.Add(Plan());
        var logs = new Dictionary<string, List<string>> { ["repair"] = Tail("/tmp/repair_autopilot.log", 8), ["v3"] = Tail("/tmp/v3_autopilot.log", 8) };
        return new { now = DateTime.Now.ToString("HH:mm:ss"), gpu = _status.Gpu(), sections = secs, logs };
    }
}
