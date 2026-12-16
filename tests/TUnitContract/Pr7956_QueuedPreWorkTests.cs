using System.Net;
using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #7956: a check that a source queues before the value it gives (the property check of HasProperty(...), the
// key check of ContainsKey(key).And.Value) still runs when the next assertion maps the value first, as IsNotNull(),
// IsAssignableTo<T>(), Member(...) and every generated assertion on a class that is not sealed do. Those dropped the
// check, so the chain passed on a wrong property. Runtime.
internal sealed class Pr7956_QueuedPreWorkTests
{
    private const string WrongKind = "to be equal to \"wrong-kind\"";

    private static readonly Pr7956Widget Widget = new() { Kind = "a", Size = 1 };

    [Test]
    public async Task HasProperty_Is_Checked_Before_An_Assertion_That_Maps_The_Value()
    {
        await Assert.That(async () => await Assert.That(Widget).HasProperty(x => x.Kind).IsEqualTo("wrong-kind").IsNotNull())
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
        await Assert.That(async () => await Assert.That(Widget).HasProperty(x => x.Kind).IsEqualTo("wrong-kind").IsAssignableTo<Pr7956Widget>())
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
        await Assert.That(async () => await Assert.That(Widget).HasProperty(x => x.Kind).IsEqualTo("wrong-kind").HasProperty(x => x.Size).IsEqualTo(1))
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
    }

    [Test]
    public async Task HasProperty_Is_Checked_Before_A_Member_On_Either_Side_Of_An_Or()
    {
        await Assert.That(async () => await Assert.That(Widget).HasProperty(x => x.Kind).IsEqualTo("wrong-kind").Member(x => x.Size, size => size.IsEqualTo(1)))
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
        // Both sides of the Or pass, so only the property check can fail the chain.
        await Assert.That(async () => await Assert.That(Widget).HasProperty(x => x.Kind).IsEqualTo("wrong-kind")
                .IsSameReferenceAs(Widget).Or.Member(x => x.Size, size => size.IsEqualTo(1)))
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
    }

    [Test]
    public async Task HasProperty_Is_Checked_Before_A_Generated_Assertion_On_A_Class_That_Is_Not_Sealed()
    {
        using var response = new HttpResponseMessage(HttpStatusCode.OK) { ReasonPhrase = "OK" };

        await Assert.That(async () => await Assert.That(response).HasProperty(x => x.ReasonPhrase).IsEqualTo("wrong-kind").IsOk())
            .Throws<AssertionException>().WithMessageContaining(WrongKind);
        await Assert.That(response).HasProperty(x => x.ReasonPhrase).IsEqualTo("OK").IsOk();
    }

    [Test]
    public async Task A_Missing_Key_Is_Reported_As_The_Missing_Key()
    {
        var names = new Dictionary<string, string> { ["a"] = "one" };

        await Assert.That(async () => await Assert.That(names).ContainsKey("missing").And.Value.IsAssignableTo<string>())
            .Throws<AssertionException>().WithMessageContaining("to contain key missing");
        await Assert.That(names).ContainsKey("a").And.Value.IsAssignableTo<string>();
    }
}

// Not sealed: a generated assertion on such a class maps the value.
internal class Pr7956Widget
{
    public string Kind { get; init; } = string.Empty;

    public int Size { get; init; }
}
