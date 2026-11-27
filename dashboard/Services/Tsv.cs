using System.Text;

namespace Tf2hu.Dashboard.Services;

/// <summary>Tab-separated reader with the same quoting rules as Python's csv module (a field that starts with " is quoted).</summary>
public static class Tsv
{
    public static List<Dictionary<string, string>> Read(string path)
    {
        var rows = new List<Dictionary<string, string>>();
        if (!File.Exists(path)) return rows;
        var text = File.ReadAllText(path, Encoding.UTF8);
        var records = Parse(text);
        if (records.Count == 0) return rows;
        var header = records[0];
        for (var i = 1; i < records.Count; i++)
        {
            var rec = records[i];
            if (rec.Count == 1 && rec[0].Length == 0) continue;
            var row = new Dictionary<string, string>();
            for (var c = 0; c < header.Count; c++) row[header[c]] = c < rec.Count ? rec[c] : "";
            rows.Add(row);
        }
        return rows;
    }

    static List<List<string>> Parse(string s)
    {
        var records = new List<List<string>>();
        var rec = new List<string>();
        var field = new StringBuilder();
        var i = 0;
        while (i < s.Length)
        {
            if (field.Length == 0 && s[i] == '"')
            {
                i++;
                while (i < s.Length)
                {
                    if (s[i] == '"') { if (i + 1 < s.Length && s[i + 1] == '"') { field.Append('"'); i += 2; continue; } i++; break; }
                    field.Append(s[i++]);
                }
                continue;
            }
            var ch = s[i++];
            if (ch == '\t') { rec.Add(field.ToString()); field.Clear(); }
            else if (ch == '\n' || ch == '\r')
            {
                if (ch == '\r' && i < s.Length && s[i] == '\n') i++;
                rec.Add(field.ToString()); field.Clear(); records.Add(rec); rec = new List<string>();
            }
            else field.Append(ch);
        }
        if (field.Length > 0 || rec.Count > 0) { rec.Add(field.ToString()); records.Add(rec); }
        return records;
    }
}
