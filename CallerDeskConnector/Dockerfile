FROM mcr.microsoft.com/dotnet/sdk:9.0 AS build
WORKDIR /src
COPY ["CallerDeskConnector.csproj", "./"]
RUN dotnet restore "./CallerDeskConnector.csproj"
COPY . .
RUN dotnet build "CallerDeskConnector.csproj" -c Release -o /app/build
RUN dotnet publish "CallerDeskConnector.csproj" -c Release -o /app/publish

FROM mcr.microsoft.com/dotnet/aspnet:9.0 AS final
WORKDIR /app
COPY --from=build /app/publish .
EXPOSE 5106
ENV ASPNETCORE_URLS=http://+:5106
ENTRYPOINT ["dotnet", "CallerDeskConnector.dll"]
