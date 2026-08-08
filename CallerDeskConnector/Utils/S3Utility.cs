using Amazon;
using Amazon.S3;
using Amazon.S3.Model;
using Microsoft.Extensions.Configuration;
using System.Text.Json;
using System.Text;

namespace CallerDeskConnector.Utils
{
    public class S3Utility
    {
        private readonly IAmazonS3 _s3Client;
        private readonly string _bucketName;
        private readonly string _prefix;

        public S3Utility(IConfiguration configuration)
        {
            var accessKey = configuration["AWS:AccessKey"];
            var secretKey = configuration["AWS:SecretKey"];
            var region = configuration["AWS:Region"] ?? "ap-south-1";
            
            _bucketName = configuration["AWS:BucketName"] ?? "bsc-file-automation";
            _prefix = configuration["AWS:Prefix"] ?? "CallerDesk/";

            if (!string.IsNullOrEmpty(accessKey) && !string.IsNullOrEmpty(secretKey))
            {
                var awsCredentials = new Amazon.Runtime.BasicAWSCredentials(accessKey, secretKey);
                _s3Client = new AmazonS3Client(awsCredentials, RegionEndpoint.GetBySystemName(region));
            }
            else
            {
                _s3Client = new AmazonS3Client(RegionEndpoint.GetBySystemName(region));
            }
        }

        public async Task<string> UploadJsonMetadataAsync(object data, string startDate, string endDate)
        {
            var jsonString = JsonSerializer.Serialize(data, new JsonSerializerOptions { WriteIndented = true });
            
            var dt = DateTime.Parse(startDate);
            var year = dt.ToString("yyyy");
            var month = dt.ToString("MM");
            
            var prefixPath = _prefix.EndsWith("/") ? _prefix : _prefix + "/";
            var key = $"{prefixPath}metadata/year={year}/month={month}/{startDate}_to_{endDate}_calls.json";

            using var stream = new MemoryStream(Encoding.UTF8.GetBytes(jsonString));

            var putRequest = new PutObjectRequest
            {
                BucketName = _bucketName,
                Key = key,
                InputStream = stream,
                ContentType = "application/json"
            };

            var response = await _s3Client.PutObjectAsync(putRequest);
            return key;
        }
    }
}
