using insyt_intelligence.Models.Exotel;
using insyt_intelligence.Services.Interfaces;
using insyt_intelligence.Services.Processors.Exotel;
using insyt_intelligence.Utils;
using InsytAutomation.Models;
using System.Net;
using System.Text;

namespace insyt_intelligence.Services.Implementation
{
    public class ExotelService : IExotelService
    {
        private const string DefaultS3PathTemplate = "exotel-processed/year={year}/month={month}/";

        private readonly ILogger<ExotelService> _logger;
        private readonly IConfiguration _configuration;
        private readonly ExotelProcessor _exotelProcessor;

        public ExotelService(
            ILogger<ExotelService> logger,
            IConfiguration configuration,
            ExotelProcessor exotelProcessor)
        {
            _logger = logger ?? throw new ArgumentNullException(nameof(logger));
            _configuration = configuration ?? throw new ArgumentNullException(nameof(configuration));
            _exotelProcessor = exotelProcessor ?? throw new ArgumentNullException(nameof(exotelProcessor));
        }

        public async Task<ResponseModel> ExportCallsAsync(ExotelExportCallsInput input)
        {
            try
            {
                if (input.StartDate == default || input.EndDate == default)
                {
                    return Fail("StartDate and EndDate are required.", HttpStatusCode.BadRequest);
                }

                if (input.StartDate > input.EndDate)
                {
                    return Fail("StartDate must be before EndDate.", HttpStatusCode.BadRequest);
                }

                if (string.IsNullOrWhiteSpace(input.BucketName))
                {
                    return Fail("BucketName is required.", HttpStatusCode.BadRequest);
                }

                var (apiKey, apiToken, accountSid) = GetCredentials();

                if (string.IsNullOrWhiteSpace(apiKey) ||
                    string.IsNullOrWhiteSpace(apiToken) ||
                    string.IsNullOrWhiteSpace(accountSid))
                {
                    return Fail("Exotel credentials are not configured.", HttpStatusCode.InternalServerError);
                }

                string bucketName = input.BucketName;
                string runId = Guid.NewGuid().ToString("N");
                var chunks = GetMonthlyChunks(input.StartDate, input.EndDate);

                _logger.LogInformation("Exotel: starting export. RunId: {RunId}, Chunks: {ChunkCount}, Range: {Start} to {End}",runId, chunks.Count, input.StartDate, input.EndDate);

                var uploaded = new List<string>();
                var skipped = new List<string>();
                var failures = new List<string>();

                foreach (var chunk in chunks)
                {
                    string? tempFilePath = null;

                    try
                    {
                        string startPart = chunk.ChunkStart.ToString("yyyyMMdd");
                        string endPart = chunk.ChunkEnd.ToString("yyyyMMdd");
                        string fileName = $"{runId}_{startPart}_{endPart}.json";
                        tempFilePath = Path.Combine(Path.GetTempPath(), fileName);
                        string uploadPath = BuildS3UploadPath(chunk.Year, chunk.Month);
                        string keyName = BuildS3Key(uploadPath, fileName);

                        _logger.LogInformation("Exotel: processing chunk {Year}-{Month:D2} ({ChunkStart} to {ChunkEnd}) → {Key}",chunk.Year, chunk.Month, chunk.ChunkStart, chunk.ChunkEnd, keyName);

                        var fetchResult = await _exotelProcessor.FetchAllPagesToFileAsync(apiKey, apiToken, accountSid,chunk.ChunkStart, chunk.ChunkEnd,tempFilePath, input.Status);

                        if (fetchResult == null || fetchResult.TotalRecordsWritten == 0)
                        {
                            _logger.LogWarning("Exotel: no records for chunk {Year}-{Month:D2}, skipping upload.",chunk.Year, chunk.Month);
                            skipped.Add($"{chunk.Year}-{chunk.Month:D2}");
                            continue;
                        }

                        bool uploadSuccess = await S3Utility.UploadFileToS3Async(bucketName, tempFilePath, keyName);

                        if (uploadSuccess)
                        {
                            _logger.LogInformation(
                                "Exotel: uploaded chunk {Year}-{Month:D2} — {Records} records ({Pages} pages) to {Key}",
                                chunk.Year, chunk.Month,
                                fetchResult.TotalRecordsWritten,
                                fetchResult.ProcessedPages,
                                keyName);

                            uploaded.Add(
                                $"- {keyName} ({fetchResult.TotalRecordsWritten} records, {fetchResult.ProcessedPages} pages)");
                                
                            // Run the python script to download and zip audio recordings
                            await RunPythonUploaderAsync(tempFilePath, bucketName, uploadPath, apiKey, apiToken);
                        }
                        else
                        {
                            _logger.LogError("Exotel: S3 upload failed for chunk {Year}-{Month:D2}, key {Key}",chunk.Year, chunk.Month, keyName);
                            failures.Add($"{chunk.Year}-{chunk.Month:D2}: S3 upload failed ({keyName})");
                        }
                    }
                    catch (Exception ex)
                    {
                        _logger.LogError(ex, "Exotel: chunk {Year}-{Month:D2} failed.", chunk.Year, chunk.Month);
                        failures.Add($"{chunk.Year}-{chunk.Month:D2}: {ex.Message}");
                    }
                    finally
                    {
                        if (tempFilePath != null && File.Exists(tempFilePath))
                        {
                            try { File.Delete(tempFilePath); }
                            catch (Exception ex)
                            {
                                _logger.LogWarning(ex, "Exotel: could not delete temp file {Path}", tempFilePath);
                            }
                        }
                    }
                }

                return BuildExportResponse(runId, uploaded, skipped, failures);
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "Exotel ExportCallsAsync failed.");
                return Fail("There was an issue with the Exotel Export Calls API.", HttpStatusCode.InternalServerError);
            }
        }

        private static List<ExotelMonthChunk> GetMonthlyChunks(DateTime startDate, DateTime endDate)
        {
            var chunks = new List<ExotelMonthChunk>();
            var cursor = startDate;

            while (cursor <= endDate)
            {
                var chunkStart = cursor;
                var monthEnd = new DateTime(
                    cursor.Year,
                    cursor.Month,
                    DateTime.DaysInMonth(cursor.Year, cursor.Month),
                    23, 59, 59);
                var chunkEnd = monthEnd <= endDate ? monthEnd : endDate;

                chunks.Add(new ExotelMonthChunk
                {
                    ChunkStart = chunkStart,
                    ChunkEnd = chunkEnd,
                    Year = cursor.Year,
                    Month = cursor.Month
                });

                cursor = cursor.Month == 12
                    ? new DateTime(cursor.Year + 1, 1, 1, 0, 0, 0)
                    : new DateTime(cursor.Year, cursor.Month + 1, 1, 0, 0, 0);
            }

            return chunks;
        }

        private string BuildS3UploadPath(int year, int month)
        {
            string template = _configuration["Exotel:S3PathTemplate"] ?? DefaultS3PathTemplate;
            return template
                .Replace("{year}", year.ToString("D4"), StringComparison.Ordinal)
                .Replace("{month}", month.ToString("D2"), StringComparison.Ordinal);
        }

        private static string BuildS3Key(string uploadPath, string fileName)
        {
            string normalized = uploadPath.Trim().Replace('\\', '/').TrimEnd('/');
            return string.IsNullOrEmpty(normalized) ? fileName : $"{normalized}/{fileName}";
        }

        private static ResponseModel BuildExportResponse(
            string runId,
            List<string> uploaded,
            List<string> skipped,
            List<string> failures)
        {
            var message = new StringBuilder();

            if (uploaded.Count > 0)
            {
                message.Append($"Exotel export completed (runId: {runId}). {uploaded.Count} file(s) uploaded:\n");
                message.Append(string.Join("\n", uploaded));
            }

            if (skipped.Count > 0)
            {
                if (message.Length > 0) message.Append('\n');
                message.Append($"Skipped (no data): {string.Join(", ", skipped)}");
            }

            if (failures.Count > 0)
            {
                if (message.Length > 0) message.Append('\n');
                message.Append($"Failed: {string.Join("; ", failures)}");
            }

            if (uploaded.Count > 0)
            {
                return new ResponseModel
                {
                    IsSuccess = true,
                    Message = message.ToString(),
                    Status = HttpStatusCode.OK
                };
            }

            if (failures.Count > 0)
            {
                return new ResponseModel
                {
                    IsSuccess = false,
                    Message = message.Length > 0 ? message.ToString() : "Exotel export failed for all chunks.",
                    Status = HttpStatusCode.InternalServerError
                };
            }

            return new ResponseModel
            {
                IsSuccess = false,
                Message = $"No data returned from Exotel for any month in the requested range (runId: {runId}).",
                Status = HttpStatusCode.InternalServerError
            };
        }

        private (string apiKey, string apiToken, string accountSid) GetCredentials() => (
            _configuration["Exotel:ApiKey"] ?? string.Empty,
            _configuration["Exotel:ApiToken"] ?? string.Empty,
            _configuration["Exotel:AccountSid"] ?? string.Empty
        );

        private async Task RunPythonUploaderAsync(string jsonPath, string bucketName, string uploadPath, string apiKey, string apiToken)
        {
            try
            {
                string scriptPath = _configuration["Exotel:PythonScriptPath"]
                    ?? Environment.GetEnvironmentVariable("EXOTEL_PYTHON_SCRIPT")
                    ?? "/app/scripts/download_exotel_recordings.py";
                
                if (!File.Exists(scriptPath))
                {
                    _logger.LogWarning("Python script not found at {Path}", scriptPath);
                    return;
                }

                _logger.LogInformation("Starting Python audio uploader for {JsonPath}", jsonPath);

                var startInfo = new System.Diagnostics.ProcessStartInfo
                {
                    FileName = "python",
                    Arguments = $"\"{scriptPath}\" --json-path \"{jsonPath}\" --bucket \"{bucketName}\" --prefix \"{uploadPath}\" --api-key \"{apiKey}\" --api-token \"{apiToken}\"",
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    UseShellExecute = false,
                    CreateNoWindow = true
                };

                using var process = System.Diagnostics.Process.Start(startInfo);
                if (process != null)
                {
                    process.OutputDataReceived += (s, e) => { if (!string.IsNullOrEmpty(e.Data)) _logger.LogInformation(e.Data); };
                    process.ErrorDataReceived += (s, e) => { if (!string.IsNullOrEmpty(e.Data)) _logger.LogWarning(e.Data); };
                    
                    process.BeginOutputReadLine();
                    process.BeginErrorReadLine();

                    await process.WaitForExitAsync();
                }
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "Failed to run Python uploader script.");
            }
        }

        private static ResponseModel Fail(string message, HttpStatusCode status) => new()
        {
            IsSuccess = false,
            Message = message,
            Status = status
        };
    }
}
