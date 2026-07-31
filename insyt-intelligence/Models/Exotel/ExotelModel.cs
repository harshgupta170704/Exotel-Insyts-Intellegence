using System.ComponentModel.DataAnnotations;

namespace insyt_intelligence.Models.Exotel
{
    public class ExotelExportCallsInput
    {
        /// <summary>
        /// Start of the call fetch window (ISO 8601 format)
        /// </summary>
        /// <example>2026-06-15T00:00:00</example>
        [Required]
        public DateTime StartDate { get; set; }

        /// <summary>
        /// End of the call fetch window (ISO 8601 format). Must be greater than or equal to StartDate
        /// </summary>
        /// <example>2026-06-15T23:59:59</example>
        [Required]
        public DateTime EndDate { get; set; }

        /// <summary>
        /// S3 bucket name where the JSON file will be uploaded
        /// </summary>
        /// <example>your-s3-bucket</example>
        [Required]
        public string BucketName { get; set; } = string.Empty;

        /// <summary>
        /// Optional Exotel call status filter: queued, completed, failed, busy, no-answer.
        /// </summary>
        /// <example>completed</example>
        public string? Status { get; set; }
    }

    public class ExotelMonthChunk
    {
        public DateTime ChunkStart { get; init; }
        public DateTime ChunkEnd { get; init; }
        public int Year { get; init; }
        public int Month { get; init; }
    }
}
