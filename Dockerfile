FROM mcr.microsoft.com/dotnet/sdk:10.0 AS source
WORKDIR /workspace
COPY FactoryOps.sln ./
COPY src/ ./src/
COPY tests/ ./tests/

FROM source AS build
RUN dotnet publish src/FactoryOps.Api/FactoryOps.Api.csproj --configuration Release --output /app

FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS runtime
WORKDIR /app
COPY --from=build /app ./
USER $APP_UID
ENTRYPOINT ["dotnet", "FactoryOps.Api.dll"]
