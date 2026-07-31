namespace insyt_intelligence.Models.Exotel
{
    public class ExotelCallsApiResponse
    {
        public ExotelMetadata? Metadata { get; set; }
        public List<ExotelCall>? Calls { get; set; }
    }

    public class ExotelMetadata
    {
        public int Total { get; set; }
        public int PageSize { get; set; }
        public string? FirstPageUri { get; set; }
        public string? PrevPageUri { get; set; }
        public string? NextPageUri { get; set; }
    }

    public class ExotelCall
    {
        public string? Sid { get; set; }
        public string? ParentCallSid { get; set; }
        public string? DateCreated { get; set; }
        public string? DateUpdated { get; set; }
        public string? AccountSid { get; set; }
        public string? To { get; set; }
        public string? From { get; set; }
        public string? PhoneNumber { get; set; }
        public string? PhoneNumberSid { get; set; }
        public string? Status { get; set; }
        public string? StartTime { get; set; }
        public string? EndTime { get; set; }
        public int Duration { get; set; }
        public decimal Price { get; set; }
        public string? Direction { get; set; }
        public string? AnsweredBy { get; set; }
        public string? ForwardedFrom { get; set; }
        public string? CallerName { get; set; }
        public string? Uri { get; set; }
        public string? CustomField { get; set; }
        public string? RecordingUrl { get; set; }
    }

    public class ExotelFetchFileResult
    {
        public string TempFilePath { get; set; } = string.Empty;
        public int TotalRecordsWritten { get; set; }
        public int MetadataTotal { get; set; }
        public int ProcessedPages { get; set; }
    }
}
