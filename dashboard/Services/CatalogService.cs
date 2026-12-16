using System.Security.Cryptography;
using System.Text;
using Tf2hu.Dashboard.Models;

namespace Tf2hu.Dashboard.Services;

/// <summary>The reviewable clips (rule tts / rvc_only with at least one produced Hungarian variant), cached for 20 s.</summary>
public class CatalogService
{
    // review v2 plays en + hu; owner 2026-12-12: K-O (the five original takes, "Eredeti 1-5") are
    // NOT played - only the A-J fix takes (a finalized K-O take still plays through `found`)
    /// <summary>The take labels K-T that only a repair round (candidates.json entry with "repair") plays; in v3 K-O are hidden originals.</summary>
    public static readonly string[] RepairVariants = { "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V" };
    public static readonly string[] Variants = { "original", "tts", "rvc", "isolated", "mastered", "pack", "en", "hu", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "gen2" };
    const string VoPrefix = "sound/vo/";
    readonly DashboardPaths _p;
    readonly MetricsService _m;
    readonly ReviewStore _store;
    readonly object _lock = new();
    DateTime _at = DateTime.MinValue;
    List<Clip> _clips = new();
    Dictionary<string, Dictionary<string, string>> _files = new();
    Dictionary<string, System.Text.Json.JsonElement> _cands = new();

    public CatalogService(DashboardPaths p, MetricsService m, ReviewStore store) => (_p, _m, _store) = (p, m, store);

    /// <summary>The planned A..J takes of one clip (Drama 3 input, machine transcript, gate result): the variants list of the rejected view.</summary>
    public List<TakeDetail> TakeDetails(string id)
    {
        Load(false);
        var result = new List<TakeDetail>();
        if (!_cands.TryGetValue(id, out var ce) || !ce.TryGetProperty("takes", out var tk) || tk.ValueKind != System.Text.Json.JsonValueKind.Array) return result;
        _files.TryGetValue(id, out var f);
        foreach (var t in tk.EnumerateArray())
        {
            var label = t.TryGetProperty("label", out var l) ? l.GetString() ?? "" : "";
            var last = ce.TryGetProperty("repair", out var rp0) && rp0.ValueKind == System.Text.Json.JsonValueKind.String ? 'V' : 'J';   // a repair round (R1) renders up to 22 takes A-V
            if (label.Length != 1 || label[0] < 'A' || label[0] > last) continue;
            if (last == 'V' && !(t.TryGetProperty("wav", out var w0) && File.Exists(w0.GetString() ?? ""))) continue;   // a repair take that was set aside (repeated sentence) has no audio: never listed
            result.Add(new TakeDetail(label,
                t.TryGetProperty("text", out var tx) ? tx.GetString() ?? "" : "",
                t.TryGetProperty("hyp", out var h) ? h.GetString() ?? "" : "",
                t.TryGetProperty("passes", out var ps) && ps.ValueKind == System.Text.Json.JsonValueKind.True,
                f is not null && f.ContainsKey(label)));
        }
        return result;
    }

    /// <summary>{label: the Drama 3 input of that take} of every take in the clip's candidates.json entry (all labels, also K-T).</summary>
    public Dictionary<string, string> TakeTexts(string id)
    {
        Load(false);
        var res = new Dictionary<string, string>();
        if (!_cands.TryGetValue(id, out var ce) || !ce.TryGetProperty("takes", out var tk) || tk.ValueKind != System.Text.Json.JsonValueKind.Array) return res;
        foreach (var t in tk.EnumerateArray())
        {
            var label = t.TryGetProperty("label", out var l) ? l.GetString() ?? "" : "";
            if (ce.TryGetProperty("repair", out var rpx) && rpx.ValueKind == System.Text.Json.JsonValueKind.String && !(t.TryGetProperty("wav", out var wx) && File.Exists(wx.GetString() ?? ""))) continue;   // set-aside repair take
            if (label.Length == 1 && t.TryGetProperty("text", out var tx)) res[label] = tx.GetString() ?? "";
        }
        return res;
    }

    // ---- U1 candidates (staged new-text takes of locked clips): $STATE/repair/u1/candidates.json, read-only, never touches finals/verdicts
    public record U1Take(string Label, string Text, string Hyp, bool Pass, string Wav);
    public record U1Entry(string Installed, List<U1Take> Takes);
    DateTime _u1At = DateTime.MinValue; Dictionary<string, U1Entry> _u1 = new();

    /// <summary>The staged U1 takes per clip id, cached by the file's mtime; tolerant to a missing / invalid file; takes without a wav on disk are dropped.</summary>
    Dictionary<string, U1Entry> U1Entries()
    {
        lock (_lock)
        {
            var file = Path.Combine(_p.State, "repair", "u1", "candidates.json");
            var stamp = File.Exists(file) ? File.GetLastWriteTimeUtc(file) : DateTime.MinValue;
            if (stamp == _u1At && _u1At != DateTime.MinValue) { }
            else if (stamp == DateTime.MinValue) { _u1 = new(); _u1At = DateTime.MinValue; }
            else
            {
                var res = new Dictionary<string, U1Entry>();
                try
                {
                    foreach (var e in System.Text.Json.JsonDocument.Parse(File.ReadAllText(file)).RootElement.EnumerateObject())
                    {
                        if (e.Value.ValueKind != System.Text.Json.JsonValueKind.Object || !e.Value.TryGetProperty("takes", out var tk) || tk.ValueKind != System.Text.Json.JsonValueKind.Array) continue;
                        var takes = new List<U1Take>();
                        foreach (var t in tk.EnumerateArray())
                        {
                            if (t.ValueKind != System.Text.Json.JsonValueKind.Object) continue;
                            string S(string n) => t.TryGetProperty(n, out var v) && v.ValueKind == System.Text.Json.JsonValueKind.String ? v.GetString() ?? "" : "";
                            var label = S("label"); var wav = S("wav");
                            if (label.Length != 1 || wav.Length == 0 || !File.Exists(wav)) continue;   // a set-aside take has no audio: never listed
                            takes.Add(new U1Take(label, S("text"), S("hyp"), t.TryGetProperty("passes", out var ps) && ps.ValueKind == System.Text.Json.JsonValueKind.True, wav));
                        }
                        if (takes.Count > 0) res[e.Name] = new U1Entry(e.Value.TryGetProperty("installed", out var ins) && ins.ValueKind == System.Text.Json.JsonValueKind.String ? ins.GetString() ?? "" : "", takes);
                    }
                }
                catch (System.Text.Json.JsonException) { res = new(); }
                (_u1, _u1At) = (res, stamp);
            }
            return _u1;
        }
    }

    /// <summary>The U1 takes of one clip (text of the new sentence, machine hearing, gate result) for the card of the locked view.</summary>
    public List<object> U1Details(string id)
    {
        Load(false);
        var res = new List<object>();
        if (!U1Entries().TryGetValue(id, out var ue)) return res;
        _files.TryGetValue(id, out var f);
        foreach (var t in ue.Takes) res.Add(new { label = t.Label, text = t.Text, hyp = t.Hyp, pass = t.Pass, hasAudio = f is not null && f.ContainsKey("u1:" + t.Label) });
        return res;
    }

    DateTime _postAt = DateTime.MinValue; Dictionary<string, string> _post = new();

    /// <summary>What post-processing generation 2 applied to this clip's accepted take (parsed from preview/boosted/manifest.json), null when it has none.</summary>
    public object? PostProcess(string id)
    {
        var mf = Path.Combine(_p.Data, "preview", "boosted", "manifest.json");
        if (!File.Exists(mf)) return null;
        lock (_lock)
        {
            if (File.GetLastWriteTimeUtc(mf) != _postAt)
            {
                _post = new();
                try { foreach (var e in System.Text.Json.JsonDocument.Parse(File.ReadAllText(mf)).RootElement.EnumerateObject()) _post[e.Name] = e.Value.TryGetProperty("filter", out var f) ? f.GetString() ?? "" : ""; }
                catch (System.Text.Json.JsonException) { }
                _postAt = File.GetLastWriteTimeUtc(mf);
            }
        }
        if (!_post.TryGetValue(id, out var filter) || filter.Length == 0 || !File.Exists(Path.Combine(_p.Data, "preview", "boosted", id + ".wav"))) return null;
        double Num(string pat) { var m = System.Text.RegularExpressions.Regex.Match(filter, pat); return m.Success ? double.Parse(m.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture) : 0; }
        return new { filter, gain = Num(@"volume=([\d.]+)"), bassDb = Num(@"bass=g=([\d.\-]+)"), bassHz = Num(@":f=([\d.]+)"), limit = Num(@"limit=([\d.]+)"), echo = System.Text.RegularExpressions.Regex.Match(filter, @"aecho=[^,]+").Value, at = File.GetLastWriteTimeUtc(Path.Combine(_p.Data, "preview", "boosted", id + ".wav")).ToString("o") };
    }

    public Clip? Find(string id) => Clips().FirstOrDefault(c => c.Id == id);

    public List<Clip> Clips(bool fresh = false) { Load(fresh); return _clips; }

    /// <summary>Absolute path of one variant; only paths the catalog found (no path traversal).</summary>
    public string? AudioFile(string id, string variant)
    {
        Load(false);
        return _files.TryGetValue(id, out var v) && v.TryGetValue(variant, out var path) && File.Exists(path) ? path : null;
    }

    void Load(bool fresh)
    {
        lock (_lock)
        {
            if (!fresh && (DateTime.UtcNow - _at).TotalSeconds < 20 && _clips.Count > 0) return;
            var english = Tsv.Read(Path.Combine(_p.State, "english.tsv"))
                .Where(r => r.GetValueOrDefault("path", "").Trim().Length > 0)
                .GroupBy(r => r["path"].Trim()).ToDictionary(g => g.Key, g => g.First().GetValueOrDefault("english", "").Trim());
            // review v2: copy rows are hidden, except the machine keep-English suggestions (quick check list)
            var suggested = Tsv.Read(Path.Combine(_p.Root, "mapping", "keep_original.tsv"))
                .Where(r => r.GetValueOrDefault("note", "").StartsWith("machine suggestion")).Select(r => r.GetValueOrDefault("path", "").Trim()).ToHashSet();
            var wflags = Tsv.Read(Path.Combine(_p.ReviewDir, "word_flags.tsv"))
                .GroupBy(r => r.GetValueOrDefault("id", "")).ToDictionary(g => g.Key, g =>
                {
                    var r = g.First(); var words = r.GetValueOrDefault("words", ""); var heard = r.GetValueOrDefault("heard", "");
                    return heard.Length > 0 ? $"{words} | {heard}".Trim(' ', '|') : words;
                });
            var preview = Path.Combine(_p.Data, "out", "preview");
            // loudness per clip (run.preview_master table of the pack the dashboard plays): baseline = the English original
            static double? Num(string v) => double.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var d) ? d : null;
            var voice = Tsv.Read(Path.Combine(_p.ReviewDir, "voice_metrics.tsv"))   // run.voice_metrics: pitch + low-band vs the original
                .GroupBy(r => r.GetValueOrDefault("id", "")).ToDictionary(g => g.Key, g => g.First());
            // review v2: every candidate of a fix round (run.apply_review candidates) -> variants A..J (pipeline v3: 10 takes)
            var cands = new Dictionary<string, System.Text.Json.JsonElement>();
            var cpath = Path.Combine(_p.ReviewDir, "candidates.json");
            if (File.Exists(cpath))
                try { foreach (var p in System.Text.Json.JsonDocument.Parse(File.ReadAllText(cpath)).RootElement.EnumerateObject()) cands[p.Name] = p.Value.Clone(); }
                catch (System.Text.Json.JsonException) { }
            var ttsInput = Tsv.Read(Path.Combine(_p.ReviewDir, "tts_input.tsv"))   // run.tts_inputs: exactly what Drama 3 receives
                .GroupBy(r => r.GetValueOrDefault("id", "")).ToDictionary(g => g.Key, g => g.First().GetValueOrDefault("tts_input", ""));
            var loud = Tsv.Read(Path.Combine(preview, "src_current_table.tsv"))
                .GroupBy(r => r.GetValueOrDefault("path", "")).ToDictionary(g => g.Key, g => g.First());
            var u1all = U1Entries();
            var clips = new List<Clip>();
            var files = new Dictionary<string, Dictionary<string, string>>();
            var fin = _store.Finals();
            foreach (var row in Tsv.Read(Path.Combine(_p.State, "lines.tsv")))
            {
                var rule = row.GetValueOrDefault("rule", "");
                var path = row.GetValueOrDefault("path", "").Trim();
                var id = RowKey(row.GetValueOrDefault("id", ""), path);
                var isFinal = fin.ContainsKey(id);
                var keepOriginal = rule == "copy" && suggested.Contains(row.GetValueOrDefault("path", "").Trim());
                if (rule != "tts" && rule != "rvc_only" && !keepOriginal && !isFinal) continue;   // other copy rows are untouched originals nobody reviews
                var rel = RelativeClip(path);
                if (rel is null) continue;
                var speaker = row.GetValueOrDefault("speaker", "");
                var found = new Dictionary<string, string>();
                void Add(string name, string file) { if (File.Exists(file)) found[name] = file; }
                Add("original", Path.Combine(_p.Data, "input", path));
                Add("tts", Path.Combine(_p.Data, "tts", speaker, rel + ".wav"));
                Add("rvc", Path.Combine(_p.Data, "converted", speaker, rel + ".wav"));
                Add("isolated", Path.Combine(_p.Data, "final", speaker, rel + ".wav"));
                Add("mastered", Path.Combine(_p.Data, "mastered", speaker, rel + ".wav"));
                Add("pack", Path.Combine(_p.Data, "pack", path));
                Add("gen2", Path.Combine(_p.Data, "preview", "boosted", id + ".wav"));   // generation 2: the post-processed copy of the accepted take (run.boost_finals); generation 1 = the locked master
                if (found.TryGetValue("original", out var orig)) found["en"] = orig;           // the untouched original = the loudness baseline
                Add("hu", Path.Combine(preview, "tf2hu_hungarian_vo", path));            // the newest preview pack = what the game plays
                Add("hu", Path.Combine(preview, "src_current", speaker, rel + ".wav"));   // the newest mastered take (no game pack is built any more)
                if (keepOriginal) found = found.Where(kv => kv.Key is "original" or "en").ToDictionary(kv => kv.Key, kv => kv.Value);   // the English original is the deliverable
                List<string>? u1Takes = null; var u1Installed = "";
                if (u1all.TryGetValue(id, out var u1e))
                {
                    u1Takes = new();
                    foreach (var t in u1e.Takes) { found["u1:" + t.Label] = t.Wav; u1Takes.Add(t.Label); }
                    u1Installed = u1e.Installed;
                }
                var repair = cands.TryGetValue(id, out var re0) && re0.TryGetProperty("repair", out var rp1) && rp1.ValueKind == System.Text.Json.JsonValueKind.String ? rp1.GetString() ?? "" : "";
                var hasCandidates = cands.ContainsKey(id);   // pipeline v3: the takes live in candidates.json (old roots are empty after the reset)
                if (keepOriginal) { }
                else if (!isFinal && !found.Keys.Any(k => k is "tts" or "rvc" or "isolated" or "mastered" or "pack") && !hasCandidates) continue;
                List<string>? takes = null; string installed = "", takeInfo = "";
                if (!keepOriginal && cands.TryGetValue(id, out var ce) && ce.TryGetProperty("takes", out var tk))
                {
                    takes = new();
                    var info = new List<string>();
                    string? firstText = null;
                    foreach (var t in tk.EnumerateArray())
                    {
                        var label = t.GetProperty("label").GetString() ?? "";
                        var wav = t.GetProperty("wav").GetString() ?? "";
                        if (repair.Length > 0 && !File.Exists(wav)) continue;                          // a set-aside repair take (repeated sentence): not listed anywhere
                        if (label.Length == 1 && File.Exists(wav)) { found[label] = wav; takes.Add(label); }
                        var txt = t.TryGetProperty("text", out var tx) ? tx.GetString() ?? "" : "";
                        var swapped = txt.Length > 0 && firstText is not null && txt != firstText;   // pipeline v3: F-J carry the word-swapped text
                        firstText ??= txt;
                        var pass = t.TryGetProperty("passes", out var ps) && ps.ValueKind == System.Text.Json.JsonValueKind.True ? " ✓" : "";
                        info.Add($"{label}{pass}{(swapped ? $" «{txt}»" : "")}: {(t.TryGetProperty("hyp", out var h) ? h.GetString() : "")}");
                    }
                    installed = ce.TryGetProperty("installed", out var ins) ? ins.GetString() ?? "" : "";
                    takeInfo = string.Join(" · ", info);
                }
                files[id] = found;
                var sum = _m.Summary(id);
                // owner 2026-12-12: the two-voice Mann Brothers dialogue has no single pitch: the
                // single-voice metrics (f0 ratio, low band, thin) misfire there, like the word flags.
                var twoVoice = speaker == "mann_brothers";
                var vm = twoVoice ? null : voice.GetValueOrDefault(id);
                clips.Add(new Clip(id, speaker, path, row.GetValueOrDefault("category", ""), rule, row.GetValueOrDefault("tags", ""),
                    row.GetValueOrDefault("hungarian", ""), english.GetValueOrDefault(path, ""),
                    row.GetValueOrDefault("original_duration_sec", ""), path.Contains("/mvm/"),
                    Variants.Concat(repair.Length > 0 ? RepairVariants : Array.Empty<string>()).Where(found.ContainsKey).ToList(), sum.Engine, sum.Gate, sum.Wer, sum.Cls,
                    // owner 2026-12-12: the Mann Brothers clips are two-voice dialogue; the word flags come
                    // from single-voice ASR of mixed audio and misfire ("DUPLÁZOTT?", "mann->man").
                    twoVoice ? "" : wflags.GetValueOrDefault(id, ""), keepOriginal,
                    HuSeconds(Path.Combine(preview, "src_current", speaker, rel + ".wav")),
                    loud.TryGetValue(path, out var lr) ? Num(lr.GetValueOrDefault("en_lufs", "")) : null,
                    loud.TryGetValue(path, out lr) ? Num(lr.GetValueOrDefault("lufs_out", "")) : null,
                    loud.TryGetValue(path, out lr) ? Num(lr.GetValueOrDefault("tp_out", "")) : null,
                    vm is null ? null : Num(vm.GetValueOrDefault("semitones", "")),
                    vm is null ? null : Num(vm.GetValueOrDefault("low_en", "")),
                    vm is null ? null : Num(vm.GetValueOrDefault("low_hu", "")),
                    vm is not null && vm.GetValueOrDefault("thin", "") == "1",
                    takes, installed, takeInfo, ttsInput.GetValueOrDefault(id, row.GetValueOrDefault("tts_text", "")), repair, u1Takes, u1Installed));
            }
            (_clips, _files, _cands, _at) = (clips, files, cands, DateTime.UtcNow);
        }
    }

    /// <summary>Length of the mastered HU clip (48 kHz mono PCM16 WAV written by run.preview_master); null when absent.</summary>
    static double? HuSeconds(string wav)
    {
        var f = new FileInfo(wav);
        return f.Exists && f.Length > 44 ? Math.Round((f.Length - 44) / 96000.0, 3) : null;
    }

    /// <summary>Same as run.tts_batch.relative_clip: clip path without the sound/vo/ prefix and the extension; null when unsafe.</summary>
    static string? RelativeClip(string pathText)
    {
        var t = pathText.Trim().Replace('\\', '/');
        while (t.StartsWith("./")) t = t[2..];
        if (t.StartsWith(VoPrefix)) t = t[VoPrefix.Length..];
        if (t.Length == 0 || t.Split('/').Any(p => p is ".." or ".")) return null;
        var dot = t.LastIndexOf('.');
        return dot > t.LastIndexOf('/') + 0 && dot > 0 ? t[..dot] : t;
    }

    /// <summary>Same as run.tts_batch.row_key: the id, or NS-&lt;sha1(path)[:10]&gt; for the rows without one.</summary>
    static string RowKey(string id, string path)
    {
        id = id.Trim();
        if (id.Length > 0) return id;
        if (path.Length == 0) return "";
        return "NS-" + Convert.ToHexString(SHA1.HashData(Encoding.UTF8.GetBytes(path))).ToLowerInvariant()[..10];
    }
}
