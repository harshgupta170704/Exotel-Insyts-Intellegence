using Amazon;
using Amazon.S3;
using Amazon.S3.Transfer;

namespace insyt_intelligence.Utils
{
    public static class S3Utility
    {
        public static IConfiguration? Configuration { get; set; }

        public static async Task<bool> UploadFileToS3Async(string bucketName, string filePath, string keyName)
        {
            try
            {
                var region = Configuration?["AWS:Region"] ?? "ap-south-1";
                using var client = new AmazonS3Client(RegionEndpoint.GetBySystemName(region));
                using var transferUtility = new TransferUtility(client);

                await transferUtility.UploadAsync(new TransferUtilityUploadRequest
                {
                    BucketName = bucketName,
                    FilePath = filePath,
                    Key = keyName,
                    ContentType = "application/json"
                });

                return true;
            }
            catch (Exception)
            {
                return false;
            }
        }
    }
}
