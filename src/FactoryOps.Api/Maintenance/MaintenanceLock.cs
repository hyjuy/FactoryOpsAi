using FactoryOps.Api.Data;

namespace FactoryOps.Api.Maintenance;

// 고장·PM 겹침 검사는 "조회 후 저장"이라, 잠금 없이는 같은 설비에 동시에 들어온 두 요청이 모두 검사를 통과해 저장될 수 있습니다.
// 구간 겹침은 고유 인덱스로 막을 수 없으므로, 트랜잭션 안에서 설비별 애플리케이션 잠금(EquipmentLock)을 먼저 잡습니다.
// 같은 설비에 기록하는 다른 요청은 이 트랜잭션이 끝날 때까지 기다린 뒤 검사하므로 앞 요청이 저장한 기록을 봅니다.
internal static class MaintenanceLock
{
    // 반드시 트랜잭션 안에서 부릅니다. 잠금은 트랜잭션이 커밋·롤백될 때 풀립니다.
    public static Task AcquireAsync(FactoryOpsDbContext database, IEnumerable<int> equipmentIds, CancellationToken cancellationToken) =>
        EquipmentLock.AcquireAsync(database, "MaintenanceRecords", equipmentIds, cancellationToken);

    public static bool IsTimeout(Exception error) => EquipmentLock.IsTimeout(error);
}
