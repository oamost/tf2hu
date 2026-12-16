using System.Text;
using Microsoft.AspNetCore.Mvc;
using Tf2hu.Dashboard.Models;
using Tf2hu.Dashboard.Services;

namespace Tf2hu.Dashboard.Controllers;

public class ApiController : Controller
{
    readonly CatalogService _catalog;
    readonly ReviewStore _store;
    readonly DashboardPaths _p;
    readonly MetricsService _metrics;
    readonly StatusService _status;
    readonly TranscriptService _transcripts;
    readonly ProcessService _process;

    public ApiController(CatalogService catalog, ReviewStore store, DashboardPaths p, MetricsService metrics, StatusService status, TranscriptService transcripts, ProcessService process) =>
        (_catalog, _store, _p, _metrics, _status, _transcripts, _process) = (catalog, store, p, metrics, status, transcripts, process);

    /// <summary>All measurements and transcripts of one clip (the card of the dashboard).</summary>
    [HttpGet("/api/clip")]
    public IActionResult ClipDetail(string id)
    {
        var clip = _catalog.Find(id);
        if (clip is null) return NotFound(new { error = "unknown clip" });
        _store.Fixes().TryGetValue(clip.Id, out var fix);
        return Json(new { fix, history = _store.History(clip.Id), detail = _metrics.Detail(clip.Id, clip.Speaker, clip.En), takeDetails = _catalog.TakeDetails(clip.Id), u1Details = _catalog.U1Details(clip.Id), post = _catalog.PostProcess(clip.Id) });
    }

    /// <summary>Transcript search (owner 2026-12-15): finals (English + Hungarian + Drama 3 input) and clips waiting for repair (English + rejected take + repair texts), optionally of one speaker.</summary>
    [HttpGet("/api/transcripts")]
    public IActionResult Transcripts(string? speaker = null) => Json(_transcripts.Build(speaker));

    /// <summary>The process page (owner 2026-12-15): every running / finished / planned process in sections.</summary>
    [HttpGet("/api/process")]
    public IActionResult Process() => Json(_process.Snapshot());

    [HttpGet("/api/listens")]
    public IActionResult Listens() => Json(_store.Listens());

    [HttpGet("/api/finals")]
    public IActionResult Finals() => Json(_store.Finals());

    [HttpGet("/api/rejects")]
    public IActionResult Rejects() => Json(_store.Rejects());

    /// <summary>Where the original audio lives: the game's VO VPK (clip paths are the paths inside it) and the extracted copy.</summary>
    [HttpGet("/api/meta")]
    public IActionResult Meta()
    {
        var boost = "";                                     // the filter chain of generation 2 (empty: no post-processed set exists)
        var mf = Path.Combine(_p.Data, "preview", "boosted", "manifest.json");
        if (System.IO.File.Exists(mf))
            try { foreach (var e in System.Text.Json.JsonDocument.Parse(System.IO.File.ReadAllText(mf)).RootElement.EnumerateObject()) { boost = e.Value.TryGetProperty("filter", out var f) ? f.GetString() ?? "" : ""; break; } }
            catch (System.Text.Json.JsonException) { }
        return Json(new { gameVpk = _p.GameVpk, inputRoot = Path.Combine(_p.Data, "input"), boost });
    }

    [HttpGet("/api/style")]
    public IActionResult OriginalStyles() => Json(_store.OriginalStyles());

    /// <summary>The owner's ear: the delivery style of the English original (whisper | mutter | normal | shout; empty clears it).</summary>
    [HttpPost("/api/style")]
    public IActionResult SetOriginalStyle([FromBody] StyleInput input)
    {
        try { return Json(new { id = input.Id, style = _store.SetOriginalStyle(input.Id, input.Speaker, input.Style) }); }
        catch (ArgumentException e) { return BadRequest(new { error = e.Message }); }
    }

    [HttpGet("/api/fixreq")]
    public IActionResult FixRequests() => Json(_store.FixRequests());

    /// <summary>The owner's text about a rejected clip (the fault + the wanted new takes): the clip turns yellow.</summary>
    [HttpPost("/api/fixreq")]
    public IActionResult SaveFixRequest([FromBody] FixRequestInput input)
    {
        try { return Json(_store.SaveFixRequest(input)); }
        catch (ArgumentException e) { return BadRequest(new { error = e.Message }); }
        catch (InvalidOperationException e) { return Conflict(new { error = e.Message }); }   // finalized clip
    }

    [HttpDelete("/api/fixreq")]
    public IActionResult DeleteFixRequest(string id) => Json(new { id, withdrawn = _store.DeleteFixRequest(id) });

    [HttpGet("/api/fixes")]
    public IActionResult Fixes() => Json(_store.Fixes());

    /// <summary>Live state: RVC chain, GPU, review counters (polled every few seconds by the dashboard).</summary>
    [HttpGet("/api/status")]
    public IActionResult Status()
    {
        var v = _store.All().Values;
        return Json(_status.Snapshot(v.Count(x => x.Value == "accept"), v.Count(x => x.Value == "reject"), _catalog.Clips().Count));
    }

    [HttpPost("/api/listen")]
    public IActionResult Listen([FromBody] ListenInput input)
    {
        try { _store.AddListen(input); return Json(new { ok = true }); }
        catch (ArgumentException e) { return BadRequest(new { error = e.Message }); }
    }

    [HttpGet("/api/listen-sums")]
    public IActionResult ListenSums() => Json(_store.ListenSums());

    /// <summary>Per-speaker readiness for review v2 (state/review/ready.json, written by run.review_ready); {} when missing.</summary>
    [HttpGet("/api/ready")]
    public IActionResult Ready()
    {
        var f = Path.Combine(_p.ReviewDir, "ready.json");
        return Content(System.IO.File.Exists(f) ? System.IO.File.ReadAllText(f) : "{}", "application/json");
    }

    /// <summary>Current pipeline (review v2): bulk regeneration per speaker + readiness + the last log lines.</summary>
    [HttpGet("/api/pipeline")]
    public IActionResult Pipeline()
    {
        var dir = Path.Combine(_p.State, "bulk_regen");
        var speakers = new List<object>();
        if (Directory.Exists(dir))
            foreach (var ids in Directory.GetFiles(dir, "*.ids").OrderBy(f => f))
            {
                var sp = Path.GetFileNameWithoutExtension(ids);
                speakers.Add(new { speaker = sp, clips = System.IO.File.ReadAllLines(ids).Count(l => l.Trim().Length > 0),
                                   done = System.IO.File.Exists(Path.Combine(dir, sp + ".done")) });
            }
        string[] tail = Array.Empty<string>();
        const string log = "/tmp/bulk_regen.log";
        if (System.IO.File.Exists(log))
            try { using var fs = new FileStream(log, FileMode.Open, FileAccess.Read, FileShare.ReadWrite); using var sr = new StreamReader(fs);
                  tail = sr.ReadToEnd().Split('\n').Where(l => l.Trim().Length > 0).TakeLast(12).ToArray(); }
            catch (IOException) { }
        var readyFile = Path.Combine(_p.ReviewDir, "ready.json");
        var ready = System.IO.File.Exists(readyFile) ? System.Text.Json.JsonDocument.Parse(System.IO.File.ReadAllText(readyFile)).RootElement.Clone() : default;
        object? queue = null;   // run.gpu_queue status (health: ok / paused / finished / failed / stalled / dead)
        try
        {
            var psi = new System.Diagnostics.ProcessStartInfo("/data/project/tf2hu/thirdparty/venv/bin/python", "-m run.gpu_queue status --write")
                { WorkingDirectory = _p.Root, RedirectStandardOutput = true, UseShellExecute = false };
            using var proc = System.Diagnostics.Process.Start(psi)!;
            var text = proc.StandardOutput.ReadToEnd();
            proc.WaitForExit(120000);
            queue = System.Text.Json.JsonDocument.Parse(text).RootElement.Clone();
        }
        catch (Exception e) { queue = new { health = "unknown", message = e.Message }; }
        string[] qtail = Array.Empty<string>();
        if (System.IO.File.Exists("/tmp/gpu_queue.log"))
            try { using var fs = new FileStream("/tmp/gpu_queue.log", FileMode.Open, FileAccess.Read, FileShare.ReadWrite); using var sr = new StreamReader(fs);
                  qtail = sr.ReadToEnd().Split('\n').Where(l => l.Trim().Length > 0).TakeLast(12).ToArray(); }
            catch (IOException) { }
        return Json(new { now = DateTime.Now.ToString("HH:mm:ss"), speakers, tail, ready, queue, queueTail = qtail });
    }

    [HttpGet("/api/clips")]
    public IActionResult Clips() => Json(_catalog.Clips());

    [HttpGet("/api/verdicts")]
    public IActionResult Verdicts() => Json(_store.All());

    [HttpPost("/api/verdict")]
    public IActionResult Save([FromBody] VerdictInput input)
    {
        try
        {
            var saved = _store.Save(input) ?? new Verdict(input.Id, input.Speaker, "clear", "", new(), "");
            return Json(new { saved.Id, saved.Speaker, verdict = saved.Value, saved.Comment, saved.Tags, saved.Ts, listens = _store.ListensOf(saved.Id) });
        }
        catch (ArgumentException e) { return BadRequest(new { error = e.Message }); }
        catch (InvalidOperationException e) { return Conflict(new { error = e.Message }); }   // finalized clip
    }

    /// <summary>Audio with HTTP range support (seeking); only files the catalog found.</summary>
    [HttpGet("/audio")]
    public IActionResult Audio(string id, string v)
    {
        var file = _catalog.AudioFile(id, v);
        if (file is null) return NotFound(new { error = "no such audio" });
        // takes are re-generated under a stable URL between review rounds: never let the browser cache them
        HttpContext.Response.Headers.CacheControl = "no-store";
        return PhysicalFile(file, file.EndsWith(".mp3") ? "audio/mpeg" : "audio/wav", enableRangeProcessing: true);
    }

    /// <summary>state/review/rejected.tsv + rejected_&lt;speaker&gt;.txt (ids for the retake tools' --only-ids).</summary>
    [HttpGet("/api/export")]
    public IActionResult Export()
    {
        var byId = _catalog.Clips(fresh: true).ToDictionary(c => c.Id);
        var rejected = _store.All().Values.Where(v => v.Value == "reject").OrderBy(v => v.Speaker).ThenBy(v => v.Id).ToList();
        var tsv = new StringBuilder("id\tspeaker\tpath\thungarian\ttags\tcomment\tts\n");
        var perSpeaker = new Dictionary<string, List<string>>();
        foreach (var v in rejected)
        {
            byId.TryGetValue(v.Id, out var clip);
            string Clean(string s) => s.Replace('\t', ' ').Replace('\n', ' ').Replace('\r', ' ');
            tsv.Append($"{v.Id}\t{v.Speaker}\t{clip?.Path}\t{Clean(clip?.Hu ?? "")}\t{string.Join(',', v.Tags)}\t{Clean(v.Comment)}\t{v.Ts}\n");
            if (!perSpeaker.TryGetValue(v.Speaker, out var list)) perSpeaker[v.Speaker] = list = new();
            list.Add(v.Id);
        }
        System.IO.File.WriteAllText(Path.Combine(_p.ReviewDir, "rejected.tsv"), tsv.ToString());
        foreach (var (speaker, ids) in perSpeaker)
            System.IO.File.WriteAllText(Path.Combine(_p.ReviewDir, $"rejected_{speaker}.txt"), string.Concat(ids.Select(i => i + "\n")));
        return Json(new { rejected = rejected.Count, speakers = perSpeaker.ToDictionary(k => k.Key, k => k.Value.Count), dir = _p.ReviewDir });
    }
}
