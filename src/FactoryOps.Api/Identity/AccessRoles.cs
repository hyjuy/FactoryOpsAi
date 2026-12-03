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
}
