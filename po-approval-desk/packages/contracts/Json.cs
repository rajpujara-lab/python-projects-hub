using System.Collections;
using System.ComponentModel.DataAnnotations;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace PoDesk.Contracts;

public static class Json
{
    public static string Snake(string pascal) => JsonNamingPolicy.SnakeCaseLower.ConvertName(pascal);

    public static JsonSerializerOptions Options { get; } = Configure(new JsonSerializerOptions());

    public static JsonSerializerOptions Configure(JsonSerializerOptions o)
    {
        o.PropertyNamingPolicy = JsonNamingPolicy.CamelCase;
        o.PropertyNameCaseInsensitive = true;
        o.DefaultIgnoreCondition = JsonIgnoreCondition.Never;
        o.Converters.Add(new JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower));
        return o;
    }
}

/// <summary>Shared validation rules (Nepal tax identifiers, money, quantities) plus a recursive DTO validator.</summary>
public static partial class Rules
{
    /// <summary>Nepal PAN / VAT registration numbers are 9 digits.</summary>
    [GeneratedRegex(@"^\d{9}$")]
    private static partial Regex NepalTaxIdRegex();

    public static bool IsValidNepalTaxId(string? v) => v is not null && NepalTaxIdRegex().IsMatch(v);

    public static string NormalizeInvoiceNo(string v) => v.Trim().ToUpperInvariant();

    public static readonly string[] AllowedCurrencies = ["NPR", "USD", "EUR", "INR", "GBP"];
    public const string BaseCurrency = "NPR";
    public const long MaxAttachmentBytes = 2 * 1024 * 1024;

    /// <summary>Returns validation errors keyed by property path. Walks nested records and collections.</summary>
    public static Dictionary<string, string[]> Validate(object? model)
    {
        var errors = new Dictionary<string, List<string>>();
        Walk(model, "", errors, 0);
        return errors.ToDictionary(k => k.Key, v => v.Value.ToArray());
    }

    private static void Walk(object? model, string path, Dictionary<string, List<string>> errors, int depth)
    {
        if (model is null || depth > 6) return;
        var type = model.GetType();
        if (type.Namespace is null || !type.Namespace.StartsWith("PoDesk.Contracts")) return;
        var ctor = type.GetConstructors().OrderByDescending(c => c.GetParameters().Length).FirstOrDefault();

        foreach (var p in type.GetProperties(BindingFlags.Public | BindingFlags.Instance))
        {
            var value = p.GetValue(model);
            var name = path + (path.Length == 0 ? "" : ".") + JsonNamingPolicy.CamelCase.ConvertName(p.Name);
            var attrs = p.GetCustomAttributes<ValidationAttribute>(true).ToList();
            var cp = ctor?.GetParameters().FirstOrDefault(x => string.Equals(x.Name, p.Name, StringComparison.OrdinalIgnoreCase));
            if (cp is not null) attrs.AddRange(cp.GetCustomAttributes<ValidationAttribute>(true));

            foreach (var a in attrs)
            {
                var res = a.GetValidationResult(value, new ValidationContext(model) { MemberName = p.Name });
                if (res != ValidationResult.Success)
                    Add(errors, name, res?.ErrorMessage ?? $"{p.Name} is invalid.");
            }

            if (value is string) continue;
            if (value is IEnumerable list)
            {
                var i = 0;
                foreach (var item in list) Walk(item, $"{name}[{i++}]", errors, depth + 1);
            }
            else if (value is not null && !p.PropertyType.IsPrimitive && !p.PropertyType.IsEnum)
            {
                Walk(value, name, errors, depth + 1);
            }
        }
    }

    private static void Add(Dictionary<string, List<string>> errors, string key, string message)
    {
        if (!errors.TryGetValue(key, out var l)) errors[key] = l = [];
        l.Add(message);
    }
}

[AttributeUsage(AttributeTargets.Property | AttributeTargets.Parameter)]
public sealed class NepalTaxIdAttribute : ValidationAttribute
{
    public NepalTaxIdAttribute() : base("Must be a 9-digit PAN/VAT number.") { }
    protected override ValidationResult? IsValid(object? value, ValidationContext context) =>
        value is null or "" || Rules.IsValidNepalTaxId(value as string) ? ValidationResult.Success : new ValidationResult(ErrorMessage);
}

[AttributeUsage(AttributeTargets.Property | AttributeTargets.Parameter)]
public sealed class CurrencyAttribute : ValidationAttribute
{
    public CurrencyAttribute() : base("Unsupported currency.") { }
    protected override ValidationResult? IsValid(object? value, ValidationContext context) =>
        value is null or "" || Rules.AllowedCurrencies.Contains(value as string) ? ValidationResult.Success : new ValidationResult(ErrorMessage);
}
