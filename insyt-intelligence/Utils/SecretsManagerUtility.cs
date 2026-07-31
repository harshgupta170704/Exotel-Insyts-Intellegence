using Amazon;
using Amazon.SecretsManager;
using Amazon.SecretsManager.Model;
using System.Text.Json;

namespace insyt_intelligence.Utils
{
    public static class SecretsManagerUtility
    {
        public static IConfiguration? Configuration { get; set; }

        public static Dictionary<string, string> GetSecrets(string secretName)
        {
            var region = Configuration?["AWS:Region"] ?? "ap-south-1";
            using var client = new AmazonSecretsManagerClient(RegionEndpoint.GetBySystemName(region));
            var response = client.GetSecretValueAsync(new GetSecretValueRequest
            {
                SecretId = secretName
            }).GetAwaiter().GetResult();

            return JsonSerializer.Deserialize<Dictionary<string, string>>(response.SecretString)
                   ?? new Dictionary<string, string>();
        }
    }
}
