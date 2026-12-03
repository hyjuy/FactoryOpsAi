namespace FactoryOps.Api.Identity;

internal static class AccessRoles
{
    public const string Administrator = "SystemAdministrator";
    public const string ProductionManager = "ProductionManager";
    public const string Operator = "Operator";
    public const string MaintenanceTechnician = "MaintenanceTechnician";

    // [Authorize(Roles = ...)] accepts a comma-separated list.
    public const string EquipmentReaders = Administrator + "," + ProductionManager + "," + Operator + "," + MaintenanceTechnician;

    // 설비 상태는 현장에서 설비를 다루는 사람(작업자, 정비 담당자)과 관리자가 기록합니다.
    public const string StateRecorders = Administrator + "," + Operator + "," + MaintenanceTechnician;

    // 고장·PM 기록은 수리와 정비를 한 정비 담당자와 관리자가 남깁니다.
    public const string MaintenanceRecorders = Administrator + "," + MaintenanceTechnician;
}
