using System.Net;
using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #7958: .Or and .And keep their meaning when the next assertion maps the value first, as every generated
// assertion on a class that is not sealed does. The previous assertion ran as a plain prerequisite, so .Or behaved like
// .And, and .And lost the combined expectation. Inside Assert.Multiple, an And/Or chain gives the awaited value, not the
// default. Runtime.
internal sealed class Pr7958_AndOrAcrossMappedContextTests
{
    private static readonly object Text = "x";

    [Test]
    public async Task Or_Passes_When_Either_Side_Passes()
    {
        using var response = new HttpResponseMessage(HttpStatusCode.Created);

        await Assert.That(response).IsOk().Or.IsCreated();
        var result = await Assert.That(response).IsCreated().Or.IsOk();

        await Assert.That(result).IsSameReferenceAs(response);
        await Assert.That(async () => await Assert.That(response).IsOk().Or.IsNotFound()).Throws<AssertionException>();
    }

    [Test]
    public async Task And_Reports_The_Combined_Expectation()
    {
        using var response = new HttpResponseMessage(HttpStatusCode.Created);

        await Assert.That(async () => await Assert.That(response).IsCreated().And.IsOk())
            .Throws<AssertionException>()
            .WithMessageMatching(StringMatcher.AsRegex(@"have status code 201 Created\s+and have status code 200 OK\s+but "));
    }

    [Test]
    public async Task Inside_Assert_Multiple_Or_Passes_And_The_Value_Is_Given()
    {
        string? afterAnd;
        string? afterOr;

        using (Assert.Multiple())
        {
            afterAnd = await Assert.That(Text).IsNotNull().And.IsTypeOf<string>();
            afterOr = await Assert.That(Text).IsNull().Or.IsTypeOf<string>();
        }

        await Assert.That(afterAnd).IsEqualTo("x");
        await Assert.That(afterOr).IsEqualTo("x");
    }
}
