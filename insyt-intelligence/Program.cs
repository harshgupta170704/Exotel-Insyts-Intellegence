using Amazon;
using DotNetEnv;
using insyt_intelligence.Services.Implementation;
using insyt_intelligence.Services.Interfaces;
using insyt_intelligence.Services.Processors.Exotel;
using insyt_intelligence.Utils;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using Microsoft.OpenApi.Models;
using Serilog;
using System.Reflection;
using System.Text;

var builder = WebApplication.CreateBuilder(args);
var environmentName = builder.Environment.EnvironmentName.ToLower();
var secretName = $"insyt-intelligence-vault-{environmentName}";

Console.WriteLine($"Starting application in {builder.Environment.EnvironmentName} environment");
Console.WriteLine($"Loading secrets from: {secretName}");

// Load secrets from AWS Secrets Manager BEFORE other configuration
builder.Configuration.AddSecretsManager(
    credentials: null,
    region: RegionEndpoint.APSouth1,
    configurator: options =>
    {
        options.SecretFilter = entry => entry.Name.StartsWith(secretName);
        options.KeyGenerator = (entry, key) =>
            key.Replace($"{secretName}:", "");
    });

// Sentry
builder.WebHost.UseSentry(options =>
{
    options.Dsn = builder.Configuration["Sentry:Dsn"];
    options.TracesSampleRate = builder.Configuration.GetValue<double>("Sentry:TracesSampleRate");
    options.Debug = builder.Configuration.GetValue<bool>("Sentry:Debug");
    options.CaptureFailedRequests = true;
    options.AttachStacktrace = true;
    options.AutoSessionTracking = true;
    options.SendDefaultPii = true;
    options.IncludeActivityData = true;
});

Log.Logger = new LoggerConfiguration()
    .ReadFrom.Configuration(builder.Configuration)
    .Enrich.FromLogContext()
    .Enrich.WithMachineName()
    .Enrich.WithThreadId()
    .WriteTo.Console(outputTemplate: "[{Timestamp:yyyy-MM-dd HH:mm:ss.fff zzz}] [Level: {Level:u3}] {Message:lj}{NewLine}{Exception}")
    .WriteTo.File("logs/log-.txt",
                  rollingInterval: RollingInterval.Day,
                  retainedFileCountLimit: 10,
                  outputTemplate: "[{Timestamp:yyyy-MM-dd HH:mm:ss.fff zzz}] [Machine: {MachineName}] [ThreadId: {ThreadId}] [Level: {Level:u3}] {Message:lj}{NewLine}{Exception}")
    .CreateLogger();

builder.Services.AddControllers();
builder.Services.AddHttpClient();
builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(options =>
{
    var xmlFile = $"{Assembly.GetExecutingAssembly().GetName().Name}.xml";
    var xmlPath = Path.Combine(AppContext.BaseDirectory, xmlFile);
    if (File.Exists(xmlPath))
        options.IncludeXmlComments(xmlPath);

    options.AddSecurityDefinition("Bearer", new OpenApiSecurityScheme
    {
        Scheme = "Bearer",
        BearerFormat = "JWT",
        In = ParameterLocation.Header,
        Name = "Authorization",
        Description = "Bearer Authentication with JWT Token",
        Type = SecuritySchemeType.Http
    });
    options.AddSecurityRequirement(new OpenApiSecurityRequirement
    {
        {
            new OpenApiSecurityScheme
            {
                Reference = new OpenApiReference
                {
                    Id = "Bearer",
                    Type = ReferenceType.SecurityScheme
                }
            },
            new List<string>()
        }
    });
});

builder.Services.AddAuthentication(options =>
{
    options.DefaultAuthenticateScheme = JwtBearerDefaults.AuthenticationScheme;
    options.DefaultChallengeScheme = JwtBearerDefaults.AuthenticationScheme;
    options.DefaultScheme = JwtBearerDefaults.AuthenticationScheme;
}).AddJwtBearer(o =>
{
    o.TokenValidationParameters = new TokenValidationParameters
    {
        ValidIssuer = builder.Configuration["Jwt:Issuer"],
        ValidAudience = builder.Configuration["Jwt:Audience"],
        IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(builder.Configuration["Jwt:Key"] ?? "default-dev-key-at-least-32-chars-long!!")),
        ValidateIssuer = true,
        ValidateAudience = true,
        ValidateLifetime = true,
        ValidateIssuerSigningKey = true
    };
    o.Events = new JwtBearerEvents
    {
        OnAuthenticationFailed = context =>
        {
            context.Response.Headers.Append("Authentication-Failed", context.Exception.Message);
            return Task.CompletedTask;
        }
    };
});
builder.Services.AddAuthorization();

// Register only Exotel services
builder.Services.AddSingleton<IExotelService, ExotelService>();
builder.Services.AddSingleton<ExotelProcessor>();

SecretsManagerUtility.Configuration = builder.Configuration;
S3Utility.Configuration = builder.Configuration;

var app = builder.Build();
app.Urls.Add("http://0.0.0.0:5105");

try { Env.Load(); } catch { /* .env file optional in container */ }

app.Use(async (context, next) =>
{
    string requestOrigin;
    string user;

    if (context.Request.Headers.TryGetValue("X-Origin", out var originHeader))
        requestOrigin = originHeader.ToString();
    else if (context.Request.Path.StartsWithSegments("/swagger") ||
             context.Request.Headers["Referer"].ToString().Contains("/swagger", StringComparison.OrdinalIgnoreCase))
        requestOrigin = "Swagger";
    else
        requestOrigin = "Console";

    if (context.Request.Headers.TryGetValue("X-User", out var userHeader))
        user = userHeader.ToString();
    else
        user = "developer";

    using (Serilog.Context.LogContext.PushProperty("RequestOrigin", requestOrigin))
    using (Serilog.Context.LogContext.PushProperty("User", user))
    {
        await next.Invoke();
    }
});

if (app.Environment.IsDevelopment())
    app.UseDeveloperExceptionPage();

app.UseSwagger();
app.UseSwaggerUI(options =>
{
    options.SwaggerEndpoint("/swagger/v1/swagger.json", "v1");

    var environment = app.Environment.EnvironmentName;
    bool isDevelopment = environment == "Development";
    bool prefillToken = true;

    if (isDevelopment && prefillToken)
    {
        try
        {
            var secrets = SecretsManagerUtility.GetSecrets("insyt-automation-secret");
            string token = secrets["swagger-jwt-auth-token"];
            string escapedToken = System.Text.Json.JsonSerializer.Serialize(token).Trim('"');
            options.UseRequestInterceptor($"function(request) {{ request.headers['Authorization'] = 'Bearer {escapedToken}'; return request; }}");
        }
        catch { /* Token prefill is optional */ }
    }
});

app.UseHttpsRedirection();
app.UseAuthorization();
app.MapControllers();
app.Run();
