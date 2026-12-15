using System.Text.Json;
using System.Text.RegularExpressions;
using Tf2hu.Dashboard.Models;

namespace Tf2hu.Dashboard.Services;

/// <summary>
/// The transcript search view (owner 2026-12-15): per speaker the texts of the finalized clips (English + Hungarian, plain and the Drama 3 input)
/// and of the clips waiting for repair (English + the rejected take + the repair texts 1..10, from the authored files or, after the repair
/// round ran, from the real A-T takes).  Read-only; built on demand from the catalog, the review database, the authoring files and rollback.json.
/// </summary>
public class TranscriptService
{
    readonly CatalogService _catalog;
    readonly ReviewStore _store;
    readonly DashboardPaths _p;
    Dictionary<string, Authored> _authored = new();
    long _authoredKey = -1;

    public TranscriptService(CatalogService catalog, ReviewStore store, DashboardPaths p) => (_catalog, _store, _p) = (catalog, store, p);

    record Authored(List<string> Variants, List<string> Tags1, List<string> Tags2);

    static readonly Regex TagRe = new(@"\[[^\]]*\]|</?[a-z_]+>", RegexOptions.Compiled);
    static readonly Regex SentRe = new("(?<=[.!?])[\"”']?\\s+", RegexOptions.Compiled);

    public static string Plain(string d3) => string.Join(" ", TagRe.Replace(d3 ?? "", " ").Split(' ', StringSplitOptions.RemoveEmptyEntries));

    /// <summary>Same as run.repair_format.compose: the tag group of every sentence in front of it (falls back to the plain text on a count mismatch).</summary>
    public static string Compose(string variant, List<string> tags)
    {
        var sents = SentRe.Split(variant.Trim()).Where(s => s.Length > 0).ToList();
        if (tags.Count != sents.Count) return variant;
        return string.Join(" ", sents.Select((s, i) => tags[i].Length > 0 ? tags[i] + " " + s : s));
    }

    Dictionary<string, Authored> LoadAuthored()
    {
        var dir = Path.Combine(_p.Root, "translation", "repair_r1");
        if (!Directory.Exists(dir)) return new();
        var files = Directory.GetFiles(dir, "*.tsv");
        var key = files.Sum(f => File.GetLastWriteTimeUtc(f).Ticks / 1000) + files.Length;
        if (key == _authoredKey) return _authored;
        var map = new Dictionary<string, Authored>();
        foreach (var f in files.OrderBy(x => x))
            foreach (var line in File.ReadLines(f))
            {
                if (line.Length == 0 || line.StartsWith('#') || line.StartsWith("id\t")) continue;
                var c = line.Split('\t');
                if (c.Length < 3 || c[0].Trim().Length == 0) continue;
                static List<string> Tags(string s) => s.Trim().Length == 0 ? new() : s.Split(" | ").Select(t => t.Trim()).ToList();
                map[c[0].Trim()] = new Authored(c[1].Split(" || ").Select(v => v.Trim()).Where(v => v.Length > 0).ToList(), Tags(c[2]), Tags(c.Length > 3 ? c[3] : ""));
            }
        (_authored, _authoredKey) = (map, key);
        return map;
    }

    /// <summary>{clip id: previous dashboard entry} recorded by run.repair_rollback before a repair batch replaced it.</summary>
    Dictionary<string, JsonElement> LoadOldEntries()
    {
        var res = new Dictionary<string, JsonElement>();
        var f = Path.Combine(_p.State, "repair", "r1", "rollback.json");
        if (!File.Exists(f)) return res;
        try
        {
            foreach (var p in JsonDocument.Parse(File.ReadAllText(f)).RootElement.EnumerateObject())
                if (p.Value.TryGetProperty("entry", out var e) && e.ValueKind == JsonValueKind.Object) res[p.Name] = e.Clone();
        }
        catch (JsonException) { }
        return res;
    }

    static string? PickedLabel(Verdict? v) => v?.Tags.Select(t => t.Trim()).Where(t => t.StartsWith("változat:")).Select(t => t["változat:".Length..].Trim()).FirstOrDefault(t => t.Length > 0);

    public List<TranscriptItem> Build(string? speaker)
    {
        var verdicts = _store.All();
        var finals = _store.Finals();
        var rejects = _store.Rejects();
        var authored = LoadAuthored();
        var old = LoadOldEntries();
        var items = new List<TranscriptItem>();
        foreach (var c in _catalog.Clips())
        {
            if (!string.IsNullOrEmpty(speaker) && c.Speaker != speaker) continue;
            var isFinal = finals.TryGetValue(c.Id, out var fin);
            var waiting = !isFinal && (rejects.ContainsKey(c.Id) || c.Repair.Length > 0);
            if (!isFinal && !waiting) continue;
            verdicts.TryGetValue(c.Id, out var verdict);
            var texts = _catalog.TakeTexts(c.Id);
            string label = "", d3 = "";
            var repairs = new List<TranscriptRepair>();
            var state = "";
            if (isFinal)
            {
                if (fin!.Source != "keep_original")
                {
                    label = PickedLabel(verdict) ?? c.Installed;
                    if (texts.TryGetValue(label, out var t)) d3 = t;
                }
            }
            else
            {
                if (c.Repair.Length > 0 && old.TryGetValue(c.Id, out var oe))       // already regenerated: the rejected take is in the recorded old entry
                {
                    label = oe.TryGetProperty("installed", out var li) ? li.GetString() ?? "" : "";
                    if (oe.TryGetProperty("takes", out var tk) && tk.ValueKind == JsonValueKind.Array)
                        foreach (var t in tk.EnumerateArray())
                            if ((t.TryGetProperty("label", out var l) ? l.GetString() : null) == label && t.TryGetProperty("text", out var tx)) d3 = tx.GetString() ?? "";
                }
                else if (c.Repair.Length == 0)
                {
                    label = PickedLabel(verdict) ?? c.Installed;
                    if (texts.TryGetValue(label, out var t)) d3 = t;
                }
                if (c.Repair.Length > 0)                                             // the real A-T takes: A-J tag set 1, K-T tag set 2
                {
                    state = "rendered";
                    for (var n = 0; n < 10; n++)
                    {
                        texts.TryGetValue(((char)('A' + n)).ToString(), out var a);
                        texts.TryGetValue(((char)('K' + n)).ToString(), out var b);
                        if (a is null && b is null) continue;
                        repairs.Add(new TranscriptRepair(n + 1, Plain(a ?? b ?? ""), a ?? "", b ?? ""));
                    }
                    if (texts.TryGetValue("U", out var ou) | texts.TryGetValue("V", out var ov))      // the old text, re-rendered two ways (N = 0)
                        repairs.Add(new TranscriptRepair(0, Plain(ou ?? ov ?? ""), ou ?? "", ov ?? ""));
                }
                else if (authored.TryGetValue(c.Id, out var au))
                {
                    state = "authored";
                    for (var n = 0; n < au.Variants.Count; n++)
                        repairs.Add(new TranscriptRepair(n + 1, au.Variants[n], Compose(au.Variants[n], au.Tags1), Compose(au.Variants[n], au.Tags2)));
                }
            }
            items.Add(new TranscriptItem(c.Id, c.Speaker, isFinal ? "final" : "reject", isFinal ? fin!.Source : "", c.En, c.Hu, label, d3, Plain(d3), state, repairs));
        }
        return items.OrderBy(i => i.Speaker, StringComparer.Ordinal).ThenBy(i => i.Id, StringComparer.Ordinal).ToList();
    }
}

public record TranscriptRepair(int N, string Plain, string D3a, string D3b);

/// <summary>One row of the transcript view: Kind final | reject; Source accepted | keep_original (finals); RepairState authored | rendered | "".</summary>
public record TranscriptItem(string Id, string Speaker, string Kind, string Source, string En, string Hu, string Label, string D3, string Plain,
                             string RepairState, List<TranscriptRepair> Repairs);
