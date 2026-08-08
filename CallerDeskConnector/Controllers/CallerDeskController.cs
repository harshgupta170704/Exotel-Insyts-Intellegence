using Microsoft.AspNetCore.Mvc;
using CallerDeskConnector.Services;
using CallerDeskConnector.Utils;

namespace CallerDeskConnector.Controllers
{
    [ApiController]
    [Route("api/[controller]")]
    public class CallerDeskController : ControllerBase
    {
        private readonly CallerDeskService _callerDeskService;
        private readonly S3Utility _s3Utility;

        public CallerDeskController(CallerDeskService callerDeskService, S3Utility s3Utility)
        {
            _callerDeskService = callerDeskService;
            _s3Utility = s3Utility;
        }

        [HttpGet("fetch")]
        public async Task<IActionResult> FetchAndUploadCalls([FromQuery] string startDate, [FromQuery] string endDate)
        {
            try
            {
                // 1. Fetch data from CallerDesk
                var calls = await _callerDeskService.FetchCallsAsync(startDate, endDate);

                if (calls.Count == 0)
                {
                    return Ok(new { Message = "No calls found for the given date range." });
                }

                // 2. Upload the raw JSON data to S3
                var s3Key = await _s3Utility.UploadJsonMetadataAsync(calls, startDate, endDate);

                return Ok(new 
                { 
                    Message = "Successfully fetched and uploaded calls to S3.", 
                    CallCount = calls.Count,
                    S3Location = s3Key
                });
            }
            catch (Exception ex)
            {
                return StatusCode(500, new { Error = "An error occurred while processing the request.", Details = ex.Message });
            }
        }
    }
}
