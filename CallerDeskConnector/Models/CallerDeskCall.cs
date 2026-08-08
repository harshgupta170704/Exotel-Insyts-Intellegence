namespace CallerDeskConnector.Models
{
    public class CallerDeskCall
    {
        public string Id { get; set; } = string.Empty;
        public string From { get; set; } = string.Empty;
        public string To { get; set; } = string.Empty;
        public int Duration { get; set; }
        public string Status { get; set; } = string.Empty;
        public string RecordingUrl { get; set; } = string.Empty;
        public string CreatedAt { get; set; } = string.Empty;
    }
}
