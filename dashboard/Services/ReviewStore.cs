using System.Text.Json;
using Microsoft.Data.Sqlite;
using Tf2hu.Dashboard.Models;

namespace Tf2hu.Dashboard.Services;

/// <summary>The verdicts in SQLite (state/review/review.db): the current verdict per clip + an append-only log.</summary>
public class ReviewStore
{
    readonly string _conn;

    public ReviewStore(DashboardPaths p)
    {
        _conn = new SqliteConnectionStringBuilder { DataSource = p.DbFile, Pooling = true }.ToString();
        using var c = Open();
        Exec(c, "PRAGMA journal_mode=WAL;");
        MigrateOldSchema(c);
        MigrateFixLog(c);
        Exec(c, @"CREATE TABLE IF NOT EXISTS verdicts(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('accept','reject','open')),
                    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS verdict_log(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL, speaker TEXT NOT NULL, verdict TEXT NOT NULL,
                    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', at TEXT NOT NULL);
                  CREATE INDEX IF NOT EXISTS ix_verdicts_speaker ON verdicts(speaker, verdict);
                  CREATE TABLE IF NOT EXISTS fixes(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, action TEXT NOT NULL, original_comment TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, applied_at TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS fix_log(
                    clip_id TEXT NOT NULL, applied_at TEXT NOT NULL, action TEXT NOT NULL DEFAULT '', original_comment TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '', PRIMARY KEY(clip_id, applied_at));
                  INSERT OR IGNORE INTO fix_log(clip_id, applied_at, action, original_comment, detail)
                    SELECT clip_id, applied_at, action, original_comment, detail FROM fixes;
                  CREATE TABLE IF NOT EXISTS finals(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}');
                  CREATE TABLE IF NOT EXISTS rejects(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, rejected_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}');
                  CREATE TABLE IF NOT EXISTS fix_requests(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', variants TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'requested', requested_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS fix_request_log(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL, speaker TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
                    variants TEXT NOT NULL DEFAULT '', action TEXT NOT NULL, at TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS original_style(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, style TEXT NOT NULL, at TEXT NOT NULL);
                  CREATE TABLE IF NOT EXISTS listens2(
                    clip_id TEXT NOT NULL, speaker TEXT NOT NULL, which TEXT NOT NULL CHECK(which IN ('en','hu')), seconds REAL NOT NULL, at TEXT NOT NULL);");
    }

    /// <summary>Review v2: one played stretch of audio (EN or HU side of a clip).</summary>
    public void AddListen(ListenInput l)
    {
        if (string.IsNullOrWhiteSpace(l.Id) || l.Which is not ("en" or "hu") || !(l.Seconds > 0) || l.Seconds > 120)
            throw new ArgumentException("id, which (en|hu) and 0 < seconds <= 120 required");
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "INSERT INTO listens2(clip_id, speaker, which, seconds, at) VALUES($id,$sp,$w,$s,$at)";
        cmd.Parameters.AddWithValue("$id", l.Id); cmd.Parameters.AddWithValue("$sp", l.Speaker);
        cmd.Parameters.AddWithValue("$w", l.Which); cmd.Parameters.AddWithValue("$s", Math.Round(l.Seconds, 3));
        cmd.Parameters.AddWithValue("$at", DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz"));
        cmd.ExecuteNonQuery();
    }

    /// <summary>Listened seconds per speaker and side: {speaker: {en: s, hu: s}}.</summary>
    public Dictionary<string, Dictionary<string, double>> ListenSums()
    {
        var result = new Dictionary<string, Dictionary<string, double>>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT speaker, which, SUM(seconds) FROM listens2 GROUP BY speaker, which";
        using var r = cmd.ExecuteReader();
        while (r.Read())
        {
            if (!result.TryGetValue(r.GetString(0), out var d)) result[r.GetString(0)] = d = new();
            d[r.GetString(1)] = Math.Round(r.GetDouble(2), 1);
        }
        return result;
    }

    /// <summary>fix_log first had only (clip_id, applied_at): add the columns that make it a full fix history.</summary>
    static void MigrateFixLog(SqliteConnection c)
    {
        using var q = c.CreateCommand();
        q.CommandText = "SELECT sql FROM sqlite_master WHERE type='table' AND name='fix_log'";
        var sql = q.ExecuteScalar() as string;
        if (sql is null || sql.Contains("original_comment")) return;
        Exec(c, @"ALTER TABLE fix_log ADD COLUMN action TEXT NOT NULL DEFAULT '';
                  ALTER TABLE fix_log ADD COLUMN original_comment TEXT NOT NULL DEFAULT '';
                  ALTER TABLE fix_log ADD COLUMN detail TEXT NOT NULL DEFAULT '';
                  UPDATE fix_log SET action=(SELECT action FROM fixes f WHERE f.clip_id=fix_log.clip_id AND f.applied_at=fix_log.applied_at),
                                     original_comment=(SELECT original_comment FROM fixes f WHERE f.clip_id=fix_log.clip_id AND f.applied_at=fix_log.applied_at),
                                     detail=(SELECT detail FROM fixes f WHERE f.clip_id=fix_log.clip_id AND f.applied_at=fix_log.applied_at)
                  WHERE EXISTS (SELECT 1 FROM fixes f WHERE f.clip_id=fix_log.clip_id AND f.applied_at=fix_log.applied_at);");
    }

    /// <summary>The listening history of a clip: one entry per review round (the last decision of the round) and every applied fix, in time order.</summary>
    public List<object> History(string id)
    {
        var decisions = new List<(DateTimeOffset At, string Verdict, string Comment, List<string> Tags, string Raw)>();
        var fixesLog = new List<(DateTimeOffset At, string Action, string Orig, string Detail, string Raw)>();
        using var c = Open();
        using (var cmd = c.CreateCommand())
        {
            cmd.CommandText = "SELECT verdict, comment, tags, at FROM verdict_log WHERE clip_id=$id ORDER BY id";
            cmd.Parameters.AddWithValue("$id", id);
            using var r = cmd.ExecuteReader();
            while (r.Read()) decisions.Add((ParseTs(r.GetString(3)), r.GetString(0), r.GetString(1), JsonSerializer.Deserialize<List<string>>(r.GetString(2)) ?? new(), r.GetString(3)));
        }
        using (var cmd = c.CreateCommand())
        {
            cmd.CommandText = "SELECT applied_at, action, original_comment, detail FROM fix_log WHERE clip_id=$id ORDER BY applied_at";
            cmd.Parameters.AddWithValue("$id", id);
            using var r = cmd.ExecuteReader();
            while (r.Read()) fixesLog.Add((ParseTs(r.GetString(0)), r.GetString(1), r.GetString(2), r.GetString(3), r.GetString(0)));
        }
        var events = new List<(DateTimeOffset At, object Item)>();
        var rounds = decisions.Where(d => d.Verdict is "accept" or "reject")
            .GroupBy(d => fixesLog.Count(f => f.At <= d.At)).OrderBy(g => g.Key).Select(g => g.Last()).ToList();
        for (var i = 0; i < rounds.Count; i++)
            events.Add((rounds[i].At, new { kind = "round", round = i + 1, verdict = rounds[i].Verdict, comment = rounds[i].Comment, tags = rounds[i].Tags, at = rounds[i].Raw }));
        foreach (var f in fixesLog) events.Add((f.At, new { kind = "fix", action = f.Action, originalComment = f.Orig, detail = f.Detail, at = f.Raw }));
        return events.OrderBy(e => e.At).Select(e => e.Item).ToList();
    }

    /// <summary>Tables created before the 'open' state existed (comment/tags without a decision) get the wider CHECK; the rows are kept.</summary>
    static void MigrateOldSchema(SqliteConnection c)
    {
        using var q = c.CreateCommand();
        q.CommandText = "SELECT sql FROM sqlite_master WHERE type='table' AND name='verdicts'";
        var sql = q.ExecuteScalar() as string;
        if (sql is null || sql.Contains("'open'")) return;
        Exec(c, @"ALTER TABLE verdicts RENAME TO verdicts_old;
                  CREATE TABLE verdicts(
                    clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('accept','reject','open')),
                    comment TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL);
                  INSERT INTO verdicts SELECT clip_id, speaker, verdict, comment, tags, updated_at FROM verdicts_old;
                  DROP TABLE verdicts_old;");
    }

    SqliteConnection Open() { var c = new SqliteConnection(_conn); c.Open(); return c; }
    static void Exec(SqliteConnection c, string sql) { using var cmd = c.CreateCommand(); cmd.CommandText = sql; cmd.ExecuteNonQuery(); }

    public Dictionary<string, Verdict> All()
    {
        var result = new Dictionary<string, Verdict>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, speaker, verdict, comment, tags, updated_at FROM verdicts";
        using var r = cmd.ExecuteReader();
        while (r.Read())
            result[r.GetString(0)] = new Verdict(r.GetString(0), r.GetString(1), r.GetString(2), r.GetString(3),
                JsonSerializer.Deserialize<List<string>>(r.GetString(4)) ?? new(), r.GetString(5));
        return result;
    }

    /// <summary>The finalized clips by id (written only by run/apply_review.py finalize, never by the dashboard).</summary>
    public Dictionary<string, Final> Finals()
    {
        var result = new Dictionary<string, Final>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, speaker, finalized_at, source, files FROM finals";
        using var r = cmd.ExecuteReader();
        while (r.Read()) result[r.GetString(0)] = new Final(r.GetString(0), r.GetString(1), r.GetString(2), r.GetString(3), r.GetString(4));
        return result;
    }

    /// <summary>The clips the owner's rejections were classified into (run/reject_v3.py), by clip id.</summary>
    public Dictionary<string, Final> Rejects()
    {
        var result = new Dictionary<string, Final>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, speaker, rejected_at, source, files FROM rejects";
        using var r = cmd.ExecuteReader();
        while (r.Read()) result[r.GetString(0)] = new Final(r.GetString(0), r.GetString(1), r.GetString(2), r.GetString(3), r.GetString(4));
        return result;
    }

    public static readonly string[] Styles = { "whisper", "mutter", "normal", "shout" };

    /// <summary>The owner's ear: how the English ORIGINAL of a clip is delivered (whisper | mutter | normal | shout), by clip id.</summary>
    public Dictionary<string, string> OriginalStyles()
    {
        var result = new Dictionary<string, string>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, style FROM original_style";
        using var r = cmd.ExecuteReader();
        while (r.Read()) result[r.GetString(0)] = r.GetString(1);
        return result;
    }

    /// <summary>Sets (or, with an empty style, clears) the delivery style of a clip's English original.</summary>
    public string SetOriginalStyle(string id, string speaker, string style)
    {
        if (string.IsNullOrWhiteSpace(id)) throw new ArgumentException("id required");
        using var c = Open();
        using var cmd = c.CreateCommand();
        if (string.IsNullOrEmpty(style))
        {
            cmd.CommandText = "DELETE FROM original_style WHERE clip_id=$id"; cmd.Parameters.AddWithValue("$id", id);
            cmd.ExecuteNonQuery();
            return "";
        }
        if (!Styles.Contains(style)) throw new ArgumentException("style must be one of " + string.Join(", ", Styles));
        cmd.CommandText = @"INSERT INTO original_style(clip_id, speaker, style, at) VALUES($id,$sp,$st,$at)
                            ON CONFLICT(clip_id) DO UPDATE SET speaker=$sp, style=$st, at=$at";
        cmd.Parameters.AddWithValue("$id", id); cmd.Parameters.AddWithValue("$sp", speaker ?? ""); cmd.Parameters.AddWithValue("$st", style);
        cmd.Parameters.AddWithValue("$at", DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz"));
        cmd.ExecuteNonQuery();
        return style;
    }

    /// <summary>The open fix requests (the owner's text about a rejected clip, yellow in the dashboard), by clip id.</summary>
    public Dictionary<string, FixRequest> FixRequests()
    {
        var result = new Dictionary<string, FixRequest>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, speaker, reason, variants, status, requested_at, updated_at FROM fix_requests WHERE status='requested'";
        using var r = cmd.ExecuteReader();
        while (r.Read())
            result[r.GetString(0)] = new FixRequest(r.GetString(0), r.GetString(1), r.GetString(2), r.GetString(3), r.GetString(4), r.GetString(5), r.GetString(6));
        return result;
    }

    /// <summary>Saves (or replaces) the owner's fix request of a rejected clip; the clip turns yellow. Final clips are refused (409).</summary>
    public FixRequest SaveFixRequest(FixRequestInput i)
    {
        var reason = (i.Reason ?? "").Trim(); var variants = (i.Variants ?? "").Trim();
        if (string.IsNullOrWhiteSpace(i.Id) || string.IsNullOrWhiteSpace(i.Speaker))
            throw new ArgumentException("id and speaker required");
        if (reason == "" && variants == "") throw new ArgumentException("write the fault or the wanted variants");
        if (reason.Length > 4000) reason = reason[..4000];
        if (variants.Length > 4000) variants = variants[..4000];
        var now = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz");
        using var c = Open();
        if (IsFinal(c, i.Id)) throw new InvalidOperationException("A klip véglegesítve van, nem módosítható.");
        using (var q = c.CreateCommand())
        {
            q.CommandText = "SELECT 1 FROM rejects WHERE clip_id=$id UNION SELECT 1 FROM verdicts WHERE clip_id=$id AND verdict='reject'";
            q.Parameters.AddWithValue("$id", i.Id);
            if (q.ExecuteScalar() is null) throw new ArgumentException("only a rejected clip can get a fix request");
        }
        using var tx = c.BeginTransaction();
        void Run(string sql, params (string, object)[] ps)
        {
            using var cmd = c.CreateCommand(); cmd.Transaction = tx; cmd.CommandText = sql;
            foreach (var (n, val) in ps) cmd.Parameters.AddWithValue(n, val);
            cmd.ExecuteNonQuery();
        }
        Run(@"INSERT INTO fix_requests(clip_id, speaker, reason, variants, status, requested_at, updated_at) VALUES($id,$sp,$r,$v,'requested',$at,$at)
              ON CONFLICT(clip_id) DO UPDATE SET speaker=$sp, reason=$r, variants=$v, status='requested', updated_at=$at",
            ("$id", i.Id), ("$sp", i.Speaker), ("$r", reason), ("$v", variants), ("$at", now));
        Run("INSERT INTO fix_request_log(clip_id, speaker, reason, variants, action, at) VALUES($id,$sp,$r,$v,'submit',$at)",
            ("$id", i.Id), ("$sp", i.Speaker), ("$r", reason), ("$v", variants), ("$at", now));
        tx.Commit();
        using var g = c.CreateCommand();
        g.CommandText = "SELECT requested_at FROM fix_requests WHERE clip_id=$id";
        g.Parameters.AddWithValue("$id", i.Id);
        return new FixRequest(i.Id, i.Speaker, reason, variants, "requested", (string)(g.ExecuteScalar() ?? now), now);
    }

    /// <summary>Withdraws the open fix request of a clip (it is red again); the log keeps the history.</summary>
    public bool DeleteFixRequest(string id)
    {
        var now = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz");
        using var c = Open();
        using var tx = c.BeginTransaction();
        using var del = c.CreateCommand(); del.Transaction = tx;
        del.CommandText = "DELETE FROM fix_requests WHERE clip_id=$id AND status='requested'"; del.Parameters.AddWithValue("$id", id);
        var n = del.ExecuteNonQuery();
        if (n > 0)
        {
            using var log = c.CreateCommand(); log.Transaction = tx;
            log.CommandText = "INSERT INTO fix_request_log(clip_id, speaker, action, at) SELECT clip_id, speaker, 'withdraw', $at FROM verdicts WHERE clip_id=$id";
            log.Parameters.AddWithValue("$id", id); log.Parameters.AddWithValue("$at", now);
            log.ExecuteNonQuery();
        }
        tx.Commit();
        return n > 0;
    }

    static DateTimeOffset ParseTs(string s)
    {
        s = System.Text.RegularExpressions.Regex.Replace(s, @"([+-]\d{2})(\d{2})$", "$1:$2");   // +0100 -> +01:00
        return DateTimeOffset.TryParse(s, System.Globalization.CultureInfo.InvariantCulture, System.Globalization.DateTimeStyles.None, out var t) ? t : DateTimeOffset.MinValue;
    }

    /// <summary>Listening rounds per clip: the number of review epochs in which the owner gave a decision (accept/reject).
    /// An epoch ends whenever a fix is applied to the clip, so one clip = 1x after its first decision and 2x after it was re-judged post-fix.</summary>
    public Dictionary<string, int> Listens()
    {
        var fixTimes = new Dictionary<string, List<DateTimeOffset>>();
        var decisions = new Dictionary<string, List<DateTimeOffset>>();
        using var c = Open();
        using (var cmd = c.CreateCommand())
        {
            cmd.CommandText = "SELECT clip_id, applied_at FROM fix_log";
            using var r = cmd.ExecuteReader();
            while (r.Read()) { var id = r.GetString(0); if (!fixTimes.TryGetValue(id, out var l)) fixTimes[id] = l = new(); l.Add(ParseTs(r.GetString(1))); }
        }
        using (var cmd = c.CreateCommand())
        {
            cmd.CommandText = "SELECT clip_id, at FROM verdict_log WHERE verdict IN ('accept','reject')";
            using var r = cmd.ExecuteReader();
            while (r.Read()) { var id = r.GetString(0); if (!decisions.TryGetValue(id, out var l)) decisions[id] = l = new(); l.Add(ParseTs(r.GetString(1))); }
        }
        return decisions.ToDictionary(kv => kv.Key, kv =>
        {
            var fx = fixTimes.GetValueOrDefault(kv.Key) ?? new();
            return kv.Value.Select(t => fx.Count(f => f <= t)).Distinct().Count();   // distinct epochs with a decision
        });
    }

    public int ListensOf(string id) => Listens().GetValueOrDefault(id);

    bool IsFinal(SqliteConnection c, string id)
    {
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT 1 FROM finals WHERE clip_id=$id";
        cmd.Parameters.AddWithValue("$id", id);
        return cmd.ExecuteScalar() is not null;
    }

    /// <summary>The fixes applied after the owner's rejections (run/apply_review.py), by clip id.</summary>
    public Dictionary<string, Fix> Fixes()
    {
        var result = new Dictionary<string, Fix>();
        using var c = Open();
        using var cmd = c.CreateCommand();
        cmd.CommandText = "SELECT clip_id, speaker, action, original_comment, detail, status, applied_at FROM fixes";
        using var r = cmd.ExecuteReader();
        while (r.Read())
            result[r.GetString(0)] = new Fix(r.GetString(0), r.GetString(1), r.GetString(2), r.GetString(3), r.GetString(4), r.GetString(5), r.GetString(6));
        return result;
    }

    /// <summary>accept | reject | open (a note/tags without a decision) | clear (removes the current row; the log keeps the whole history).</summary>
    public Verdict? Save(VerdictInput v)
    {
        if (string.IsNullOrWhiteSpace(v.Id) || v.Verdict is not ("accept" or "reject" or "open" or "clear"))
            throw new ArgumentException("id and verdict (accept|reject|open|clear) required");
        var tags = JsonSerializer.Serialize(v.Tags.Take(12).Select(t => t.Length > 40 ? t[..40] : t));
        var comment = v.Comment.Length > 2000 ? v.Comment[..2000] : v.Comment;
        var now = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz");
        using var c = Open();
        if (IsFinal(c, v.Id)) throw new InvalidOperationException("A klip véglegesítve van, nem módosítható.");
        using var tx = c.BeginTransaction();
        void Run(string sql, params (string, object)[] ps)
        {
            using var cmd = c.CreateCommand(); cmd.Transaction = tx; cmd.CommandText = sql;
            foreach (var (n, val) in ps) cmd.Parameters.AddWithValue(n, val);
            cmd.ExecuteNonQuery();
        }
        Run("INSERT INTO verdict_log(clip_id, speaker, verdict, comment, tags, at) VALUES($id,$sp,$v,$c,$t,$at)",
            ("$id", v.Id), ("$sp", v.Speaker), ("$v", v.Verdict), ("$c", comment), ("$t", tags), ("$at", now));
        if (v.Verdict == "clear") Run("DELETE FROM verdicts WHERE clip_id=$id", ("$id", v.Id));
        else Run(@"INSERT INTO verdicts(clip_id, speaker, verdict, comment, tags, updated_at) VALUES($id,$sp,$v,$c,$t,$at)
                   ON CONFLICT(clip_id) DO UPDATE SET speaker=$sp, verdict=$v, comment=$c, tags=$t, updated_at=$at",
            ("$id", v.Id), ("$sp", v.Speaker), ("$v", v.Verdict), ("$c", comment), ("$t", tags), ("$at", now));
        if (v.Verdict != "reject") Run("DELETE FROM rejects WHERE clip_id=$id", ("$id", v.Id));
        if (v.Verdict != "reject") Run("DELETE FROM fix_requests WHERE clip_id=$id AND status='requested'", ("$id", v.Id));   // a flipped verdict withdraws the request
        tx.Commit();
        return v.Verdict == "clear" ? null : new Verdict(v.Id, v.Speaker, v.Verdict, comment, v.Tags, now);
    }
}
