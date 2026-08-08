using System.Text.Json;
using System.Text.Json.Serialization;
using CallerDeskConnector.Models;
using Microsoft.Extensions.Configuration;

namespace CallerDeskConnector.Services
{
    // API specific classes
    public class ApiCallerDeskCall
    {
        [JsonPropertyName("id")]
        public string Id { get; set; } = string.Empty;
        
        [JsonPropertyName("caller_num")]
        public string CallerNum { get; set; } = string.Empty;
        
        [JsonPropertyName("deskphone")]
        public string Deskphone { get; set; } = string.Empty;
        
        [JsonPropertyName("total_duration")]
        public string TotalDuration { get; set; } = string.Empty;
        
        [JsonPropertyName("callstatus")]
        public string CallStatus { get; set; } = string.Empty;
        
        [JsonPropertyName("file")]
        public string File { get; set; } = string.Empty;
        
        [JsonPropertyName("call_date")]
        public string CallDate { get; set; } = string.Empty;
    }

    public class ApiCallerDeskResponse
    {
        [JsonPropertyName("type")]
        public string Status { get; set; } = string.Empty;
        
        [JsonPropertyName("result")]
        public List<ApiCallerDeskCall> Result { get; set; } = new List<ApiCallerDeskCall>();
        
        [JsonPropertyName("total_page")]
        public int TotalPage { get; set; }
    }

    public class CallerDeskService
    {
        private readonly HttpClient _httpClient;
        private readonly string _apiKey;
        private readonly string _baseUrl = "https://app.callerdesk.io/api";

        public CallerDeskService(HttpClient httpClient, IConfiguration configuration)
        {
            _httpClient = httpClient;
            _apiKey = configuration["CallerDesk:ApiKey"] ?? string.Empty;
        }

        public async Task<List<CallerDeskCall>> FetchCallsAsync(string startDate, string endDate)
        {
            var allCalls = new List<CallerDeskCall>();
            int page = 1;
            int totalPage = 1;

            while (page <= totalPage)
            {
                var url = $"{_baseUrl}/call_list_v2";
                
                var contentData = new FormUrlEncodedContent(new[]
                {
                    new KeyValuePair<string, string>("authcode", _apiKey),
                    new KeyValuePair<string, string>("start_date", startDate),
                    new KeyValuePair<string, string>("end_date", endDate),
                    new KeyValuePair<string, string>("current_page", page.ToString())
                });
                
                try
                {
                    var response = await _httpClient.PostAsync(url, contentData);
                    response.EnsureSuccessStatusCode();

                    var content = await response.Content.ReadAsStringAsync();
                    var options = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };
                    var result = JsonSerializer.Deserialize<ApiCallerDeskResponse>(content, options);

                    if (result != null && result.Result != null && result.Result.Count > 0)
                    {
                        foreach(var apiCall in result.Result)
                        {
                            int duration = 0;
                            int.TryParse(apiCall.TotalDuration, out duration);

                            if (!string.IsNullOrEmpty(apiCall.CallStatus) && apiCall.CallStatus.Equals("ANSWER", StringComparison.OrdinalIgnoreCase))
                            {
                                allCalls.Add(new CallerDeskCall
                                {
                                    Id = apiCall.Id,
                                    From = apiCall.CallerNum,
                                    To = apiCall.Deskphone,
                                    Duration = duration,
                                    Status = apiCall.CallStatus,
                                    RecordingUrl = apiCall.File,
                                    CreatedAt = apiCall.CallDate
                                });
                            }
                        }
                        
                        // Update total pages based on the API response
                        if (result.TotalPage > 0)
                        {
                            totalPage = result.TotalPage;
                        }
                        page++;
                    }
                    else
                    {
                        break;
                    }
                }
                catch (Exception ex)
                {
                    Console.WriteLine($"Error fetching page {page}: {ex.Message}");
                    break;
                }
            }

            return allCalls;
        }
    }
}
