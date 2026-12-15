using System.Text.Json;
using Tf2hu.Dashboard.Services;

SQLitePCL.Batteries_V2.Init();   // system libsqlite3
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddControllers().AddJsonOptions(o => o.JsonSerializerOptions.PropertyNamingPolicy = JsonNamingPolicy.CamelCase);
builder.Services.AddSingleton<DashboardPaths>();
builder.Services.AddSingleton<MetricsService>();
builder.Services.AddSingleton<StatusService>();
builder.Services.AddSingleton<CatalogService>();
builder.Services.AddSingleton<ReviewStore>();
builder.Services.AddSingleton<TranscriptService>();
builder.Services.AddSingleton<ProcessService>();
builder.WebHost.UseUrls(Environment.GetEnvironmentVariable("TF2HU_DASHBOARD_URL") ?? "http://127.0.0.1:8765");   // loopback only

var app = builder.Build();
app.MapControllers();
app.MapGet("/health", () => "ok");
app.Run();
