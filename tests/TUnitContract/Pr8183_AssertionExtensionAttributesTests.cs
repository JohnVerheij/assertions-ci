using System.ComponentModel;
using System.Diagnostics.CodeAnalysis;
using System.Reflection;
using TUnit.Assertions.Attributes;
using TUnit.Assertions.Core;
using TUnit.Assertions.Extensions;

namespace TUnitContract;

// Upstream #8183 (issue #8182): the extension methods that [AssertionExtension] generates carry the Obsolete,
// EditorBrowsable, RequiresUnreferencedCode and RequiresDynamicCode attributes of the assertion class or of the
// constructor they call, as [GenerateAssertion] methods already did. Compile time: a class marked
// [Obsolete(..., true)] only builds with the fix (before it, the generated method used the class and failed with
// CS0619). Runtime: each generated method carries the attributes, with their message, error flag, diagnostic id and Url.
internal sealed class Pr8183_AssertionExtensionAttributesTests
{
    [Test]
    public async Task An_Obsolete_Error_On_The_Class_Marks_The_Generated_Method_As_An_Error()
    {
        var obsolete = Generated(typeof(Pr8183RetiredAssertionExtensions), "IsPr8183Retired", 1).GetCustomAttribute<ObsoleteAttribute>();

        await Assert.That(obsolete).IsNotNull();
        await Assert.That(obsolete!.Message).IsEqualTo("Use IsPr8183Current instead.");
        await Assert.That(obsolete.IsError).IsTrue();
    }

    [Test]
    public async Task An_Obsolete_Diagnostic_Id_Without_A_Message_Is_Kept()
    {
        var obsolete = Generated(typeof(Pr8183TaggedAssertionExtensions), "IsPr8183Tagged", 1).GetCustomAttribute<ObsoleteAttribute>();

        await Assert.That(obsolete).IsNotNull();
        await Assert.That(obsolete!.Message).IsNull();
        await Assert.That(obsolete.DiagnosticId).IsEqualTo("PR8183");
        await Assert.That(obsolete.UrlFormat).IsEqualTo("https://example.com/{0}");
    }

    [Test]
    public async Task The_Attributes_Of_A_Constructor_Mark_Only_Its_Own_Method()
    {
        var current = Generated(typeof(Pr8183CurrentAssertionExtensions), "IsPr8183Current", 1);
        var legacy = Generated(typeof(Pr8183CurrentAssertionExtensions), "IsPr8183Current", 3);

        await Assert.That(current.GetCustomAttribute<ObsoleteAttribute>()).IsNull();
        await Assert.That(current.GetCustomAttribute<EditorBrowsableAttribute>()).IsNull();

        var obsolete = legacy.GetCustomAttribute<ObsoleteAttribute>();
        await Assert.That(obsolete).IsNotNull();
        await Assert.That(obsolete!.Message).IsEqualTo("Use the overload without a tolerance.");
        await Assert.That(obsolete.IsError).IsFalse();
        await Assert.That(legacy.GetCustomAttribute<EditorBrowsableAttribute>()?.State).IsEqualTo(EditorBrowsableState.Never);
    }

    [Test]
    public async Task The_Requires_Attributes_Keep_Their_Message_And_Url()
    {
        var method = Generated(typeof(Pr8183ReflectedAssertionExtensions), "IsPr8183Reflected", 1);
        var unreferenced = method.GetCustomAttribute<RequiresUnreferencedCodeAttribute>();
        var dynamicCode = method.GetCustomAttribute<RequiresDynamicCodeAttribute>();

        await Assert.That(unreferenced).IsNotNull();
        await Assert.That(unreferenced!.Message).IsEqualTo("Reads members by reflection.");
        await Assert.That(unreferenced.Url).IsEqualTo("https://example.com/trim");
        await Assert.That(dynamicCode).IsNotNull();
        await Assert.That(dynamicCode!.Message).IsEqualTo("Builds a type at run time.");
        await Assert.That(dynamicCode.Url).IsEqualTo("https://example.com/aot");
    }

    [Test]
    public async Task The_Current_Assertion_Still_Works()
    {
        var value = 5;

        await Assert.That(value).IsPr8183Current();
    }

    private static MethodInfo Generated(Type extensions, string name, int parameterCount)
        => extensions.GetMethods(BindingFlags.Public | BindingFlags.Static)
            .Single(method => method.Name == name && method.GetParameters().Length == parameterCount);
}

/// <summary>Checks that the value is positive.</summary>
[AssertionExtension("IsPr8183Current")]
public sealed class Pr8183CurrentAssertion : Assertion<int>
{
    /// <summary>Creates the assertion.</summary>
    /// <param name="context">The assertion context.</param>
    public Pr8183CurrentAssertion(AssertionContext<int> context)
        : base(context)
    {
    }

    /// <summary>Creates the assertion with a tolerance that is no longer used.</summary>
    /// <param name="context">The assertion context.</param>
    /// <param name="tolerance">Ignored.</param>
    [Obsolete("Use the overload without a tolerance.")]
    [EditorBrowsable(EditorBrowsableState.Never)]
    public Pr8183CurrentAssertion(AssertionContext<int> context, int tolerance)
        : base(context)
    {
        _ = tolerance;
    }

    /// <inheritdoc />
    protected override Task<AssertionResult> CheckAsync(EvaluationMetadata<int> metadata)
        => Task.FromResult(metadata.Value > 0 ? AssertionResult.Passed : AssertionResult.Failed($"found {metadata.Value}"));

    /// <inheritdoc />
    protected override string GetExpectation() => "to be positive";
}

/// <summary>A retired assertion: using it is an error.</summary>
[Obsolete("Use IsPr8183Current instead.", true)]
[AssertionExtension("IsPr8183Retired")]
public sealed class Pr8183RetiredAssertion : Assertion<int>
{
    /// <summary>Creates the assertion.</summary>
    /// <param name="context">The assertion context.</param>
    public Pr8183RetiredAssertion(AssertionContext<int> context)
        : base(context)
    {
    }

    /// <inheritdoc />
    protected override Task<AssertionResult> CheckAsync(EvaluationMetadata<int> metadata) => Task.FromResult(AssertionResult.Passed);

    /// <inheritdoc />
    protected override string GetExpectation() => "to be retired";
}

/// <summary>An assertion that is obsolete under its own diagnostic id, without a message.</summary>
[Obsolete(DiagnosticId = "PR8183", UrlFormat = "https://example.com/{0}")]
[AssertionExtension("IsPr8183Tagged")]
public sealed class Pr8183TaggedAssertion : Assertion<int>
{
    /// <summary>Creates the assertion.</summary>
    /// <param name="context">The assertion context.</param>
    public Pr8183TaggedAssertion(AssertionContext<int> context)
        : base(context)
    {
    }

    /// <inheritdoc />
    protected override Task<AssertionResult> CheckAsync(EvaluationMetadata<int> metadata) => Task.FromResult(AssertionResult.Passed);

    /// <inheritdoc />
    protected override string GetExpectation() => "to be tagged";
}

/// <summary>An assertion that needs reflection and run-time code generation.</summary>
[RequiresUnreferencedCode("Reads members by reflection.", Url = "https://example.com/trim")]
[RequiresDynamicCode("Builds a type at run time.", Url = "https://example.com/aot")]
[AssertionExtension("IsPr8183Reflected")]
public sealed class Pr8183ReflectedAssertion : Assertion<int>
{
    /// <summary>Creates the assertion.</summary>
    /// <param name="context">The assertion context.</param>
    public Pr8183ReflectedAssertion(AssertionContext<int> context)
        : base(context)
    {
    }

    /// <inheritdoc />
    protected override Task<AssertionResult> CheckAsync(EvaluationMetadata<int> metadata) => Task.FromResult(AssertionResult.Passed);

    /// <inheritdoc />
    protected override string GetExpectation() => "to be reflected";
}
