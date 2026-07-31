using insyt_intelligence.Models.Exotel;
using InsytAutomation.Models;

namespace insyt_intelligence.Services.Interfaces
{
    public interface IExotelService
    {
        Task<ResponseModel> ExportCallsAsync(ExotelExportCallsInput input);
    }
}
