using insyt_intelligence.Models.Exotel;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Web;

namespace insyt_intelligence.Services.Processors.Exotel
{
    public class ExotelProcessor
    {
        private readonly ILogger<ExotelProcessor> _logger;
        private const string BaseUrl = "https://api.exotel.com";
        private const int PageSize = 100;
        private const int PageDelayMs = 300;

        private static readonly HashSet<string> ValidStatuses = new(StringComparer.OrdinalIgnoreCase)
        {
            "queued", "ringing", "in-progress", "completed", "failed", "busy", "no-answer"
        };

        private static readonly JsonSerializerOptions JsonOptions = new()
        {
            PropertyNameCaseInsensitive = true,
            WriteIndented = true
        };

        public ExotelProcessor(ILogger<ExotelProcessor> logger)
        {
            _logger = logger ?? throw new ArgumentNullException(nameof(logger));
        }

        public async Task<ExotelFetchFileResult?> FetchAllPagesToFileAsync(
            string apiKey, string apiToken, string accountSid,
            DateTime startDate, DateTime endDate,
            string tempFilePath, string? status = null)
        {
            string? normalizedStatus = NormalizeStatus(status);
            string dateFilter = BuildDateFilter(startDate, endDate);
            string? nextUrl = BuildInitialUrl(accountSid, dateFilter, normalizedStatus);

            int page = 0;
            int totalWritten = 0;
            int metadataTotal = 0;

            await using var fileStream = new FileStream(
                tempFilePath, FileMode.Create, FileAccess.Write, FileShare.None);

            await using var writer = new Utf8JsonWriter(fileStream, new JsonWriterOptions
            {
                Indented = true
            });

            writer.WriteStartArray();

            while (!string.IsNullOrWhiteSpace(nextUrl))
            {
                page++;
                _logger.LogInformation("Exotel: fetching page {Page} — {Url}", page, nextUrl);

                var response = await GetAsync(apiKey, apiToken, nextUrl);

                if (page == 1)
                    metadataTotal = response?.Metadata?.Total ?? 0;

                if (response?.Calls == null || response.Calls.Count == 0)
                {
                    _logger.LogInformation("Exotel: no records on page {Page}, stopping.", page);
                    break;
                }

                foreach (var call in response.Calls)
                {
                    JsonSerializer.Serialize(writer, call, JsonOptions);
                    totalWritten++;
                }

                await writer.FlushAsync();

                _logger.LogInformation(
                    "Exotel: page {Page} — {Count} records. Written so far: {Total} / {MetaTotal}",
                    page, response.Calls.Count, totalWritten, metadataTotal);

                nextUrl = BuildNextUrl(accountSid, dateFilter, normalizedStatus, response.Metadata?.NextPageUri);

                if (!string.IsNullOrWhiteSpace(nextUrl))
                    await Task.Delay(PageDelayMs);
            }

            writer.WriteEndArray();
            await writer.FlushAsync();

            if (totalWritten == 0)
            {
                _logger.LogWarning("Exotel: no records written to file.");
                return null;
            }

            _logger.LogInformation(
                "Exotel: completed. Pages={Pages}, Records={Records}, MetadataTotal={MetaTotal}",
                page, totalWritten, metadataTotal);

            return new ExotelFetchFileResult
            {
                TempFilePath = tempFilePath,
                TotalRecordsWritten = totalWritten,
                MetadataTotal = metadataTotal,
                ProcessedPages = page
            };
        }

        private async Task<ExotelCallsApiResponse?> GetAsync(string apiKey, string apiToken, string url)
        {
            string credentials = Convert.ToBase64String(Encoding.UTF8.GetBytes($"{apiKey}:{apiToken}"));

            using var client = new HttpClient();
            client.Timeout = TimeSpan.FromMinutes(5);
            client.DefaultRequestHeaders.Authorization =
                new AuthenticationHeaderValue("Basic", credentials);

            var httpResponse = await client.GetAsync(url);

            if (!httpResponse.IsSuccessStatusCode)
            {
                var errorBody = await httpResponse.Content.ReadAsStringAsync();
                _logger.LogError(
                    "Exotel API error. Status: {Status}, Body: {Body}",
                    httpResponse.StatusCode, errorBody);
                return null;
            }

            var json = await httpResponse.Content.ReadAsStringAsync();
            return JsonSerializer.Deserialize<ExotelCallsApiResponse>(json, JsonOptions);
        }

        /// <summary>
        /// Matches Exotel curl: DateCreated=...&amp;Status=completed&amp;PageSize=100
        /// </summary>
        private static string BuildInitialUrl(string accountSid, string dateFilter, string? status)
        {
            string url = $"{BaseUrl}/v1/Accounts/{accountSid}/Calls.json?DateCreated={dateFilter}";

            if (!string.IsNullOrWhiteSpace(status))
                url += $"&Status={Uri.EscapeDataString(status)}";

            url += $"&PageSize={PageSize}";
            return url;
        }

        private static string BuildDateFilter(DateTime start, DateTime end)
        {
            string raw = $"gte:{start:yyyy-MM-dd HH:mm:ss};lte:{end:yyyy-MM-dd HH:mm:ss}";
            return Uri.EscapeDataString(raw).Replace("%20", "+");
        }

        private static string? BuildNextUrl(
            string accountSid, string dateFilter, string? status, string? nextPageUri)
        {
            if (string.IsNullOrWhiteSpace(nextPageUri))
                return null;

            string fullUrl = nextPageUri.StartsWith("http", StringComparison.OrdinalIgnoreCase)
                ? nextPageUri
                : $"{BaseUrl}/{nextPageUri.TrimStart('/')}";

            var query = HttpUtility.ParseQueryString(new Uri(fullUrl).Query);
            string? after = query["After"];

            if (string.IsNullOrWhiteSpace(after))
                return null;

            string url = BuildInitialUrl(accountSid, dateFilter, status);
            return $"{url}&After={Uri.EscapeDataString(after)}";
        }

        private static string? NormalizeStatus(string? status)
        {
            if (string.IsNullOrWhiteSpace(status))
                return null;

            status = status.Trim();

            if (status.Equals("string", StringComparison.OrdinalIgnoreCase) ||
                status.Equals("null", StringComparison.OrdinalIgnoreCase))
                return null;

            return ValidStatuses.Contains(status) ? status : null;
        }
    }
}
