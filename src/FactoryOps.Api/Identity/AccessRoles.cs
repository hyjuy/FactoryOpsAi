namespace FactoryOps.Api.Identity;

internal static class AccessRoles
{
    public const string Administrator = "SystemAdministrator";
    public const string EquipmentReaders = Administrator + ",ProductionManager,Operator,MaintenanceTechnician";
}
