using System.Security.Cryptography;
using System.Text;
using Tf2hu.Dashboard.Models;

namespace Tf2hu.Dashboard.Services;

/// <summary>The reviewable clips (rule tts / rvc_only with at least one produced Hungarian variant), cached for 20 s.</summary>
public class CatalogService
{
    public static readonly string[] Variants = { "original", "tts", "rvc", "isolated", "mastered", "pack" };   // last existing = the deliverable
    const string VoPrefix = "sound/vo/";
    readonly DashboardPaths _p;
    readonly MetricsService _m;
    readonly ReviewStore _store;
    readonly object _lock = new();
    DateTime _at = DateTime.MinValue;
    List<Clip> _clips = new();
    Dictionary<string, Dictionary<string, string>> _files = new();

    public CatalogService(DashboardPaths p, MetricsService m, ReviewStore store) => (_p, _m, _store) = (p, m, store);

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
            var kept = _store.Fixes().Values.Where(f => f.Action == "keep_original").Select(f => f.Id).ToHashSet();   // rule=copy since the owner's review
            var clips = new List<Clip>();
            var files = new Dictionary<string, Dictionary<string, string>>();
            foreach (var row in Tsv.Read(Path.Combine(_p.State, "lines.tsv")))
            {
                var rule = row.GetValueOrDefault("rule", "");
                var keepId = RowKey(row.GetValueOrDefault("id", ""), row.GetValueOrDefault("path", "").Trim());
                var keepOriginal = rule == "copy" && kept.Contains(keepId);
                if (rule != "tts" && rule != "rvc_only" && !keepOriginal) continue;   // other copy rows are untouched originals nobody reviews
                var path = row.GetValueOrDefault("path", "").Trim();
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
                if (keepOriginal) found = found.Where(kv => kv.Key == "original").ToDictionary(kv => kv.Key, kv => kv.Value);   // the English original is the deliverable
                else if (!found.Keys.Any(k => k is "tts" or "rvc" or "isolated" or "mastered" or "pack")) continue;
                var id = RowKey(row.GetValueOrDefault("id", ""), path);
                files[id] = found;
                var sum = _m.Summary(id);
                clips.Add(new Clip(id, speaker, path, row.GetValueOrDefault("category", ""), rule, row.GetValueOrDefault("tags", ""),
                    row.GetValueOrDefault("hungarian", ""), english.GetValueOrDefault(path, ""),
                    row.GetValueOrDefault("original_duration_sec", ""), path.Contains("/mvm/"),
                    Variants.Where(found.ContainsKey).ToList(), sum.Engine, sum.Gate, sum.Wer, sum.Cls));
            }
            (_clips, _files, _at) = (clips, files, DateTime.UtcNow);
        }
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
