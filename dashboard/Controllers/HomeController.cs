using Microsoft.AspNetCore.Mvc;
using Tf2hu.Dashboard.Services;

namespace Tf2hu.Dashboard.Controllers;

public class HomeController : Controller
{
    /// <summary>The dashboard page itself: review.html in the repository root (one copy, no duplicate view).</summary>
    [HttpGet("/")]
    [HttpGet("/review.html")]
    public IActionResult Index([FromServices] DashboardPaths p) =>
        System.IO.File.Exists(p.Html) ? PhysicalFile(p.Html, "text/html; charset=utf-8") : NotFound("review.html missing");
}
