using insyt_intelligence.Models.Exotel;
using insyt_intelligence.Services.Interfaces;
using InsytAutomation.Models;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using System.Net;

namespace insyt_intelligence.Controllers
{
    [Route("[controller]")]
    [ApiController]
    public class ExotelController : ControllerBase
    {
        private readonly ILogger<ExotelController> _logger;
        private readonly IExotelService _exotelService;

        public ExotelController(ILogger<ExotelController> logger, IExotelService exotelService)
        {
            _logger = logger ?? throw new ArgumentNullException(nameof(logger));
            _exotelService = exotelService ?? throw new ArgumentNullException(nameof(exotelService));
        }

        /// <summary>
        /// Export Exotel call records for a date range to monthly JSON files in S3.
        /// </summary>
        /// <remarks>
        /// ## Overview
        /// Splits the requested date range into calendar-month chunks (respecting Exotel's per-query date limit),
        /// fetches every page of call records per chunk (100 per page internally), combines each chunk into one
        /// JSON file, and uploads to an auto-generated S3 path per month.
        /// Returns upload status only — no call data in the response.
        ///
        /// S3 path format (auto): `exotel/raw/year={yyyy}/month={MM}/`
        /// S3 file name format: `{runId}_{chunkStart:yyyyMMdd}_{chunkEnd:yyyyMMdd}.json` (one runId per export run).
        ///
        /// ## Example Request
        /// ```json
        /// {
        ///   "StartDate": "2019-03-01T00:00:00",
        ///   "EndDate": "2019-06-25T23:59:59",
        ///   "Status": "completed",
        ///   "BucketName": "your-s3-bucket"
        /// }
        /// ```
        ///
        /// ## Example Response
        /// ```json
        /// {
        ///   "isSuccess": true,
        ///   "message": "Exotel export completed (runId: a7f3...). 4 file(s) uploaded:\n- exotel/raw/year=2026/month=03/a7f3..._20260315_20260331.json (120 records, 2 pages)\n- exotel/raw/year=2026/month=04/a7f3..._20260401_20260430.json (890 records, 9 pages)",
        ///   "status": 200
        /// }
        /// ```
        ///
        /// ## Request Parameters
        ///
        /// | Field Name | Data Type | Mandatory | Description |
        /// |------------|-----------|-----------|-------------|
        /// | StartDate | DateTime | Required | Start of date range |
        /// | EndDate | DateTime | Required | End of date range |
        /// | Status | String | Optional | Exotel call status: completed, failed, busy, no-answer, queued |
        /// | BucketName | String | Required | S3 bucket name where JSON files will be uploaded |
        ///
        /// ## Error Scenarios
        ///
        /// | Scenario | Response |
        /// |----------|----------|
        /// | Missing or invalid dates | HTTP 400 |
        /// | No data for any month in range | HTTP 500 |
        /// | All chunks failed | HTTP 500 |
        /// | Partial chunk failure | HTTP 200 with failed chunks listed in message |
        /// | Unexpected exception | HTTP 500 with Error ID |
        /// </remarks>
        [Authorize]
        [HttpPost("export-calls")]
        public async Task<ActionResult<ResponseModel>> ExportCallsAsync([FromBody] ExotelExportCallsInput input)
        {
            if (!ModelState.IsValid)
            {
                return BadRequest(new ResponseModel
                {
                    IsSuccess = false,
                    Message = "Invalid input model",
                    Status = HttpStatusCode.BadRequest
                });
            }

            try
            {
                _logger.LogInformation("Starting Exotel Export-Calls. StartDate: {Start}, EndDate: {End}, Status: {Status}",input.StartDate, input.EndDate, input.Status ?? "all");

                var response = await _exotelService.ExportCallsAsync(input);

                if (!response.IsSuccess)
                {
                    _logger.LogWarning("Exotel Export-Calls completed with errors: {Message}", response.Message);
                    return StatusCode((int)response.Status, response);
                }

                _logger.LogInformation("Successfully completed Exotel Export-Calls. StartDate: {Start}, EndDate: {End}",input.StartDate, input.EndDate);
                return Ok(response);
            }
            catch (Exception ex)
            {
                var errorId = Guid.NewGuid();
                _logger.LogError(ex, "Error in Exotel Export-Calls. ErrorId: {ErrorId}", errorId);

                return StatusCode(
                    StatusCodes.Status500InternalServerError,
                    new ResponseModel
                    {
                        IsSuccess = false,
                        Message = $"An unexpected error occurred. Error ID: {errorId}",
                        Status = HttpStatusCode.InternalServerError
                    });
            }
        }
    }
}
