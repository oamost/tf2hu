namespace Tf2hu.Dashboard.Models;

/// <summary>One reviewable clip: a speech/tts or nonspeech/rvc_only row of state/lines.tsv with its existing audio variants.</summary>
public record Clip(string Id, string Speaker, string Path, string Category, string Rule, string Tags, string Hu, string En,
                   string Dur, bool Mvm, List<string> Variants, string Engine, string Gate, double? Wer, string Cls,
                   string Wflags = "", bool Suggested = false, double? HuDur = null,
                   double? EnLufs = null, double? HuLufs = null, double? HuTp = null,
                   double? Semitones = null, double? LowEn = null, double? LowHu = null, bool Thin = false,
                   List<string>? Takes = null, string Installed = "", string TakeInfo = "", string TtsText = "",
                   string Repair = "", List<string>? U1Takes = null, string U1Installed = "");

/// <summary>Played seconds (review v2): what the owner actually listened to, per clip side.</summary>
public class ListenInput
{
    public string Id { get; set; } = "";
    public string Speaker { get; set; } = "";
    public string Which { get; set; } = "";
    public double Seconds { get; set; }
}

public record Verdict(string Id, string Speaker, [property: System.Text.Json.Serialization.JsonPropertyName("verdict")] string Value,
                      string Comment, List<string> Tags, string Ts);

/// <summary>A fix applied to a rejected clip by run/apply_review.py (written to the same SQLite database).</summary>
public record Fix(string Id, string Speaker, string Action, string OriginalComment, string Detail, string Status, string AppliedAt);

/// <summary>A clip the review wave finalized (run/apply_review.py finalize): locked for the owner, protected from later pipeline changes.</summary>
public record Final(string Id, string Speaker, string FinalizedAt, string Source, string Files);

/// <summary>What the owner wrote about a rejected clip: the fault and the wanted new takes (status requested = yellow, done = handled).</summary>
public record FixRequest(string Id, string Speaker, string Reason, string Variants, string Status, string RequestedAt, string UpdatedAt);

public class FixRequestInput
{
    public string Id { get; set; } = "";
    public string Speaker { get; set; } = "";
    public string Reason { get; set; } = "";
    public string Variants { get; set; } = "";
}

/// <summary>One planned take (A..J) of a clip: the Drama 3 input of that take, what the machine heard, whether the gate passed it.</summary>
public record TakeDetail(string Label, string Text, string Hyp, bool Pass, bool HasAudio);

public class StyleInput
{
    public string Id { get; set; } = "";
    public string Speaker { get; set; } = "";
    public string Style { get; set; } = "";
}

public class VerdictInput
{
    public string Id { get; set; } = "";
    public string Speaker { get; set; } = "";
    public string Verdict { get; set; } = "";
    public string Comment { get; set; } = "";
    public List<string> Tags { get; set; } = new();
}
