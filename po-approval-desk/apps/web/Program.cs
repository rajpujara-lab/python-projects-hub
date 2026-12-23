var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();

// Runtime configuration for the SPA: where the REST API lives.
var apiBase = app.Configuration["Api:BaseUrl"] ?? "http://localhost:5200";
app.MapGet("/config.js", () => Results.Text($"window.PODESK_API = {System.Text.Json.JsonSerializer.Serialize(apiBase)};", "application/javascript"));

app.UseDefaultFiles();
app.UseStaticFiles();
app.MapFallbackToFile("index.html");

app.Run();
