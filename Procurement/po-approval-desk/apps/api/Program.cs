using System.Text;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using PoDesk.Api;
using PoDesk.Api.Endpoints;
using PoDesk.Contracts;
using PoDesk.Domain;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddPoDomain(builder.Configuration);
builder.Services.Configure<JwtOptions>(builder.Configuration.GetSection("Jwt"));
var jwt = builder.Configuration.GetSection("Jwt").Get<JwtOptions>() ?? new JwtOptions();
if (jwt.Key.Length < 32) throw new InvalidOperationException("Jwt:Key must be at least 32 characters (set Jwt__Key).");

builder.Services.AddSingleton<TokenService>();
builder.Services.AddScoped<Mapper>();
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme).AddJwtBearer(o =>
{
    o.MapInboundClaims = false;
    o.TokenValidationParameters = new TokenValidationParameters
    {
        ValidIssuer = jwt.Issuer, ValidAudience = jwt.Audience,
        IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(jwt.Key)),
        RoleClaimType = "role", NameClaimType = "sub", ClockSkew = TimeSpan.FromMinutes(1),
    };
});
builder.Services.AddAuthorization();
builder.Services.ConfigureHttpJsonOptions(o => Json.Configure(o.SerializerOptions));
builder.Services.AddOpenApi();
builder.Services.AddCors(o => o.AddPolicy("web", p => p
    .WithOrigins(builder.Configuration.GetSection("Cors:Origins").Get<string[]>() ?? ["http://localhost:5100"])
    .AllowAnyHeader().AllowAnyMethod().WithExposedHeaders("Idempotent-Replayed", "X-Request-Id")));

var app = builder.Build();

await app.Services.InitializeDatabaseAsync(builder.Configuration.GetValue<bool>("Seed:Demo"));

app.UseCors("web");
app.UseAuthentication();
app.UseAuthorization();
app.UseMiddleware<RequestContextMiddleware>();
app.UseMiddleware<IdempotencyMiddleware>();
app.UseMiddleware<ErrorMappingMiddleware>();

app.MapOpenApi("/openapi/{documentName}.json").AllowAnonymous();

var api = app.MapGroup("/api/v1").RequireAuthorization().AddEndpointFilter<ValidationFilter>();
CoreEndpoints.Map(api);
SourcingEndpoints.Map(api);
FulfilmentEndpoints.Map(api);

app.Run();

public partial class Program;
