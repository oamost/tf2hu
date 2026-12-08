using System.Globalization;
using System.Text.Json;

namespace Tf2hu.Dashboard.Services;

/// <summary>Per-clip measurements from the pipeline tables (tts_verify, pron_check, fallback_run, gap_compact, rvc_prosody, mastering,
/// timing_report) and the engine of the FINAL Hungarian take (Drama 3 or the F5 fallback).  Cached for 20 s.</summary>
public class MetricsService
{
    readonly DashboardPaths _p;
    readonly object _lock = new();
    DateTime _at = DateTime.MinValue;
    Dictionary<string, List<Dictionary<string, string>>> _verify = new();
    Dictionary<string, Dictionary<string, string>> _pron = new(), _gap = new(), _rvc = new(), _master = new(), _timing = new();
    Dictionary<string, List<Dictionary<string, string>>> _f5 = new();
    Dictionary<string, string> _params = new();

    public MetricsService(DashboardPaths p) => _p = p;

    static double? D(string? s) => double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : null;
    static int? I(string? s) => int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) ? v : null;

    void Load()
    {
        lock (_lock)
        {
            // "loaded" is decided by the timestamp, NOT by _verify being non-empty: with no Whisper-gate tables (the clean slate moved
            // state/tts_verify away) the old test never held, so every Summary() call of every clip re-read all metric files (60-120 s per list)
            if (_at != DateTime.MinValue && (DateTime.UtcNow - _at).TotalSeconds < 20) return;
            var verify = new Dictionary<string, List<Dictionary<string, string>>>();
            var f5 = new Dictionary<string, List<Dictionary<string, string>>>();
            Dictionary<string, Dictionary<string, string>> Last(string dir)
            {
                var d = new Dictionary<string, Dictionary<string, string>>();
                var full = Path.Combine(_p.State, dir);
                if (Directory.Exists(full))
                    foreach (var f in Directory.GetFiles(full, "*.tsv"))
                    {
                        if (Path.GetFileName(f).Contains(".scan") || Path.GetFileName(f).Contains(".asr")) continue;
                        foreach (var r in Tsv.Read(f)) if (r.GetValueOrDefault("id", "").Length > 0) d[r["id"]] = r;
                    }
                return d;
            }
            var vdir = Path.Combine(_p.State, "tts_verify");
            if (Directory.Exists(vdir))
                foreach (var f in Directory.GetFiles(vdir, "*.tsv"))
                    foreach (var r in Tsv.Read(f))
                    {
                        var id = r.GetValueOrDefault("id", ""); if (id.Length == 0) continue;
                        if (!verify.TryGetValue(id, out var l)) verify[id] = l = new();
                        l.Add(r);
                    }
            var fdir = Path.Combine(_p.State, "fallback_run");
            if (Directory.Exists(fdir))
                foreach (var f in Directory.GetFiles(fdir, "*.tsv"))
                    foreach (var r in Tsv.Read(f))
                    {
                        var id = r.GetValueOrDefault("id", ""); if (id.Length == 0) continue;
                        if (!f5.TryGetValue(id, out var l)) f5[id] = l = new();
                        l.Add(r);
                    }
            var timing = new Dictionary<string, Dictionary<string, string>>();
            foreach (var r in Tsv.Read(Path.Combine(_p.State, "timing_report.tsv"))) timing[r.GetValueOrDefault("id", "")] = r;
            var prm = new Dictionary<string, string>();
            var pdir = Path.Combine(_p.State, "rvc_params");
            if (Directory.Exists(pdir)) foreach (var f in Directory.GetFiles(pdir, "*.json")) prm[Path.GetFileNameWithoutExtension(f)] = File.ReadAllText(f);
            (_verify, _f5, _pron, _gap, _rvc, _master, _timing, _params, _at) =
                (verify, f5, Last("pron_check"), Last("gap_compact"), Last("rvc_prosody"), Last("mastering"), timing, prm, DateTime.UtcNow);
        }
    }

    /// <summary>The attempt whose audio is the current final file: the newest row, or - when the verifier swapped the new take
    /// back out (swapped=1) - the best earlier non-swapped take (same rule as run.tts_verify.best_available).</summary>
    static int? FinalAttempt(List<Dictionary<string, string>> rows)
    {
        var newest = rows[^1];
        var na = I(newest.GetValueOrDefault("attempt"));
        if (newest.GetValueOrDefault("swapped") != "1" || na is null) return na;
        var best = rows.Where(r => r.GetValueOrDefault("swapped") != "1" && I(r.GetValueOrDefault("attempt")) is int a && a < na && D(r.GetValueOrDefault("wer")) is not null)
            .Select(r => (wer: Math.Round(D(r["wer"])!.Value, 4), att: I(r["attempt"])!.Value)).OrderBy(x => x.wer).ThenByDescending(x => x.att).FirstOrDefault();
        return best == default ? na : best.att;
    }

    /// <summary>engine: drama3 | f5 | "" (not synthesised);  gate: verdict of the newest Whisper check;  wer: its error rate.</summary>
    public (string Engine, string Gate, double? Wer, string Cls) Summary(string id)
    {
        Load();
        if (!_verify.TryGetValue(id, out var rows)) return ("", "", null, "");
        var final = FinalAttempt(rows);
        var f5 = _f5.TryGetValue(id, out var fl) && fl.Any(r => r.GetValueOrDefault("engine") == "f5" && I(r.GetValueOrDefault("attempt")) == final);
        var newest = rows[^1];
        return (f5 ? "f5" : "drama3", newest.GetValueOrDefault("verdict", ""), D(newest.GetValueOrDefault("wer")),
                _pron.TryGetValue(id, out var pr) ? pr.GetValueOrDefault("class", "") : "");
    }

    public object Detail(string id, string speaker, string en)
    {
        Load();
        _verify.TryGetValue(id, out var rows);
        var final = rows is { Count: > 0 } ? FinalAttempt(rows) : null;
        var s = Summary(id);
        var newest = rows?[^1];
        _pron.TryGetValue(id, out var pron); _gap.TryGetValue(id, out var gap); _rvc.TryGetValue(id, out var rvc);
        _master.TryGetValue(id, out var master); _timing.TryGetValue(id, out var timing); _f5.TryGetValue(id, out var f5rows);
        string? Pick(Dictionary<string, string>? d, string k) => d is not null && d.TryGetValue(k, out var v) && v.Length > 0 ? v : null;
        return new
        {
            engine = s.Engine,
            engineNote = s.Engine == "f5" ? "F5-TTS fallback (kiejtési hiba miatt)" : s.Engine == "drama3" ? "Drama 3" : "nincs TTS-klip",
            finalAttempt = final,
            attempts = rows?.Select(r => I(r.GetValueOrDefault("attempt"))).Where(a => a is not null).Distinct().Count() ?? 0,
            f5Tried = f5rows?.Count(r => r.GetValueOrDefault("engine") == "f5") ?? 0,
            transcripts = new
            {
                english = en,                                              // Whisper (angol) az eredeti klipről
                hungarianReference = Pick(newest, "ref_text"),             // a fordítás szövege (normalizálva)
                hungarianAsr = Pick(newest, "hyp_text"),                   // Whisper (általános) a magyar TTS-ről
                hungarianAsrHu = Pick(pron, "hyp_hu"),                     // magyar-specifikus Whisper a TTS-ről
            },
            verify = newest is null ? null : new { wer = D(newest.GetValueOrDefault("wer")), metric = Pick(newest, "metric"), verdict = Pick(newest, "verdict"), limit = D(newest.GetValueOrDefault("limit")) },
            pron = pron is null ? null : new { cls = Pick(pron, "class"), reason = Pick(pron, "reason"), werGeneric = D(pron.GetValueOrDefault("wer_generic")), werHu = D(pron.GetValueOrDefault("wer_hu")) },
            timing = timing is null ? null : new { originalSec = D(timing.GetValueOrDefault("original_sec")), generatedSec = D(timing.GetValueOrDefault("generated_sec")), ratio = D(timing.GetValueOrDefault("ratio")), risk = Pick(timing, "risk") },
            gap = gap is null ? null : new { gapsCut = I(gap.GetValueOrDefault("gaps_cut")), secondsRemoved = D(gap.GetValueOrDefault("seconds_removed")), maxGapBefore = D(gap.GetValueOrDefault("max_gap_before")) },
            rvc = rvc is null ? null : new { simZ = D(rvc.GetValueOrDefault("sim_z")), simVerdict = Pick(rvc, "sim_verdict"), wer = D(rvc.GetValueOrDefault("wer")), f0Corr = D(rvc.GetValueOrDefault("f0_corr")), durRatio = D(rvc.GetValueOrDefault("dur_ratio")), rmsCorr = D(rvc.GetValueOrDefault("rms_corr")), verdict = Pick(rvc, "verdict"), reasons = Pick(rvc, "reasons") },
            rvcParams = _params.GetValueOrDefault(speaker),
            master = master is null ? null : new { ratio = D(master.GetValueOrDefault("ratio")), stretchClass = Pick(master, "stretch_class"), speed = D(master.GetValueOrDefault("speed")), lufsOrig = D(master.GetValueOrDefault("lufs_orig")), lufsOut = D(master.GetValueOrDefault("lufs_out")), needsRetake = Pick(master, "needs_retake") == "1" },
        };
    }
}
