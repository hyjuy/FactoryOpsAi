using FactoryOps.Api.Data;
using System.Text.Json;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Maintenance;

// 고장·PM 겹침 검사는 "조회 후 저장"이라, 잠금 없이는 같은 설비에 동시에 들어온 두 요청이 모두 검사를 통과해 저장될 수 있습니다.
// 구간 겹침은 고유 인덱스로 막을 수 없으므로, 트랜잭션 안에서 설비별 애플리케이션 잠금(sp_getapplock)을 먼저 잡습니다.
// 같은 설비에 기록하는 다른 요청은 이 트랜잭션이 끝날 때까지 기다린 뒤 검사하므로 앞 요청이 저장한 기록을 봅니다.
internal static class MaintenanceLock
{
    // 잠금을 기다리다 포기할 때 THROW로 보내는 오류 번호 (아래 SQL의 THROW 번호와 같아야 합니다)
    public const int TimeoutError = 50001;

    // 반드시 트랜잭션 안에서 부릅니다. 잠금은 트랜잭션이 커밋·롤백될 때 풀립니다.
    // 여러 설비는 항상 Id 순서로 잠가 두 요청이 서로를 기다리는 교착을 막습니다.
    public static Task AcquireAsync(FactoryOpsDbContext database, IEnumerable<int> equipmentIds, CancellationToken cancellationToken)
    {
        // 설비 Id 목록을 JSON 매개변수 하나로 보내, 설비 수와 관계없이 한 번의 왕복으로 모두 잠급니다.
        var ids = JsonSerializer.Serialize(equipmentIds.Distinct().Order());
        return database.Database.ExecuteSqlAsync($"""
            DECLARE @id int, @result int, @resource nvarchar(255);
            DECLARE equipment_ids CURSOR LOCAL FAST_FORWARD FOR
                SELECT DISTINCT CAST([value] AS int) AS [id] FROM OPENJSON({ids}) ORDER BY [id];
            OPEN equipment_ids;
            FETCH NEXT FROM equipment_ids INTO @id;
            WHILE @@FETCH_STATUS = 0
            BEGIN
                SET @resource = CONCAT(N'MaintenanceRecords/', @id);
                EXEC @result = sp_getapplock @Resource = @resource, @LockMode = N'Exclusive', @LockOwner = N'Transaction', @LockTimeout = 15000;
                IF @result < 0
                    THROW 50001, N'Timed out waiting for another failure or PM write on the same equipment.', 1;
                FETCH NEXT FROM equipment_ids INTO @id;
            END;
            CLOSE equipment_ids;
            DEALLOCATE equipment_ids;
            """, cancellationToken);
    }

    public static bool IsTimeout(Exception error) => error is SqlException { Number: TimeoutError };
}
