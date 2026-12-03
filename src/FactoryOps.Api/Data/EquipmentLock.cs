using System.Text.Json;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Data;

// "조회 후 저장"하는 검사는 잠금 없이는 같은 설비에 동시에 들어온 두 요청이 모두 같은 상태를 보고 저장할 수 있습니다.
// 트랜잭션 안에서 설비별 애플리케이션 잠금(sp_getapplock)을 먼저 잡아, 같은 설비에 쓰는 요청을 차례로 처리합니다.
// 잠금 이름은 "{resource}/{설비 Id}"이므로 고장·PM 기록과 센서값처럼 서로 다른 데이터는 서로를 기다리지 않습니다.
internal static class EquipmentLock
{
    // 잠금을 기다리다 포기할 때 THROW로 보내는 오류 번호 (아래 SQL의 THROW 번호와 같아야 합니다)
    public const int TimeoutError = 50001;

    // 반드시 트랜잭션 안에서 부릅니다. 잠금은 트랜잭션이 커밋·롤백될 때 풀립니다.
    // 여러 설비는 항상 Id 순서로 잠가 두 요청이 서로를 기다리는 교착을 막습니다.
    public static Task AcquireAsync(FactoryOpsDbContext database, string resource, IEnumerable<int> equipmentIds, CancellationToken cancellationToken)
    {
        // 설비 Id 목록을 JSON 매개변수 하나로 보내, 설비 수와 관계없이 한 번의 왕복으로 모두 잠급니다.
        var ids = JsonSerializer.Serialize(equipmentIds.Distinct().Order());
        var prefix = resource + "/";
        return database.Database.ExecuteSqlAsync($"""
            DECLARE @id int, @result int, @resource nvarchar(255);
            DECLARE equipment_ids CURSOR LOCAL FAST_FORWARD FOR
                SELECT DISTINCT CAST([value] AS int) AS [id] FROM OPENJSON({ids}) ORDER BY [id];
            OPEN equipment_ids;
            FETCH NEXT FROM equipment_ids INTO @id;
            WHILE @@FETCH_STATUS = 0
            BEGIN
                SET @resource = CONCAT({prefix}, @id);
                EXEC @result = sp_getapplock @Resource = @resource, @LockMode = N'Exclusive', @LockOwner = N'Transaction', @LockTimeout = 15000;
                IF @result < 0
                    THROW 50001, N'Timed out waiting for another write on the same equipment.', 1;
                FETCH NEXT FROM equipment_ids INTO @id;
            END;
            CLOSE equipment_ids;
            DEALLOCATE equipment_ids;
            """, cancellationToken);
    }

    public static bool IsTimeout(Exception error) => error is SqlException { Number: TimeoutError };
}
