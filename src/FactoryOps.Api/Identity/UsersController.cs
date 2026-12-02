using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Identity;

[ApiController]
[Route("api/users")]
[Authorize(Roles = AccessRoles.Administrator)]
public sealed class UsersController(UserManager<IdentityUser> users, FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet("{id}")]
    public async Task<ActionResult<UserResponse>> Get(string id)
    {
        var user = await users.FindByIdAsync(id);
        if (user is null)
            return NotFound();

        return new UserResponse(user.Id, user.UserName!, [.. await users.GetRolesAsync(user)]);
    }

    [HttpPost]
    public async Task<ActionResult<UserResponse>> Create(CreateUserRequest request, CancellationToken cancellationToken)
    {
        var user = new IdentityUser(request.UserName.Trim());
        try
        {
            // Create the account and its role together, so a failure never leaves a user without a role.
            await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
            var created = await users.CreateAsync(user, request.Password);
            if (!created.Succeeded)
                return IdentityProblem(created);

            var assigned = await users.AddToRoleAsync(user, request.Role);
            if (!assigned.Succeeded)
                return IdentityProblem(assigned);

            await transaction.CommitAsync(cancellationToken);
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            // Two requests with the same name can both pass the duplicate check; the unique index stops the second.
            return Problem(statusCode: 409, title: "User name already exists.");
        }

        return CreatedAtAction(nameof(Get), new { id = user.Id }, new UserResponse(user.Id, user.UserName!, [request.Role]));
    }

    private ActionResult IdentityProblem(IdentityResult result)
    {
        if (result.Errors.Any(error => error.Code == nameof(IdentityErrorDescriber.DuplicateUserName)))
            return Problem(statusCode: 409, title: "User name already exists.");

        foreach (var error in result.Errors)
        {
            var field = error.Code.StartsWith("Password", StringComparison.Ordinal) ? nameof(CreateUserRequest.Password) : nameof(CreateUserRequest.UserName);
            ModelState.AddModelError(field, error.Description);
        }
        return ValidationProblem(ModelState);
    }
}

public sealed record CreateUserRequest(
    [Required, StringLength(256)] string UserName,
    [Required, StringLength(256)] string Password,
    [Required, AllowedValues(AccessRoles.Administrator, AccessRoles.ProductionManager, AccessRoles.Operator, AccessRoles.MaintenanceTechnician)] string Role);

public sealed record UserResponse(string Id, string UserName, string[] Roles);
