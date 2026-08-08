using CallerDeskConnector.Services;
using CallerDeskConnector.Utils;
using Scalar.AspNetCore;

var builder = WebApplication.CreateBuilder(args);

// Add services to the container.
builder.Services.AddControllers();
// Learn more about configuring OpenAPI at https://aka.ms/aspnet/openapi
builder.Services.AddOpenApi();

// Register our custom services for Dependency Injection
builder.Services.AddHttpClient<CallerDeskService>();
builder.Services.AddSingleton<S3Utility>();

var app = builder.Build();

// Configure the HTTP request pipeline.
if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
    app.MapScalarApiReference(); // Modern UI alternative to Swagger for .NET 9
}

app.UseHttpsRedirection();

app.UseAuthorization();

app.MapControllers();

app.Run();
