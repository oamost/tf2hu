using System.Diagnostics;
using System.Text;

namespace Tf2hu.Dashboard.Services;

/// <summary>Live state of the RVC chain (state/to_rvc markers, running RVC processes, the chain log) and the GPU.</summary>
public class StatusService
{
    static readonly string[] Speakers = "heavy scout soldier merasmus administrator demoman sniper spy engineer medic pauling wheatley blutarch redmond bombinomicon pyro mann_brothers".Split(' ');
    readonly DashboardPaths _p;
    readonly object _lock = new();
    Dictionary<string, int> _totals = new();
    DateTime _totalsAt = DateTime.MinValue;
    (DateTime At, object? Gpu) _gpu;

    public StatusService(DashboardPaths p) => _p = p;

    string ChainLog => Environment.GetEnvironmentVariable("TF2HU_CHAIN_LOG") ?? "/tmp/to_rvc.log";

    Dictionary<string, int> Totals()
    {
        lock (_lock)
        {
            if ((DateTime.UtcNow - _totalsAt).TotalSeconds > 60 || _totals.Count == 0)
            {
                _totals = Tsv.Read(Path.Combine(_p.State, "lines.tsv"))
                    .Where(r => r.GetValueOrDefault("rule") is "tts" or "rvc_only")
                    .GroupBy(r => r.GetValueOrDefault("speaker", "")).ToDictionary(g => g.Key, g => g.Count());
                _totalsAt = DateTime.UtcNow;
            }
            return _totals;
        }
    }

    static int CountRows(string file)
    {
        if (!File.Exists(file)) return 0;
        using var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var sr = new StreamReader(fs);
        var n = 0; while (sr.ReadLine() is not null) n++;
        return Math.Max(n - 1, 0);
    }

    /// <summary>(kind, speaker) of the live pipeline.rvc_sweep / rvc_batch / rvc_gate python processes (from /proc).</summary>
    static Dictionary<string, string> RunningRvc()
    {
        var found = new Dictionary<string, string>();   // speaker -> sweep|batch|gate
        foreach (var dir in Directory.GetDirectories("/proc").Where(d => char.IsDigit(Path.GetFileName(d)[0])))
        {
            try
            {
                var args = File.ReadAllText(Path.Combine(dir, "cmdline")).Split('\0', StringSplitOptions.RemoveEmptyEntries);
                if (args.Length < 4 || !Path.GetFileName(args[0]).StartsWith("python")) continue;
                var module = args.SkipWhile(a => a != "-m").Skip(1).FirstOrDefault() ?? "";
                var i = Array.IndexOf(args, "--speaker");
                if (i < 0 || i + 1 >= args.Length || !module.StartsWith("pipeline.rvc_")) continue;
                found[args[i + 1]] = module["pipeline.rvc_".Length..];
            }
            catch { /* process ended */ }
        }
        return found;
    }

    List<string> LogTail(int max)
    {
        try
        {
            using var fs = new FileStream(ChainLog, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            var take = (int)Math.Min(fs.Length, 300_000);
            fs.Seek(-take, SeekOrigin.End);
            var text = new StreamReader(fs, Encoding.UTF8).ReadToEnd();
            return text.Split('\n').Select(l => l.TrimEnd('\r')).Where(l => l.Length > 0).ToList();
        }
        catch { return new(); }
    }

    public object? Gpu()
    {
        if ((DateTime.UtcNow - _gpu.At).TotalSeconds < 3) return _gpu.Gpu;
        object? result = null;
        try
        {
            var psi = new ProcessStartInfo("nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits")
            { RedirectStandardOutput = true, UseShellExecute = false };
            using var pr = Process.Start(psi)!;
            var parts = pr.StandardOutput.ReadToEnd().Trim().Split(',').Select(x => x.Trim()).ToArray();
            pr.WaitForExit(2000);
            if (parts.Length >= 3) result = new { usedMiB = int.Parse(parts[0]), totalMiB = int.Parse(parts[1]), utilPct = int.Parse(parts[2]) };
        }
        catch { /* no nvidia-smi */ }
        _gpu = (DateTime.UtcNow, result);
        return result;
    }

    public object Snapshot(int accepted, int rejected, int clips)
    {
        var mk = Path.Combine(_p.State, "to_rvc");
        var running = RunningRvc();
        var log = LogTail(400);
        int SweepPoints(string speaker)
        {
            var start = log.FindLastIndex(l => l.StartsWith($"speaker={speaker} candidates="));
            return start < 0 ? 0 : log.Skip(start + 1).Count(l => l.StartsWith("point "));
        }
        var totals = Totals();
        var speakers = Speakers.Select(s =>
        {
            var sweepDone = File.Exists(Path.Combine(mk, $"sweep_{s}.done"));
            var batchDone = File.Exists(Path.Combine(mk, $"batch_{s}.done"));
            var kind = running.GetValueOrDefault(s);
            return new
            {
                speaker = s,
                sweep = kind == "sweep" ? $"fut {SweepPoints(s)}/8" : sweepDone ? "kész" : "–",
                batch = kind == "batch" ? "fut" : batchDone ? "kész" : "–",
                running = kind ?? "",
                converted = CountRows(Path.Combine(_p.State, "rvc_batch", $"{s}.tsv")),
                total = totals.GetValueOrDefault(s),
            };
        }).ToList();
        var steps = Directory.Exists(mk) ? Directory.GetFiles(mk, "*.done").Select(f => Path.GetFileNameWithoutExtension(f)).Where(n => !n.Contains('_')).OrderBy(n => n).ToList() : new();
        var failed = Directory.Exists(mk) ? Directory.GetFiles(mk, "*.failed").Select(Path.GetFileName).ToList() : new();
        var noise = new[] { "attention mask", "forced_decoder_ids", "peak_vram", "point ", "speaker=" };
        return new
        {
            now = DateTime.Now.ToString("HH:mm:ss"),
            gpu = Gpu(),
            chain = new { steps, failed, finished = File.Exists(Path.Combine(mk, "FINISHED")), log = log.Where(l => l.Contains("to_rvc:") || l.Contains("sweep") || l.StartsWith("winner")).TakeLast(8).Select(l => l.Length > 160 ? l[..160] : l).ToList() },
            speakers,
            converted = speakers.Sum(x => x.converted),
            total = speakers.Sum(x => x.total),
            review = new { accepted, rejected, clips },
        };
    }
}
