using PoDesk.Domain;
using PoDesk.Workers;

var builder = Host.CreateApplicationBuilder(args);

builder.Services.AddPoDomain(builder.Configuration);
builder.Services.AddHostedService<OutboxWorker>();
builder.Services.AddHostedService<SlaWorker>();

await builder.Build().RunAsync();
