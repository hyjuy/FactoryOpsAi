namespace FactoryOps.Api.Identity;

internal static class AccessRoles
{
    public const string Administrator = "SystemAdministrator";
    public const string ProductionManager = "ProductionManager";
    public const string Operator = "Operator";
    public const string MaintenanceTechnician = "MaintenanceTechnician";

    // [Authorize(Roles = ...)] accepts a comma-separated list.
    public const string EquipmentReaders = Administrator + "," + ProductionManager + "," + Operator + "," + MaintenanceTechnician;
}
