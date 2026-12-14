namespace Tf2hu.Dashboard.Services;

/// <summary>Locations of the repository and the data volume (the same layout as paths.py).</summary>
public class DashboardPaths
{
    public string Root { get; }
    public string Data { get; }
    public string State => Path.Combine(Data, "state");
    public string ReviewDir => Path.Combine(State, "review");
    public string DbFile => Path.Combine(ReviewDir, "review.db");
    public string Html => Path.Combine(Root, "review.html");
    /// <summary>The game's English VO archive (the original audio lives inside it); set by review.sh from paths.game_root(), empty when unknown.</summary>
    public string GameVpk => Environment.GetEnvironmentVariable("TF2HU_GAME_VPK") ?? "";

    public DashboardPaths(IWebHostEnvironment env)
    {
        Root = Environment.GetEnvironmentVariable("TF2HU_ROOT") ?? Path.GetFullPath(Path.Combine(env.ContentRootPath, ".."));
        Data = Environment.GetEnvironmentVariable("TF2HU_DATA") ?? "/data/project/tf2hu";
        Directory.CreateDirectory(ReviewDir);
    }
}
